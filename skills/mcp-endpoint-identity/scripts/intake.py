#!/usr/bin/env python3
"""
intake.py — mcp-endpoint-identity Step 0 input hygiene + sub-pass slicer.

Reads the user's input list (CSV with endpoint_url, or bare .txt of URLs), cleans
it, drops placeholder/{token} URLs, and slices it into RESEARCH SUB-PASSES so no
single research context ever carries more than SUB_PASS servers — this is what
keeps name/category/distribution accuracy flat at a 70-per-batch ceiling.

The batch is still rendered as ONE file (render_batch.py) of up to 70 rows; the
sub-passes only govern how the source research is grouped internally.

Outputs (into --workdir, default cwd):
  subpass_01.json … subpass_NN.json   — one per research sub-pass (≤35 rows each)
  .intake_order.json                  — HIDDEN input-order + input_name source
                                        (never deleted; render order anchor)
  intake_report.json                  — drops + counts (placeholder audit)

Cleaning rules:
  - placeholder/user-input URLs (unresolved {token} segment) -> DROPPED, logged
    with the exact missing input named; never researched.
  - exact duplicate endpoint_url -> deduped (first occurrence wins, order kept).
  - non-production hosts (sandbox/preprod/staging/uat/demo/qa) -> FLAGGED in
    intake_report.json (never auto-dropped; Step 2 decides with vendor evidence).
  - input order is ABSOLUTE and preserved across sub-passes and into render.

Read-only on the input file; writes only under --workdir. No network.
"""

import argparse
import csv
import json
import os
import re
import sys
import urllib.parse

SUB_PASS = 35  # max servers per research sub-pass (keeps a single context small)


def _config_sub_pass():
    """Read sub_research_pass_size / wave_size from the skill's config.json (if
    present next to this script) so the ceilings live in ONE place. Falls back
    to the hardcoded default when the file is missing or malformed."""
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(here, "..", "config.json"),
                 os.path.join(here, "config.json")):
        try:
            with open(cand) as f:
                cfg = json.load(f)
            v = int(cfg.get("sub_research_pass_size") or cfg.get("research_group_size") or SUB_PASS)
            return max(1, min(v, 70))  # sanity: never above the batch cap
        except (OSError, ValueError):
            continue
    return SUB_PASS

# Unresolved template token in a URL — placeholder drop rule (Step 0).
_TOKEN_RE = re.compile(r"\{[^{}]+\}")

# Non-production deployment markers in host labels (user rule 2026-12-06/07).
# FLAGGED for Step 2, never auto-dropped: the vendor page decides whether the
# host is a published production endpoint (it usually is not).
NONPROD_TOKENS = {"sandbox", "preprod", "staging", "stage", "uat", "demo", "qa"}


def non_prod_tokens(url):
    """Host-label tokens marking a non-production deployment ([] when none)."""
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    return sorted(set(re.split(r"[.\-_]", host)) & NONPROD_TOKENS)


def has_token(url):
    return bool(_TOKEN_RE.search(url or ""))


# Path segments that are transport mounts / api scaffolding / version markers,
# NOT product identity. Stripped when computing the same-server candidate key so
# that path variants of ONE server (…/mcp, …/sse, …/api/mcp, …/mcp/v1, bare root)
# cluster together. A leftover DISTINCT segment (e.g. "mcp-admin" -> "admin",
# "content-model-mcp") still separates genuinely different products on one host.
_NOISE_SEGMENTS = {"mcp", "sse", "api", "v1", "v2", "v3", "mcp-server", "server"}


def same_server_key(url):
    """Normalized (host, meaningful-path, query-tools) key for
    duplicate-candidate detection.

    Two URLs that share this key are PROBABLY the same server reached via a
    different mount path or transport — a candidate to review, not an auto-drop
    (the vendor server.json remotes[] / docs decide, per the same-server rule).
    The `tools` query parameter is product identity on multi-tenant gateways
    (mcp.apify.com?tools=<actor> serves a DIFFERENT product per actor), so it
    is part of the key — matching the validator's same_server_key: same host +
    different `tools` value = distinct rows, NOT a same-server candidate."""
    try:
        p = urllib.parse.urlsplit((url or "").strip())
    except Exception:
        return None
    host = (p.netloc or "").lower()
    if not host:
        return None
    segs = [s for s in (p.path or "").lower().split("/") if s]
    meaningful = [s for s in segs if s not in _NOISE_SEGMENTS]
    q = urllib.parse.parse_qs(p.query or "", keep_blank_values=True)
    tools = tuple(sorted(v.lower() for v in q.get("tools", []) if v))
    return (host, tuple(meaningful), tools)


def vendor_family(host):
    """Registrable-domain-ish family (last two labels) — catches host-alias pairs
    of one product (agentdocs.eu vs getagentdocs.com share no family, but
    appwrite.io vs mcp.appwrite.io do)."""
    parts = (host or "").lower().split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else (host or "").lower()


def transport_rank(url):
    """Rank a URL's transport mount for canonical selection. StreamableHttp
    (/mcp, bare root, any non-sse mount) is canonical; a dedicated /sse mount is
    the legacy/deprecated transport and ranks last. Lower = preferred."""
    segs = [s for s in (urllib.parse.urlsplit((url or "").strip()).path or "").lower().split("/") if s]
    if segs and segs[-1] == "sse":
        return 1  # legacy SSE mount — deprioritize
    return 0      # StreamableHttp / bare root / other


def doubled_noise_path(url):
    """True when the path repeats a transport/scaffolding segment — a DOUBLED
    mount like /mcp/mcp, /api/api/mcp, /mcp/api/mcp. The official endpoint is one
    of the spellings; the vendor page decides which. These are flagged for
    vendor-format review, NOT auto-consolidated (the doubled form may actually be
    the documented one)."""
    segs = [s for s in (urllib.parse.urlsplit((url or "").strip()).path or "").lower().split("/") if s]
    noise = [s for s in segs if s in _NOISE_SEGMENTS]
    return len(noise) != len(set(noise))  # a scaffolding segment appears twice+


def has_sse_mount(url):
    """True when the URL's last path segment is a dedicated /sse mount."""
    segs = [s for s in (urllib.parse.urlsplit((url or "").strip()).path or "").lower().split("/") if s]
    return bool(segs) and segs[-1] == "sse"


def is_pure_transport_pair(urls):
    """True only when EVERY URL in the group ends in an explicit /mcp or /sse
    mount — a known transport pair where /sse is the documented-legacy transport
    and /mcp (StreamableHttp) is canonical. A bare root (no mount) is NOT a
    transport pair member: bare-root-vs-/mcp needs a live probe + vendor-format
    check, so it is flagged, never auto-consolidated."""
    for u in urls:
        segs = [s for s in (urllib.parse.urlsplit((u or "").strip()).path or "").lower().split("/") if s]
        if not segs or segs[-1] not in ("mcp", "sse"):
            return False  # bare root or non-mount path present
    return any(has_sse_mount(u) for u in urls) and any(
        (lambda segs: segs and segs[-1] == "mcp")(
            [s for s in (urllib.parse.urlsplit((x or "").strip()).path or "").lower().split("/") if s])
        for x in urls)


def read_input(path):
    rows = []
    if path.endswith(".csv"):
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                ep = (r.get("endpoint_url") or "").strip()
                if ep:
                    rows.append({"input_name": (r.get("input_name") or r.get("name") or "").strip(),
                                 "endpoint_url": ep})
    else:
        with open(path) as f:
            for i, line in enumerate(l.strip() for l in f if l.strip()):
                rows.append({"input_name": str(i + 1), "endpoint_url": line})
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("input", help="input CSV (endpoint_url) or .txt of bare URLs")
    ap.add_argument("--workdir", default=None,
                    help="where to write sub-pass JSONs (default $MCP_ENDPOINT_IDENTITY_REPORT_DIR or cwd)")
    ap.add_argument("--sub-pass", type=int, default=None,
                    help="max servers per research sub-pass (default: "
                         "sub_research_pass_size from config.json, else 35)")
    args = ap.parse_args()

    sub_pass = args.sub_pass or _config_sub_pass()

    workdir = args.workdir or os.environ.get("MCP_ENDPOINT_IDENTITY_REPORT_DIR") or os.getcwd()
    workdir = os.path.expanduser(workdir)  # '~' does not expand in os.environ reads
    os.makedirs(workdir, exist_ok=True)

    rows = read_input(args.input)

    kept, drops, seen = [], [], set()
    non_canonical = []  # user rule 2026-12-16: report, NEVER rewrite the user's URL
    for r in rows:
        ep = r["endpoint_url"]
        if has_token(ep):
            token = _TOKEN_RE.search(ep).group(0)
            drops.append({"endpoint_url": ep, "set_type": "USER-INPUT-REQUIRED",
                          "action_needed": "supply a value for %s" % token})
            continue
        # Input-URL fidelity: an empty path before a query string is a
        # non-canonical spelling (RFC 3986 empty-path form). Both spellings hit
        # the same handler, so the URL is kept AS GIVEN and the user is
        # notified with the canonical form to confirm/correct their input.
        _p = urllib.parse.urlsplit(ep)
        if _p.scheme and _p.netloc and _p.path == "" and _p.query:
            canonical = urllib.parse.urlunsplit(
                (_p.scheme, _p.netloc, "/", _p.query, _p.fragment))
            non_canonical.append({"endpoint_url": ep, "canonical_form": canonical,
                                  "action_needed": ("confirm/correct the input URL — "
                                                    "the canonical spelling carries the "
                                                    "root slash before the query; the URL "
                                                    "is kept exactly as provided")})
        key = ep.lower()
        if key in seen:
            drops.append({"endpoint_url": ep, "set_type": "DUPLICATE",
                          "action_needed": "none — deduped (first occurrence kept)"})
            continue
        seen.add(key)
        np_tokens = non_prod_tokens(ep)
        if np_tokens:
            r["non_prod"] = np_tokens
        kept.append(r)

    # Same-server resolution. Groups share a normalized (host, meaningful-path)
    # key. Two cases:
    #   (a) PURE TRANSPORT PAIR — the group has NO distinct meaningful path
    #       (e.g. …/mcp vs …/sse, bare root vs /mcp, …/mcp/v1 vs …/mcp/v1/sse):
    #       these are CLEAR duplicates of one server. Auto-consolidate: keep the
    #       StreamableHttp (/mcp / bare-root) URL, DROP the deprecated /sse
    #       sibling(s), and record the dropped legacy URL on the kept row.
    #   (b) DISTINCT meaningful path present on some member (e.g. /mcp-admin ->
    #       "admin"): a judgment call — flag DUPLICATE-CANDIDATE for review, do
    #       NOT auto-drop.
    candidates = []
    by_key = {}
    for idx, r in enumerate(kept):
        k = same_server_key(r["endpoint_url"])
        if k is not None:
            by_key.setdefault(k, []).append((idx, r["endpoint_url"]))

    drop_idx = set()
    flagged = set()
    for k, members in by_key.items():
        if len(members) < 2:
            continue
        host, meaningful, _tools = k
        urls = [u for _, u in members]
        if not meaningful:
            if is_pure_transport_pair(urls):
                # (a) PURE transport pair — every URL ends in an explicit /mcp or
                # /sse mount. /sse is the documented-legacy transport, /mcp is
                # canonical StreamableHttp. AUTO-CONSOLIDATE: keep /mcp, drop the
                # /sse sibling(s), record them as legacy aliases on the kept row.
                ordered = sorted(members, key=lambda m: (transport_rank(m[1]), m[0]))
                keep_idx, keep_url = ordered[0]
                kept[keep_idx]["transport_aliases"] = [u for _, u in ordered[1:]]
                for i, u in ordered[1:]:
                    drop_idx.add(i)
                    drops.append({"endpoint_url": u, "set_type": "TRANSPORT-CONSOLIDATED",
                                  "action_needed": ("none — merged into %s (StreamableHttp "
                                                    "canonical; this legacy /sse transport URL "
                                                    "is recorded as an alias)" % keep_url)})
            else:
                # (b) NOT a pure transport pair — a bare root or a doubled mount is
                # involved (…/mcp vs bare root, …/mcp vs …/mcp/mcp). Which endpoint
                # is LIVE and OFFICIAL must be confirmed by a live probe + the
                # vendor page / server.json in Step 1/2 — NEVER auto-dropped here.
                # Flag every member for review and pre-select a preference
                # (non-doubled, explicit /mcp mount first) for the probe to confirm.
                ordered = sorted(members,
                                 key=lambda m: (doubled_noise_path(m[1]),
                                                transport_rank(m[1]),
                                                0 if has_sse_mount(m[1]) is False and m[1].rstrip("/").endswith("/mcp") else 1,
                                                m[0]))
                pref = ordered[0][1]
                for idx, u in members:
                    flagged.add(idx)
                    candidates.append({
                        "endpoint_url": u,
                        "set_type": "DUPLICATE-VENDOR-FORMAT",
                        "group": sorted(urls),
                        "preferred": pref,
                        "action_needed": ("PROBE BOTH + check the OFFICIAL vendor page / "
                                          "server.json — keep the URL that is live, "
                                          "responding, and vendor-documented; mark the "
                                          "other as a reviewed alias (preferred pending "
                                          "probe+vendor check: %s). Do NOT drop silently — "
                                          "highlight to the user and record the verdict "
                                          "for validation." % pref)})
        else:
            # (b) distinct product path — review, don't drop.
            for idx, u in members:
                flagged.add(idx)
                candidates.append({
                    "endpoint_url": u,
                    "set_type": "DUPLICATE-CANDIDATE",
                    "group": sorted(urls),
                    "action_needed": ("review — same host+path-stripped key %s; check "
                                      "vendor server.json remotes[] to consolidate "
                                      "(one row) or confirm distinct products" % (k,))})

    if drop_idx:
        kept = [r for idx, r in enumerate(kept) if idx not in drop_idx]
        # recompute flagged indices against the new kept list is unnecessary —
        # flagged rows were never in drop_idx (transport pairs are auto-dropped,
        # not flagged), so just annotate by URL.
        flagged_urls = {c["endpoint_url"] for c in candidates}
        for r in kept:
            r["dup_candidate"] = r["endpoint_url"] in flagged_urls
    else:
        for idx, r in enumerate(kept):
            r["dup_candidate"] = idx in flagged

    # Slice into research sub-passes (input order preserved across them).
    subpasses = [kept[i:i + sub_pass] for i in range(0, len(kept), sub_pass)]
    for n, chunk in enumerate(subpasses, 1):
        with open(os.path.join(workdir, "subpass_%02d.json" % n), "w") as f:
            json.dump(chunk, f, indent=2)

    # Hidden input-order source (never deleted; render_batch anchors order to it).
    with open(os.path.join(workdir, ".intake_order.json"), "w") as f:
        json.dump([{"input_name": r["input_name"], "endpoint_url": r["endpoint_url"]}
                   for r in kept], f, indent=2)

    # removed.json — every endpoint dropped at intake, fed to render_batch.py
    # --removed so each lands in the inactive files with its reason.
    with open(os.path.join(workdir, "removed.json"), "w") as f:
        json.dump([{"endpoint_url": d["endpoint_url"], "set_type": d["set_type"],
                    "reason": ("old /sse address; merged into " + d["action_needed"].split("merged into ")[1].split(" ")[0]
                              if d["set_type"] == "TRANSPORT-CONSOLIDATED" else d["action_needed"].replace("supply a value for", "needs a value for"))}
                   for d in drops], f, indent=2)

    non_prod = [{"endpoint_url": r["endpoint_url"], "tokens": r["non_prod"]}
                for r in kept if r.get("non_prod")]

    with open(os.path.join(workdir, "intake_report.json"), "w") as f:
        json.dump({"input_rows": len(rows), "kept": len(kept),
                   "dropped": len(drops), "sub_passes": len(subpasses),
                   "dup_candidates": len(candidates), "non_prod_candidates": non_prod,
                   "non_canonical_urls": non_canonical,
                   "drops": drops, "candidates": candidates}, f, indent=2)

    print("intake: %d in -> %d kept, %d dropped, %d dup-candidate row(s), %d sub-pass(es) of <=%d"
          % (len(rows), len(kept), len(drops), len(candidates), len(subpasses), sub_pass),
          file=sys.stderr)
    for nc in non_canonical:
        print("  NON-CANONICAL INPUT URL [kept as given] %s — canonical form: %s — %s"
              % (nc["endpoint_url"], nc["canonical_form"], nc["action_needed"]),
              file=sys.stderr)
    for d in drops:
        print("  DROPPED [%s] %s — %s" % (d["set_type"], d["endpoint_url"], d["action_needed"]),
              file=sys.stderr)
    seen_groups = set()
    label = {"DUPLICATE-VENDOR-FORMAT": "REVIEW-VENDOR-FORMAT",
             "DUPLICATE-CANDIDATE": "REVIEW-DUPLICATE"}
    for np in non_prod:
        print("  NON-PROD %s  (%s) — research must decide: exclude as REMOVED "
              "(non-production) unless the vendor lists it as a production endpoint"
              % (np["endpoint_url"], ", ".join(np["tokens"])), file=sys.stderr)
    for c in candidates:
        g = tuple(c["group"])
        if g not in seen_groups:
            seen_groups.add(g)
            print("  %s %s  (preferred: %s)"
                  % (label.get(c["set_type"], "REVIEW"), "  <->  ".join(c["group"]),
                     c.get("preferred", "—")),
                  file=sys.stderr)


if __name__ == "__main__":
    main()
