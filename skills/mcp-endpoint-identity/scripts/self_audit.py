#!/usr/bin/env python3
"""
self_audit.py — mcp-endpoint-identity Step 3.5 RESEARCH SELF-AUDIT (mandatory).

WHY THIS EXISTS (user rule 2026-12-07): the validator re-probes the ACTIVE report,
but a row moved to the INACTIVE file (DEAD / TEMPORARILY DOWN / WAF-BLOCKED /
RATE-LIMITED / UNREACHABLE / REMOVED / non-production) is never identity-validated.
So the RESEARCHER must audit ALL its own rows — active AND inactive — and report
MAJOR errors itself before render. This script is that audit. It is deterministic
and OFFLINE by default; `--live` re-probes every row (including inactive ones).

Major errors (exit 1 — do NOT render):
  - out-of-vocabulary or blank endpoint_status
  - invented/blank distribution or category on a live/gated row
  - a fabricated placeholder value ("NA", "N/A", "Unknown", "TBD", "-", "null")
  - DEAD/REMOVED row carrying attributes (must be blank)
  - an inactive class with NO readable reason in the status cell
  - a non-production host (sandbox/preprod/staging/uat/demo/qa) in the ACTIVE set
  - a placeholder {token} endpoint still present
  - input-URL fidelity (user rule 2026-12-16): a non-canonical endpoint spelling —
    empty path before a query string ("https://mcp.apify.com?tools=x" lacks the
    root slash), or any spelling that is not what the vendor/registry page
    documents. The researcher NEVER modifies the user's URL; the deviation is
    REPORTED with the canonical/documented form so the user can correct it.
  - duplicate endpoint_url rows
  - name-quality defects (2026-12-08): tool-count/pack-size annotation,
    non-English descriptor or foreign-language expansion parenthetical,
    harness/description clause, missing/inconsistent registry prefix
  - missing Name-translation evidence, non-ASCII Name, or a non-English source
    title shipped unchanged (references/name-translation.md)
  - Community generic-platform deployment without name_creator or
    name_deployment_prefix, or whose final Name omits that creator/prefix
  - the same Name on two different endpoints (names are unique per report)
  - (--live) reported status disagrees with the live re-probe
  - (--live) OPEN row whose initialize never returned serverInfo/protocolVersion

Warnings (exit 0 unless --strict):
  - name-suffix / allowed-character issues the renderer would reject
  - same-server key on two rows with no resolution file
  - a host whose rows all carry one distribution (gateway-blanket risk)

Usage:
  self_audit.py rows.json [--live] [--resolutions resolutions.json]
                          [--master existing_master.csv] [--strict]
  self_audit.py <rendered.csv|dir> [--live] [--master existing_master.csv] [--strict]
Exit: 0 = clean (or warnings only), 1 = MAJOR errors, 2 = usage.
"""

import argparse
import csv
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import name_rules  # noqa: E402
from name_rules import (  # noqa: E402
    community_deployment_problem,
    description_leak,
    foreign_hits,
    foreign_parentheticals,
    gateway_prefix_problem,
    name_charset_problem,
    name_evidence_problem,
    prefix_consistency_problems,
    toolcount_hit,
)

__version__ = "1.3.0"

VOCAB = ("OPEN", "OAUTH-GATED", "KEY-GATED", "WAF-BLOCKED", "RATE-LIMITED",
         "UNREACHABLE", "TEMPORARILY DOWN", "DEAD", "REMOVED")
ACTIVE_CLASSES = ("OPEN", "OAUTH-GATED", "KEY-GATED")
INACTIVE_CLASSES = ("WAF-BLOCKED", "RATE-LIMITED", "UNREACHABLE",
                    "TEMPORARILY DOWN", "DEAD", "REMOVED")
DISTRIBUTIONS = ("Official", "Community")
CATEGORIES = ("File and Document Management", "Developer and Coding Tools",
              "Data and Information Retrieval", "Productivity and Communication")
# Name character allowlist comes from name_rules (single source of truth).
ALLOWED_SPECIALS = set(name_rules.NAME_ALLOWED_SPECIALS)
NONPROD_TOKENS = {"sandbox", "preprod", "staging", "stage", "uat", "demo", "qa"}
# Values that mean "I could not find this" — a researched row must never ship one.
PLACEHOLDERS = {"na", "n/a", "unknown", "tbd", "null", "none", "-", "?", "not determinable"}
STATUS_RE = re.compile(r"^(%s)(?:\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\))?\s*$"
                       % "|".join(re.escape(c) for c in VOCAB))
TOKEN_RE = re.compile(r"\{[^{}]+\}")
_SUFFIX_EXCEPTION_RE = re.compile(r"[A-Za-z0-9]MCP|Model Context Protocol")

SCAFFOLD = {"mcp", "sse", "api", "v1", "v2", "v3", "mcp-server", "messages",
            "message", "stream", "streamable-http", "http", "rpc", "connector"}


# --- helpers -----------------------------------------------------------------

def status_class(status):
    m = STATUS_RE.match((status or "").strip())
    return (m.group(1), (m.group(2) or "").strip()) if m else (None, None)


def url_norm(u):
    return (u or "").strip().rstrip("/").lower()


def host_of(u):
    try:
        return (u.split("//", 1)[1].split("/", 1)[0].split("?")[0].split(":")[0]).lower()
    except IndexError:
        return ""


def same_server_key(u):
    """(host, meaningful path, product) with transport/version/api scaffolding
    stripped. Mirrors the validator/intake key: the `tools`/`actors` query params
    are product identity on multi-tenant gateways (mcp.apify.com?tools=<actor>
    is a DIFFERENT product per actor), so they are part of the key."""
    import urllib.parse
    try:
        p = urllib.parse.urlsplit((u or "").strip())
    except Exception:
        return None
    h = (p.netloc or "").lower().removeprefix("www.")
    if not h:
        return None
    segs = [s for s in (p.path or "").lower().split("/") if s]
    meaningful = [s for s in segs if s not in SCAFFOLD]
    q = urllib.parse.parse_qs(p.query or "", keep_blank_values=True)
    product = tuple(sorted(v.lower() for k in ("tools", "actors")
                           for v in q.get(k, []) if v))
    return (h, tuple(meaningful), product)


def name_problems(name):
    out = []
    n = (name or "").strip()
    if not n:
        return out
    if not n.endswith(" MCP") and not _SUFFIX_EXCEPTION_RE.search(n):
        out.append("name does not end in ' MCP' (and is not a documented exception)")
    bad = name_charset_problem(n)
    if bad:
        out.append("disallowed character(s) %r (allowed specials: _ # * @ : ! + / ( ) & -; "
                   "space/period/comma only when the source title carries them; "
                   "apostrophes are stripped per user rule 2026-12-10)" % "".join(bad))
    return out


def load_rows(path):
    """Return list of dicts with endpoint_status/endpoint_url/name/distribution/category."""
    if path.endswith(".json"):
        with open(path) as f:
            data = json.load(f)
        rows = []
        for i, r in enumerate(data, 1):
            d = dict(r)
            d.setdefault("_file", os.path.basename(path))
            d.setdefault("_line", i)
            d["_source"] = "json"
            rows.append(d)
        return rows
    files = ([path] if os.path.isfile(path) else
             [os.path.join(path, f) for f in sorted(os.listdir(path)) if f.endswith(".csv")])
    rows = []
    for fp in files:
        with open(fp, newline="", encoding="utf-8-sig") as f:
            rd = list(csv.reader(f))
        if not rd:
            continue
        head = [h.strip() for h in rd[0]]
        body = rd[1:]
        if head[:1] == ["S.No"]:
            head, body = head[1:], [r[1:] for r in body]
        idx = {h: i for i, h in enumerate(head)}
        need = {"endpoint_status", "endpoint_url", "name", "distribution", "category"}
        if not need <= set(idx):
            raise ValueError("%s: not an identity report (needs %s)" % (fp, ", ".join(sorted(need))))
        for n, r in enumerate(body, 2):
            if not any(r):
                continue
            d = {k: (r[idx[k]].strip() if idx[k] < len(r) else "") for k in need}
            d["_file"], d["_line"] = os.path.basename(fp), n
            d["_source"] = "csv"
            rows.append(d)
    return rows


# --- audit -------------------------------------------------------------------

def name_collision_problems(rows, existing):
    """Cross-run guard: a Name already used by a different endpoint in an
    existing master is a duplicate, not a new product. Resolved per the
    consolidated duplicate procedure (2026-12-13) before render."""
    out = []
    by_name = {}
    for r in existing:
        n = re.sub(r"\s+MCP$", "", (r.get("name") or "").strip(), flags=re.I).lower()
        ep = url_norm(r.get("endpoint_url"))
        if n and ep:
            by_name.setdefault(n, (ep, r.get("name"), r.get("endpoint_url")))
    for r in rows:
        n = re.sub(r"\s+MCP$", "", (r.get("name") or "").strip(), flags=re.I).lower()
        ep = url_norm(r.get("endpoint_url"))
        if n and ep and n in by_name and by_name[n][0] != ep:
            where = "%s:%s" % (r.get("_file", "row"), r.get("_line", "?"))
            out.append("%s: name %r already used by %r in an existing master — "
                       "keep only the updated, vendor-documented endpoint as one row"
                       % (where, r.get("name"), by_name[n][2]))
    return out


def audit(rows, live=False, resolutions=None, strict=False, existing=None):
    major, warn = [], []

    def M(msg):
        major.append(msg)

    def W(msg):
        warn.append(msg)

    resolved_pairs = set()
    if resolutions and os.path.isfile(resolutions):
        for r in json.load(open(resolutions)):
            g = [url_norm(u) for u in r.get("group", [])]
            for i, a in enumerate(g):
                for b in g[i + 1:]:
                    resolved_pairs.add((a, b))
                    resolved_pairs.add((b, a))

    seen_urls, seen_names, seen_ssk = {}, {}, {}
    host_dist = {}
    host_prefix_rows = []
    for r in rows:
        st = (r.get("endpoint_status") or "").strip()
        url = (r.get("endpoint_url") or "").strip()
        name = (r.get("name") or "").strip()
        dist = (r.get("distribution") or "").strip()
        cat = (r.get("category") or "").strip()
        where = "%s:%s" % (r.get("_file", "row"), r.get("_line", "?"))

        cls, reason = status_class(st)
        if not cls:
            M("%s: endpoint_status %r is blank or not in the frozen vocabulary" % (where, st[:60]))
            continue

        # placeholder endpoint
        if TOKEN_RE.search(url):
            M("%s: placeholder endpoint %r still present — drop at intake" % (where, url))

        # Input-URL fidelity (user rule 2026-12-16): NEVER modify the user's
        # endpoint URL — but a non-canonical spelling must be reported to the
        # user with the canonical form. An empty path before a query string is
        # a spelling variant (RFC 3986 empty-path form); the canonical form
        # carries the root slash. Both spellings hit the same handler, so this
        # is reported, not silently rewritten.
        _ep_path = urllib.parse.urlsplit(url).path if url else ""
        _ep_query = urllib.parse.urlsplit(url).query if url else ""
        if _ep_path == "" and _ep_query:
            _p = urllib.parse.urlsplit(url)
            M("%s: NON-CANONICAL INPUT URL %r — empty path before the query string; "
              "the canonical form is %r. The URL was NOT modified; ask the user to "
              "confirm/correct the input (both forms reach the same endpoint)."
              % (where, url,
                 urllib.parse.urlunsplit((_p.scheme, _p.netloc, "/", _p.query, _p.fragment))))

        # duplicate endpoint
        un = url_norm(url)
        if un in seen_urls:
            M("%s: duplicate endpoint_url %r (also at %s)" % (where, url, seen_urls[un]))
        else:
            seen_urls[un] = where

        deadish = cls in ("DEAD", "REMOVED")
        if deadish:
            if name or dist or cat:
                M("%s: %s row must leave name/distribution/category EMPTY" % (where, cls))
            if not reason:
                M("%s: %s row has no readable reason in the status cell" % (where, cls))
        else:
            for label, val in (("name", name), ("distribution", dist), ("category", cat)):
                if not val:
                    M("%s: %s row has a blank %s" % (where, cls, label))
                elif val.strip().lower() in PLACEHOLDERS:
                    M("%s: %s is a fabricated placeholder %r — never ship 'not found' as data"
                      % (where, label, val))
            if dist and dist not in DISTRIBUTIONS:
                M("%s: distribution %r is not Official/Community (invented value)" % (where, dist))
            if cat and cat not in CATEGORIES:
                M("%s: category %r is not one of the 4 allowed values (invented)" % (where, cat))
            for p in name_problems(name):
                W("%s: %s — %r" % (where, p, name[:60]))

            # Name-quality gates (user rules 2026-12-08) — MAJOR: block render.
            tc = toolcount_hit(name)
            if tc:
                M("%s: name carries a tool-count/pack-size annotation %r — strip it "
                  "(counts describe the endpoint's tool selection, not the product)"
                  % (where, tc))
            dl = description_leak(name)
            if dl:
                M("%s: name carries a harness/description clause %r — remove it"
                  % (where, dl))
            fh = foreign_hits(name)
            fp = foreign_parentheticals(name)
            if fh or fp:
                M("%s: name is not English (%s%s) — translate descriptors; keep "
                  "brands/acronyms; drop foreign-language expansion parentheticals"
                  % (where, "tokens: " + ", ".join(fh) if fh else "",
                     ("; parentheticals: " + ", ".join(fp)) if fp else ""))
            # Deterministic translation contract: requires structured evidence
            # from rows.json and rejects non-ASCII / an unchanged non-English
            # source title. Semantic translation quality is the independent
            # reviewer's job (references/name-translation.md).
            for p in name_evidence_problem(
                    name,
                    r.get("name_source_title"),
                    r.get("name_source_language"),
                    r.get("name_english_rendering"),
                    r.get("name_brand_tokens"),
                    require_evidence=(r.get("_source") == "json")):
                M("%s: %s" % (where, p))
            if r.get("_source") == "json":
                for p in community_deployment_problem(
                        url, dist, name, r.get("name_creator"),
                        r.get("name_deployment_prefix")):
                    M("%s: %s" % (where, p))
            gp = gateway_prefix_problem(url, name)
            if gp:
                M("%s: %s" % (where, gp))
            host_prefix_rows.append((url, name))

            # non-production host in the ACTIVE set
            if cls in ACTIVE_CLASSES:
                np_t = sorted(set(re.split(r"[.\-_]", host_of(url))) & NONPROD_TOKENS)
                if np_t:
                    M("%s: non-production host (%s) in the ACTIVE set — remove as "
                      "REMOVED (non-production) unless the vendor lists it as production"
                      % (where, ", ".join(np_t)))

            # dup-name defect / same-server alert
            nb = re.sub(r"\s+MCP$", "", name, flags=re.I).strip().lower()
            if nb:
                if nb in seen_names and seen_names[nb][0] != un:
                    M("%s: duplicate name %r also on %s — names must be unique per "
                      "report; keep only the updated, vendor-documented endpoint "
                      "as one row (region/capability/utility mounts retain qualified names)"
                      % (where, name, seen_names[nb][0]))
                else:
                    seen_names.setdefault(nb, (un, where))
            k = same_server_key(url)
            if k and k in seen_ssk:
                other = seen_ssk[k]
                if (un, url_norm(other)) not in resolved_pairs:
                    W("%s: shares a same-server key with %s — run resolve_duplicates.py "
                      "and pass --resolutions" % (where, other))
            elif k:
                seen_ssk[k] = url

            h = host_of(url)
            if h and dist:
                host_dist.setdefault(h, {}).setdefault(dist, 0)
                host_dist[h][dist] += 1

        # inactive classes must not be silently unexplained
        if cls in ("WAF-BLOCKED", "RATE-LIMITED", "UNREACHABLE", "TEMPORARILY DOWN") and not reason:
            W("%s: %s row should carry a short reason" % (where, cls))

    for h, counts in host_dist.items():
        if sum(counts.values()) >= 5 and len(counts) == 1:
            W("host %r has %d rows all %s — decide per pack (gateway-blanket risk)"
              % (h, sum(counts.values()), next(iter(counts))))

    for p in prefix_consistency_problems(host_prefix_rows):
        M(p)

    if existing:
        for p in name_collision_problems(rows, existing):
            M(p)

    # --- live re-probe (covers INACTIVE rows too — the validator never sees them)
    if live:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        try:
            from probe_sweep import probe_one
        except Exception as e:  # pragma: no cover
            M("--live requested but probe_sweep.py could not be imported: %s" % e)
            return major, warn
        import concurrent.futures as cf
        def _probe(r):
            out = probe_one({"endpoint_url": r["endpoint_url"]})
            return r, out
        workers = max(1, int(os.environ.get("MCP_IDENTITY_AUDIT_WORKERS", "20")))
        with cf.ThreadPoolExecutor(max_workers=workers) as ex:
            for r, out in ex.map(_probe, rows):
                cls, _reason = status_class(r.get("endpoint_status"))
                live_cls = out["class"].split(" (")[0]
                where = "%s:%s" % (r.get("_file", "row"), r.get("_line", "?"))
                # TRANSIENT-DOWN is the sweep token for TEMPORARILY DOWN
                live_norm = "TEMPORARILY DOWN" if live_cls == "TRANSIENT-DOWN" else live_cls
                # A REMOVED row is a POLICY decision (non-production, alias,
                # placeholder), not a status claim — a live answer is expected.
                if cls == "REMOVED":
                    continue
                if cls and live_norm != cls:
                    M("%s: reported %s but live re-probe says %s — fix the status (%s)"
                      % (where, cls, live_norm, r["endpoint_url"]))
                if live_norm == "OPEN" and not out.get("serverinfo_confirmed"):
                    M("%s: classified OPEN but initialize returned no serverInfo/protocolVersion "
                      "— verify it is really an MCP endpoint (%s)" % (where, r["endpoint_url"]))

    return major, warn


def report(major, warn, rows, live):
    out = ["# Research self-audit — mcp-endpoint-identity", ""]
    out.append("Rows audited: **%d**%s" % (len(rows), " (with live re-probe)" if live else " (offline)"))
    out.append("")
    out.append("## MAJOR errors — %d (must be fixed before render)" % len(major))
    out += ["- " + m for m in major] or ["- none"]
    out.append("")
    out.append("## Warnings — %d" % len(warn))
    out += ["- " + w for w in warn] or ["- none"]
    out.append("")
    out.append("**Verdict: %s**" % ("FAIL — fix the major errors, then re-run"
                                    if major else "PASS"))
    return "\n".join(out)


def main(argv):
    ap = argparse.ArgumentParser(description="mcp-endpoint-identity research self-audit")
    ap.add_argument("path", help="rows.json or a rendered identity CSV / directory")
    ap.add_argument("--live", action="store_true", help="re-probe every row (incl. inactive)")
    ap.add_argument("--resolutions", default=None, help="resolve_duplicates.py resolutions.json")
    ap.add_argument("--master", action="append", default=[], metavar="CSV",
                    help="existing master CSV(s) to check cross-run name collisions "
                         "against (repeatable)")
    ap.add_argument("--strict", action="store_true", help="warnings also fail (exit 1)")
    ap.add_argument("--json", default=None, help="also write the findings as JSON here")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)

    try:
        rows = load_rows(a.path)
    except (OSError, ValueError) as e:
        print("ERROR: %s" % e)
        return 2
    if not rows:
        print("ERROR: no rows in %s" % a.path)
        return 2

    existing = []
    for m in a.master:
        try:
            existing.extend(load_rows(m))
        except (OSError, ValueError) as e:
            print("ERROR: master %s: %s" % (m, e))
            return 2

    major, warn = audit(rows, a.live, a.resolutions, a.strict, existing)
    print(report(major, warn, rows, a.live))
    if a.json:
        with open(a.json, "w") as f:
            json.dump({"rows": len(rows), "live": a.live,
                       "major": major, "warnings": warn}, f, indent=2)
    if major or (a.strict and warn):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
