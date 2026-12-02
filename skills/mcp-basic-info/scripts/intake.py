#!/usr/bin/env python3
"""
intake.py — mcp-basic-info Phase 0 input hygiene.

Runs BEFORE any probing. Deterministic, no network calls (except nothing — pure
string/URL processing). Takes the raw input list (CSV or bare-URL txt) and produces:

  1. .intake_order.json     — HIDDEN internal order/kept-list source (2026-12-02 user
                           rule: never a visible CSV in the user's folder; set
                           INTAKE_LEGACY_CSV=1 to also write cleaned_endpoints.csv)
  2. intake_report.csv       — one row per INPUT url: kept / consolidated / dropped / flagged + reason
  3. intake_summary.json     — counts, batch plan, head-count verdict
  4. discovered_sets.csv     — one row per detected REGIONAL/PRODUCT/GATEWAY set
                               (notifies the user about vendor endpoint families)
  5. user notifications      — stderr: head-count warning + one line per detected set

HUMAN-APPROVAL RULE: intake NEVER adds endpoints to the research list. Only URLs the
human supplied are researched. Endpoints DISCOVERED later (e.g. vendor docs in Step 2
mention additional regional/product endpoints not present in the input) are NOT
researched without an explicit human yes — the agent surfaces them and asks:
approved → appended as a new research unit; not approved (or no answer) → ignored,
logged in discovered_sets.csv with status `ignored-not-in-input`.

Checks (in order):
  1. Syntax & normalization     — strip whitespace/trailing slash, validate scheme+host
  2. SSRF / private-range guard — reject private/loopback/link-local (mirrors probe_sweep.py)
  3. Exact duplicate drop       — byte-identical after normalization
  4. Transport-pair consolidation — same host, paths differ ONLY as /sse <-> /mcp
                                   => ONE entry, keep /mcp (StreamableHttp preferred, current path)
  5. Same-host other-path flag  — same host, different non-transport paths => GATEWAY-MULTI
                                   (never auto-merged; one host can host many MCPs)
  6. Regional-set exemption     — same registrable domain, hostname differs by a known
                                   region token (us/eu/jp/...) => keep ALL, tag REGIONAL-SET
  7. Product-set exemption      — same registrable domain, distinct subdomains (docs./casb./...)
                                   => keep ALL, tag PRODUCT-SET
  8. Head-count check           — vs config.max_run_headcount: warn at warn_threshold_pct,
                                   mandatory warning + split plan above max
  9. Wave plan                  — chunks of config.batch_size (max 50)

Usage:
  python3 intake.py endpoints.csv [--config config.json] [-o outdir]

Input CSV: endpoint_url column required; input_name/name optional (passed through).
Bare .txt: one URL per line (input_name = line number).

NEVER makes a network request. Deterministic: same input => same output.
"""

import argparse
import csv
import ipaddress
import json
import os
import re
import socket
import sys
import urllib.parse

DEFAULT_CONFIG = {
    "max_run_headcount": 500,
    "warn_threshold_pct": 80,
    "batch_size": 50,
    "research_group_size": 10,
    "region_tokens": ["us", "eu", "jp", "sg", "au", "il", "cn", "kr", "uk", "in",
                      "ca", "br", "de", "fr", "ap", "na", "sa"],
    "transport_pair": ["/sse", "/mcp"],
}


# ---------------------------------------------------------------- helpers

def normalize_url(url: str) -> str:
    """Lowercase scheme+host, strip trailing slash, drop default ports, strip fragment.

    Returns "" for unprocessable input (out-of-range port, embedded whitespace) —
    callers treat "" as malformed and drop the row."""
    url = url.strip()
    if any(ord(c) < 0x20 or ord(c) == 0x7f for c in url):
        return ""  # embedded control chars (newline-spliced URLs) — not one URL
    try:
        p = urllib.parse.urlsplit(url if "://" in url else f"https://{url}")
        port = p.port  # raises ValueError on out-of-range / non-numeric port
    except ValueError:
        return ""
    scheme = p.scheme.lower()
    host = (p.hostname or "").lower()
    if not host:
        return ""
    if port == 0:
        return ""  # port 0 is not a usable client port — treat as malformed
    # IPv6 literals: urlsplit's .hostname strips the brackets; they are REQUIRED
    # in a URL netloc, so rebuild with them or the normalized URL re-parses to a
    # garbage host ('fd00') that dodges both valid_host and the SSRF check.
    netloc = f"[{host}]" if ":" in host else host
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        netloc = f"{netloc}:{port}"
    path = p.path.rstrip("/") or "/"
    if p.query:
        path += f"?{p.query}"
    return urllib.parse.urlunsplit((scheme, netloc, path, "", ""))


def valid_host(host: str) -> bool:
    """Reject garbage hosts — a cheap syntax floor so junk strings never reach the
    probe layer as 'endpoints'. IPv6 literals (reported by urlsplit WITHOUT
    brackets, so a ':' means IPv6) are validated via the ipaddress module."""
    if not host:
        return False
    h = host.strip("[]")
    if ":" in h:  # IPv6 literal
        try:
            ipaddress.ip_address(h)
            return True
        except ValueError:
            return False
    if len(host) > 253 or "/" in host:
        return False
    if any(ord(c) <= 0x20 or ord(c) == 0x7f for c in host):
        return False
    labels = host.split(".")
    return all(0 < len(l) <= 63 for l in labels)


def host_of(norm_url: str) -> str:
    """Hostname of a normalized URL, IPv6-safe (never .netloc.split(':')[0],
    which chops a bracketed IPv6 netloc at the first colon)."""
    try:
        return urllib.parse.urlsplit(norm_url).hostname or ""
    except ValueError:
        return ""


def ip_is_blocked(ip_str: str) -> bool:
    """True if the literal IP (v4 or v6, any notation) is private/loopback/
    link-local/multicast/reserved — the SSRF blocklist. IPv4-mapped IPv6
    (::ffff:a.b.c.d) is unwrapped to IPv4 first — classifying the mapped form
    directly would mark every public IPv4 host as private."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None) is not None:
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def host_is_blocked(host: str) -> bool:
    """True if the host string is a blocked literal IP (handles integer/hex
    IPv4 notations that inet_aton accepts, plus bracketed IPv6)."""
    if host == "localhost":
        return True
    h = host.strip("[]")
    if ip_is_blocked(h):
        return True
    # inet_aton accepts integer/hex IPv4 (2130706433, 0x7f000001) that
    # ipaddress rejects — normalize and re-check so those bypasses close.
    # Only plausible IPv4 spellings go through inet_aton (it is permissive and
    # would parse a single-label hostname like 'localhost' as 0.0.x.y).
    if re.fullmatch(r"(0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)(\.(0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)){0,3}", h):
        try:
            return ip_is_blocked(socket.inet_ntoa(socket.inet_aton(h)))
        except (OSError, ValueError):
            return False
    return False


def registrable_domain(host: str) -> str:
    """Cheap registrable-domain approximation: last two labels, or last three when the
    second-to-last is a known public-suffix style label (co.uk, com.au, co.jp ...).
    Not a full PSL implementation — sufficient for SET tagging, not security."""
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    suffix2 = {"co", "com", "org", "net", "ac", "gov", "app"}
    if labels[-2] in suffix2 and len(labels) >= 3:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def ssrf_reject(url: str) -> bool:
    """True if the URL targets private/loopback/link-local (literal-IP check —
    integer/hex IPv4 and IPv6 notations included). Hostname resolution is
    skipped here (no network in intake) — probe_sweep re-checks with DNS."""
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
        if not host:
            return True
        return host_is_blocked(host)
    except Exception:
        return True


def transport_base(path: str) -> str:
    """Map a transport endpoint path to its server base path.

    '/sse' or '/mcp' (host root) -> '/'; a path ENDING in '/sse' (nested legacy
    SSE, e.g. '/mcp/sse') -> the same path with the '/sse' suffix removed
    ('/mcp/sse' -> '/mcp'); anything else unchanged (trailing slash stripped).
    This is what lets the transport-pair consolidation catch nested legacy SSE
    paths, not only host-root /sse (live case: mcp.obligationsign.com/mcp/sse
    is the legacy SSE remote of /mcp on the same server)."""
    p = path.rstrip("/")
    if p.endswith("/sse"):
        return p[:-4] or "/"
    if p in ("/sse", "/mcp"):
        return "/"
    return p or "/"


PLACEHOLDER_RE = re.compile(r"\{[A-Za-z0-9_-]+\}")


def is_placeholder_url(url: str) -> str:
    """Return the first unresolved {token} template segment in the URL, else ''.

    Placeholder URLs (AccelByte '{studio}-{game}.prod...', '{private_cloud_url}/
    mcp/{namespace}', 'mcp.aihomedesign.com/{connector_token}/mcp') cannot be
    fully resolved without user-specific input and are NEVER researched — they
    are dropped here and logged USER-INPUT-REQUIRED. A version segment
    (/mcp/v1) or product slug never matches; only {braced} tokens do."""
    try:
        p = urllib.parse.urlsplit(url)
    except Exception:
        return ""
    m = PLACEHOLDER_RE.search(p.netloc or "") or PLACEHOLDER_RE.search(p.path or "")
    return m.group(0) if m else ""


def region_token_of(subdomain: str, region_tokens: list) -> str:
    """Return the region token found in the subdomain labels, else ''."""
    for label in re.split(r"[.\-]", subdomain.lower()):
        if label in region_tokens:
            return label
    return ""


# ---------------------------------------------------------------- main checks

def process(rows, cfg):
    """Run checks 1-7. rows: [{input_name, name, endpoint_url}].
    Returns (kept, report_rows, notifications, discovered_sets).
    OUTPUT ORDER = INPUT ORDER: the kept list is always re-sorted to the
    original input sequence at the end — grouping by host/domain during checks
    never leaks into the output ordering."""
    report = []          # per-input-url audit rows
    notes = []           # user-facing notification strings
    discovered = []      # one row per detected set -> discovered_sets.csv
    exact_seen = {}      # normalized url -> first row
    candidates = []      # rows surviving syntax/ssrf/exact-dup

    # --- check 1+2+3: syntax, SSRF, exact dup, placeholder
    for seq, r in enumerate(rows):
        r = {**r, "_seq": seq}
        raw = r["endpoint_url"]
        norm = normalize_url(raw)
        base = {"input_name": r.get("input_name", ""), "endpoint_url": raw}
        p = urllib.parse.urlsplit(norm) if norm else None
        token = is_placeholder_url(raw)
        if token:
            report.append({**base, "action": "dropped",
                           "reason": f"placeholder/user-input URL — not researched: full endpoint "
                                     f"needs user input for {token} (log the exact missing value "
                                     f"in discovered_sets.csv USER-INPUT-REQUIRED)",
                           "kept_url": ""})
            discovered.append({"set_type": "USER-INPUT-REQUIRED",
                               "domain": (urllib.parse.urlsplit(raw).hostname or "") ,
                               "endpoints": raw, "in_input": "yes",
                               "status": "not-researched-placeholder",
                               "action_needed": f"needs user input: {token} value (e.g. tenant/"
                                                f"studio/game/region/project ID or per-tenant token) "
                                                f"— the full endpoint cannot be resolved without it"})
            notes.append(f"✋ {raw}: placeholder/user-input URL ({token}) — NOT researched; "
                         f"logged USER-INPUT-REQUIRED (state exactly what input it needs)")
            continue
        if (not norm or p.scheme not in ("http", "https") or not p.hostname
                or not valid_host(p.hostname)):
            report.append({**base, "action": "dropped", "reason": "malformed URL", "kept_url": ""})
            continue
        if p.scheme == "http":
            notes.append(f"⚠ {raw}: plain http:// — recorded as finding (not auto-upgraded)")
        if ssrf_reject(norm):
            report.append({**base, "action": "dropped", "reason": "SSRF guard: private/loopback target", "kept_url": ""})
            continue
        if norm in exact_seen:
            report.append({**base, "action": "dropped",
                           "reason": f"exact duplicate of input '{exact_seen[norm].get('input_name','')}'",
                           "kept_url": norm})
            continue
        exact_seen[norm] = r
        candidates.append({**r, "norm": norm})

    # --- check 4: transport-pair consolidation (same host, /sse<->/mcp pair)
    by_host = {}
    for r in candidates:
        p = urllib.parse.urlsplit(r["norm"])
        by_host.setdefault(p.netloc, []).append(r)

    kept, consolidated = [], {}
    for host, group in by_host.items():
        # transport pairs at ANY path depth: canonical X + legacy X/sse (also
        # host-root /mcp + /sse). Nested '/mcp/sse' is the legacy SSE remote of
        # '/mcp' on the SAME server, not a distinct gateway path.
        mcp = [r for r in group if urllib.parse.urlsplit(r["norm"]).path.rstrip("/") == "/mcp"]
        sse = [r for r in group if urllib.parse.urlsplit(r["norm"]).path.rstrip("/").endswith("/sse")
               and urllib.parse.urlsplit(r["norm"]).path.rstrip("/") != "/sse"]
        sse_root = [r for r in group if urllib.parse.urlsplit(r["norm"]).path.rstrip("/") == "/sse"]
        others = [r for r in group if transport_base(urllib.parse.urlsplit(r["norm"]).path) != "/"]
        if mcp:
            winner = mcp[0]
            winner["tag"] = winner.get("tag", "")
            kept.append(winner)
            for r in mcp[1:]:
                report.append({"input_name": r.get("input_name", ""), "endpoint_url": r["endpoint_url"],
                               "action": "dropped", "reason": "duplicate /mcp on same host",
                               "kept_url": winner["norm"]})
            for r in sse + sse_root:
                consolidated[r["endpoint_url"]] = winner
                report.append({"input_name": r.get("input_name", ""), "endpoint_url": r["endpoint_url"],
                               "action": "consolidated",
                               "reason": f"transport pair: {'/'.join(urllib.parse.urlsplit(r['norm']).path.rstrip('/').split('/')[:-1]) or 'host-root'} "
                                         f"legacy /sse merged into /mcp (StreamableHttp preferred) for {host}",
                               "kept_url": winner["norm"]})
            if sse or sse_root:
                notes.append(f"ℹ {host}: /sse + /mcp pair → ONE entry, kept /mcp (StreamableHttp preferred); "
                             f"/sse recorded as legacy transport note")
        else:
            kept.extend(sse + sse_root)  # /sse only — keep it; probe confirms what actually works
        # root-path (or bare-host) URLs: neither /mcp, /sse, nor a non-transport path —
        # they are real human-supplied endpoints and must never be dropped
        roots = [r for r in group if urllib.parse.urlsplit(r["norm"]).path.rstrip("/") == ""]
        kept.extend(roots)
        # 'others' excludes everything already handled above (mcp / sse / sse_root);
        # without the explicit exclusion a consolidated /mcp/sse row would be BOTH
        # consolidated (report) and kept (cleaned_endpoints) — the double-keep bug.
        handled = {id(r) for r in mcp} | {id(r) for r in sse} | {id(r) for r in sse_root}
        kept.extend(r for r in others if id(r) not in handled)

    # --- check 5: same-host multi-path (gateway) flag
    host_paths = {}
    for r in kept:
        p = urllib.parse.urlsplit(r["norm"])
        host_paths.setdefault(p.netloc, set()).add(transport_base(p.path))
    gateway_hosts = {h for h, paths in host_paths.items()
                     if len(paths) > 1 and paths != {"/"}}
    for r in kept:
        p = urllib.parse.urlsplit(r["norm"])
        if p.netloc in gateway_hosts:
            r["tag"] = (r.get("tag", "") + " GATEWAY-MULTI").strip()
    for h in sorted(gateway_hosts):
        urls = [r["norm"] for r in kept if urllib.parse.urlsplit(r["norm"]).netloc == h]
        notes.append(f"⚠ {h}: same host, multiple non-transport paths {urls} — NOT merged "
                     f"(possible multi-MCP gateway); tagged GATEWAY-MULTI for review")
        discovered.append({"set_type": "GATEWAY-MULTI", "domain": h, "endpoints": "; ".join(urls),
                           "in_input": "yes", "status": "flagged-for-review",
                           "action_needed": "human review — possible multiple MCPs on one host"})

    # --- check 6+7: regional-set / product-set tagging (same registrable domain)
    by_domain = {}
    for r in kept:
        host = host_of(r["norm"])
        by_domain.setdefault(registrable_domain(host), []).append(r)

    for domain, group in sorted(by_domain.items()):
        hosts = {host_of(r["norm"]) for r in group}
        if len(hosts) < 2:
            continue
        subs = {}
        for h in hosts:
            sub = h[: -(len(domain) + 1)] if h.endswith("." + domain) else ""
            subs[h] = sub
        region_hits = {h: region_token_of(s, cfg["region_tokens"]) for h, s in subs.items()}
        # regional = hosts with a region token, PLUS the base host, PLUS every
        # host in the same subdomain family (app.workato.com is the primary/US
        # region of app.{eu,jp,...}.workato.com — the family key is the region
        # token's PARENT subdomain 'app', i.e. eu.app minus the leading 'eu.').
        token_parents = {subs[h].split(".", 1)[1] for h, tok in region_hits.items()
                         if tok and "." in subs[h]}
        regional = ([h for h, tok in region_hits.items() if tok]
                    + [h for h, s in subs.items() if s == ""]
                    + [h for h, s in subs.items() if s in token_parents and not region_hits[h]])
        if len(regional) >= 2:
            for r in group:
                h = host_of(r["norm"])
                if h in regional:
                    r["tag"] = (r.get("tag", "") + " REGIONAL-SET").strip()
            notes.append(f"ℹ {domain}: {len(regional)} regional endpoints detected "
                         f"({', '.join(sorted(regional))}) — all kept, tagged REGIONAL-SET")
            discovered.append({"set_type": "REGIONAL-SET", "domain": domain,
                               "endpoints": "; ".join(f"https://{h}" for h in sorted(regional)),
                               "in_input": "yes", "status": "kept",
                               "action_needed": "none — all in input; Step 2 may discover MORE "
                               "regional endpoints in vendor docs (human approval required to research those)"})
        product = [h for h in hosts if h not in regional]
        if len(product) >= 2:
            for r in group:
                h = host_of(r["norm"])
                if h in product and "GATEWAY-MULTI" not in r.get("tag", ""):
                    r["tag"] = (r.get("tag", "") + " PRODUCT-SET").strip()
            notes.append(f"ℹ {domain}: {len(product)} product endpoints detected "
                         f"({', '.join(sorted(product))}) — all kept, tagged PRODUCT-SET; "
                         f"each researched independently, Step 2 verifies distinct products")
            discovered.append({"set_type": "PRODUCT-SET", "domain": domain,
                               "endpoints": "; ".join(f"https://{h}" for h in sorted(product)),
                               "in_input": "yes", "status": "kept",
                               "action_needed": "none — all in input; Step 2 may discover MORE "
                               "product endpoints in vendor docs (human approval required to research those)"})

    # --- audit rows for kept entries not yet in report
    reported = {(x["input_name"], x["endpoint_url"]) for x in report}
    for r in kept:
        if (r.get("input_name", ""), r["endpoint_url"]) not in reported:
            report.append({"input_name": r.get("input_name", ""), "endpoint_url": r["endpoint_url"],
                           "action": "kept", "reason": r.get("tag", "") or "unique endpoint",
                           "kept_url": r["norm"]})

    # OUTPUT ORDER = INPUT ORDER: checks 4-7 group by host/domain for set logic,
    # which reorders `kept` — restore the original input sequence here.
    kept.sort(key=lambda r: r["_seq"])

    return kept, report, notes, discovered


# ---------------------------------------------------------------- CLI

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", help="CSV (endpoint_url[, input_name, name]) or bare-URL .txt")
    ap.add_argument("--config", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                     "..", "config.json"))
    ap.add_argument("-o", "--outdir", default=None,
                    help="output dir (default: $MCP_SERVERINFO_OUTPUT_DIR or cwd)")
    args = ap.parse_args()

    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(args.config):
        with open(args.config) as f:
            cfg.update(json.load(f))
    if cfg["batch_size"] > 50:
        print("ERROR: batch_size capped at 50 (skill batch policy)", file=sys.stderr)
        sys.exit(1)

    # --- read input
    rows = []
    if args.input.endswith(".csv"):
        with open(args.input) as f:
            for r in csv.DictReader(f):
                if r.get("endpoint_url"):
                    rows.append({"input_name": r.get("input_name") or r.get("id", ""),
                                 "name": r.get("name", ""), "endpoint_url": r["endpoint_url"]})
    else:
        with open(args.input) as f:
            for i, line in enumerate(l.strip() for l in f if l.strip()):
                rows.append({"input_name": str(i + 1), "name": "", "endpoint_url": line})

    outdir = (args.outdir or os.environ.get("MCP_SERVERINFO_OUTPUT_DIR") or os.getcwd())
    outdir = os.path.expanduser(outdir)
    os.makedirs(outdir, exist_ok=True)

    kept, report, notes, discovered = process(rows, cfg)

    # --- check 8: head-count
    n_in, n_out = len(rows), len(kept)
    ceiling, warn_at = cfg["max_run_headcount"], cfg["max_run_headcount"] * cfg["warn_threshold_pct"] // 100
    batches = (n_out + cfg["batch_size"] - 1) // cfg["batch_size"]
    runs = (n_out + ceiling - 1) // ceiling
    verdict = "OK"
    if n_out > ceiling:
        verdict = "EXCEEDS-CEILING"
        print(f"\n⚠️  HEAD-COUNT WARNING: {n_out} cleaned endpoints exceed the quality-guaranteed "
              f"ceiling of {ceiling} per run.", file=sys.stderr)
        print(f"    Recommended: SPLIT into {runs} runs of ≤{ceiling} (accuracy guaranteed).",
              file=sys.stderr)
        print(f"    To override: raise max_run_headcount in config.json — accuracy may vary; "
              f"every run report will carry an ABOVE-CEILING banner.", file=sys.stderr)
    elif n_out > warn_at:
        verdict = "APPROACHING-CEILING"
        print(f"⚠ {n_out} endpoints is above {cfg['warn_threshold_pct']}% of the {ceiling}/run "
              f"ceiling — plan the next split point.", file=sys.stderr)

    # --- user notifications (checks 4-7)
    if notes:
        print("\nEndpoint set notifications:", file=sys.stderr)
        for n in notes:
            print(f"  {n}", file=sys.stderr)

    # --- write outputs
    # kept list: written as the HIDDEN internal order source (.intake_order.json,
    # dot-prefixed — 2026-12-02 user rule: no cleaned_endpoints CSV in the user's
    # folder; the order/input_name data is internal-only, never a visible report).
    # A cleaned_endpoints.csv is still written ONLY if the env var
    # INTAKE_LEGACY_CSV=1 is set (back-compat for old tooling that expects it).
    kept_path = os.path.join(outdir, ".intake_order.json")
    with open(kept_path, "w") as f:
        json.dump([{"input_name": r.get("input_name", ""), "name": r.get("name", ""),
                    "endpoint_url": r["endpoint_url"], "normalized_url": r["norm"],
                    "tag": r.get("tag", "")} for r in kept], f, ensure_ascii=False, indent=1)
    if os.environ.get("INTAKE_LEGACY_CSV") == "1":
        kept_csv = os.path.join(outdir, "cleaned_endpoints.csv")
        with open(kept_csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["input_name", "name", "endpoint_url",
                                              "normalized_url", "tag"])
            w.writeheader()
            for r in kept:
                w.writerow({"input_name": r.get("input_name", ""), "name": r.get("name", ""),
                            "endpoint_url": r["endpoint_url"], "normalized_url": r["norm"],
                            "tag": r.get("tag", "")})

    report_path = os.path.join(outdir, "intake_report.csv")
    with open(report_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["input_name", "endpoint_url", "action", "reason", "kept_url"])
        w.writeheader()
        w.writerows(report)

    discovered_path = os.path.join(outdir, "discovered_sets.csv")
    with open(discovered_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["set_type", "domain", "endpoints", "in_input",
                                          "status", "action_needed"])
        w.writeheader()
        w.writerows(discovered)

    summary = {"input_count": n_in, "cleaned_count": n_out,
               "dropped": sum(1 for x in report if x["action"] == "dropped"),
               "consolidated": sum(1 for x in report if x["action"] == "consolidated"),
               "headcount_verdict": verdict, "ceiling": ceiling,
               "batches": batches, "batch_size": cfg["batch_size"], "runs_needed": runs,
               "discovered_sets": len(discovered), "notifications": notes}
    summary_path = os.path.join(outdir, "intake_summary.json")
    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2)

    print(f"\nintake complete: {n_in} input → {n_out} kept "
          f"({summary['dropped']} dropped, {summary['consolidated']} consolidated)", file=sys.stderr)
    print(f"  batch plan: {batches} batch(es) of ≤{cfg['batch_size']}"
          + (f"; {runs} run(s) of ≤{ceiling}" if runs > 1 else ""), file=sys.stderr)
    if discovered:
        print(f"  endpoint sets: {len(discovered)} detected → discovered_sets.csv "
              f"(notification only — only human-input URLs are researched; endpoints "
              f"discovered later in vendor docs need explicit human approval)", file=sys.stderr)
    print(f"  outputs: {kept_path} (internal — hidden) | {report_path} | {summary_path} | {discovered_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
