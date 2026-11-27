#!/usr/bin/env python3
"""
intake.py — mcp-basic-info Phase 0 input hygiene.

Runs BEFORE any probing. Deterministic, no network calls (except nothing — pure
string/URL processing). Takes the raw input list (CSV or bare-URL txt) and produces:

  1. cleaned_endpoints.csv   — deduped, transport-consolidated, tagged list ready for waves
  2. intake_report.csv       — one row per INPUT url: kept / consolidated / dropped / flagged + reason
  3. intake_summary.json     — counts, wave plan, head-count verdict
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
  9. Wave plan                  — chunks of config.wave_size (max 50)

Usage:
  python3 intake.py endpoints.csv [--config config.json] [-o outdir]

Input CSV: endpoint_url column required; input_name/name optional (passed through).
Bare .txt: one URL per line (input_name = line number).

NEVER makes a network request. Deterministic: same input => same output.
"""

import argparse
import csv
import json
import os
import re
import socket
import sys
import urllib.parse

BLOCKED_PREFIXES = ("127.", "10.", "172.16.", "192.168.", "169.254.", "::1", "0.0.0.0")

DEFAULT_CONFIG = {
    "max_run_headcount": 500,
    "warn_threshold_pct": 80,
    "wave_size": 50,
    "research_group_size": 10,
    "region_tokens": ["us", "eu", "jp", "sg", "au", "il", "cn", "kr", "uk", "in",
                      "ca", "br", "de", "fr", "ap", "na", "sa"],
    "transport_pair": ["/sse", "/mcp"],
}


# ---------------------------------------------------------------- helpers

def normalize_url(url: str) -> str:
    """Lowercase scheme+host, strip trailing slash, drop default ports, strip fragment."""
    url = url.strip()
    p = urllib.parse.urlsplit(url if "://" in url else f"https://{url}")
    scheme = p.scheme.lower()
    host = (p.hostname or "").lower()
    port = p.port
    netloc = host
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        netloc = f"{host}:{port}"
    path = p.path.rstrip("/") or "/"
    if p.query:
        path += f"?{p.query}"
    return urllib.parse.urlunsplit((scheme, netloc, path, "", ""))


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
    """True if the URL targets private/loopback/link-local. Hostname resolution is
    skipped here (no network in intake) — probe_sweep re-checks with DNS."""
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
        if host.startswith(BLOCKED_PREFIXES) or host == "localhost":
            return True
        # literal-IP check only at intake; hostname resolution happens at probe time
        try:
            socket.inet_aton(host)
            return any(host.startswith(bp) for bp in BLOCKED_PREFIXES)
        except OSError:
            return False
    except Exception:
        return True


def transport_base(path: str) -> str:
    """'/sse' or '/mcp' -> '/'; anything else unchanged (with trailing slash stripped)."""
    p = path.rstrip("/")
    if p in ("/sse", "/mcp"):
        return "/"
    return p or "/"


def region_token_of(subdomain: str, region_tokens: list) -> str:
    """Return the region token found in the subdomain labels, else ''."""
    for label in re.split(r"[.\-]", subdomain.lower()):
        if label in region_tokens:
            return label
    return ""


# ---------------------------------------------------------------- main checks

def process(rows, cfg):
    """Run checks 1-7. rows: [{input_name, name, endpoint_url}].
    Returns (kept, report_rows, notifications, discovered_sets)."""
    report = []          # per-input-url audit rows
    notes = []           # user-facing notification strings
    discovered = []      # one row per detected set -> discovered_sets.csv
    exact_seen = {}      # normalized url -> first row
    candidates = []      # rows surviving syntax/ssrf/exact-dup

    # --- check 1+2+3: syntax, SSRF, exact dup
    for r in rows:
        raw = r["endpoint_url"]
        norm = normalize_url(raw)
        base = {"input_name": r.get("input_name", ""), "endpoint_url": raw}
        p = urllib.parse.urlsplit(norm)
        if p.scheme not in ("http", "https") or not p.hostname:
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
        mcp = [r for r in group if urllib.parse.urlsplit(r["norm"]).path.rstrip("/") == "/mcp"]
        sse = [r for r in group if urllib.parse.urlsplit(r["norm"]).path.rstrip("/") == "/sse"]
        others = [r for r in group if transport_base(urllib.parse.urlsplit(r["norm"]).path) != "/"]
        if mcp:
            winner = mcp[0]
            winner["tag"] = winner.get("tag", "")
            kept.append(winner)
            for r in mcp[1:]:
                report.append({"input_name": r.get("input_name", ""), "endpoint_url": r["endpoint_url"],
                               "action": "dropped", "reason": "duplicate /mcp on same host",
                               "kept_url": winner["norm"]})
            for r in sse:
                consolidated[r["endpoint_url"]] = winner
                report.append({"input_name": r.get("input_name", ""), "endpoint_url": r["endpoint_url"],
                               "action": "consolidated",
                               "reason": f"transport pair: /sse merged into /mcp (StreamableHttp preferred) for {host}",
                               "kept_url": winner["norm"]})
            if sse:
                notes.append(f"ℹ {host}: /sse + /mcp pair → ONE entry, kept /mcp (StreamableHttp preferred); "
                             f"/sse recorded as legacy transport note")
        else:
            kept.extend(sse)  # /sse only — keep it; probe confirms what actually works
        kept.extend(others)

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
        host = urllib.parse.urlsplit(r["norm"]).netloc.split(":")[0]
        by_domain.setdefault(registrable_domain(host), []).append(r)

    for domain, group in sorted(by_domain.items()):
        hosts = {urllib.parse.urlsplit(r["norm"]).netloc.split(":")[0] for r in group}
        if len(hosts) < 2:
            continue
        subs = {}
        for h in hosts:
            sub = h[: -(len(domain) + 1)] if h.endswith("." + domain) else ""
            subs[h] = sub
        region_hits = {h: region_token_of(s, cfg["region_tokens"]) for h, s in subs.items()}
        # regional = hosts with a region token, PLUS the base host of that same subdomain
        # family (app.workato.com is the primary/US region of app.{eu,jp,...}.workato.com)
        token_subs = {subs[h].rsplit('.', 1)[0] if '.' in subs[h] else ''
                      for h, tok in region_hits.items() if tok}
        regional = ([h for h, tok in region_hits.items() if tok]
                    + [h for h, s in subs.items() if s == ""]
                    + [h for h, s in subs.items() if s in token_subs and not region_hits[h]])
        if len(regional) >= 2:
            for r in group:
                h = urllib.parse.urlsplit(r["norm"]).netloc.split(":")[0]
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
                h = urllib.parse.urlsplit(r["norm"]).netloc.split(":")[0]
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
    if cfg["wave_size"] > 50:
        print("ERROR: wave_size capped at 50 (skill wave policy)", file=sys.stderr)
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
    waves = (n_out + cfg["wave_size"] - 1) // cfg["wave_size"]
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
    kept_path = os.path.join(outdir, "cleaned_endpoints.csv")
    with open(kept_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["input_name", "name", "endpoint_url", "normalized_url", "tag"])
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
               "waves": waves, "wave_size": cfg["wave_size"], "runs_needed": runs,
               "discovered_sets": len(discovered), "notifications": notes}
    summary_path = os.path.join(outdir, "intake_summary.json")
    with open(summary_path, "w") as f:
        json.dump(summary, f, indent=2)

    print(f"\nintake complete: {n_in} input → {n_out} kept "
          f"({summary['dropped']} dropped, {summary['consolidated']} consolidated)", file=sys.stderr)
    print(f"  wave plan: {waves} wave(s) of ≤{cfg['wave_size']}"
          + (f"; {runs} run(s) of ≤{ceiling}" if runs > 1 else ""), file=sys.stderr)
    if discovered:
        print(f"  endpoint sets: {len(discovered)} detected → discovered_sets.csv "
              f"(notification only — only human-input URLs are researched; endpoints "
              f"discovered later in vendor docs need explicit human approval)", file=sys.stderr)
    print(f"  outputs: {kept_path} | {report_path} | {summary_path} | {discovered_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
