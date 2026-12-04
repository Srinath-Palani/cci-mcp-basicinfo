#!/usr/bin/env python3
"""
resolve_duplicates.py — mcp-endpoint-identity same-server duplicate resolver.

Reads the DUPLICATE-VENDOR-FORMAT / DUPLICATE-CANDIDATE groups that intake.py
flagged (intake_report.json) and resolves each one DETERMINISTICALLY where the
evidence allows:

  1. PROBE BOTH spellings live (unauthenticated POST initialize) — which one
     connects and responds (any non-DEAD status: OPEN / OAUTH-GATED / KEY-GATED /
     WAF-BLOCKED — a 401/402/403 still proves the endpoint exists).
  2. FETCH the vendor's /.well-known/mcp/server.json (and server-card.json)
     remotes[] — the authoritative official-endpoint map.
  3. Recommend: KEEP the URL that is live + responding + vendor-documented;
     mark the other a reviewed alias. When the evidence is tied or missing, the
     group is left for HUMAN review — never silently dropped.

This script only RECOMMENDS — it never edits the batch CSV. The verdict feeds
Step 2/validation and is surfaced to the user (highlight the endpoint).

Usage:
  resolve_duplicates.py <workdir> [-o resolutions.json]
    <workdir>: the dir holding intake_report.json (the intake --workdir).

Output: resolutions.json — one entry per group with per-URL probe status,
vendor-documented URLs, the recommended canonical + aliases, and a confidence.
No credentials. Read-only on inputs; writes only the output JSON. Network probes
are unauthenticated (curl-safety-equivalent via urllib + UA + timeouts + SSRF
guard).
"""

import argparse
import ipaddress
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
TIMEOUT = 12

INIT_BODY = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                        "clientInfo": {"name": "mcp-endpoint-identity-dupres", "version": "1.0.0"}}}

# A probe status that proves the endpoint EXISTS (alive), even if gated.
_ALIVE_STATUSES = {200, 401, 402, 403, 405, 407, 429}


# --- SSRF guard (mirrors probe_sweep.py) -------------------------------------

def _ip_blocked(ip_str):
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None) is not None:
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def _host_blocked(host):
    if host == "localhost":
        return True
    h = host.strip("[]")
    if _ip_blocked(h):
        return True
    if re.fullmatch(r"(0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)(\.(0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)){0,3}", h):
        try:
            return _ip_blocked(socket.inet_ntoa(socket.inet_aton(h)))
        except (OSError, ValueError):
            return False
    return False


def ssrf_ok(url):
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
        if not host or _host_blocked(host):
            return False
        for fam in (socket.AF_INET, socket.AF_INET6):
            try:
                infos = socket.getaddrinfo(host, None, fam)
            except socket.gaierror:
                continue
            for info in infos:
                if _ip_blocked(info[4][0]):
                    return False
        return True
    except Exception:
        return False


# --- probes ------------------------------------------------------------------

def _do(req):
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.read(100_000).decode(errors="replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read(20_000).decode(errors="replace")
        except Exception:
            body = ""
        return e.code, body
    except Exception:
        return None, ""


def probe_initialize(url):
    """POST initialize; return (alive:bool, status, detail)."""
    if not ssrf_ok(url):
        return False, None, "blocked-ssrf"
    req = urllib.request.Request(
        url, data=json.dumps(INIT_BODY).encode(),
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream",
                 "User-Agent": UA, "MCP-Protocol-Version": "2025-06-18"},
        method="POST")
    status, _ = _do(req)
    alive = status in _ALIVE_STATUSES
    return alive, status, ("http %s" % status) if status else "no-response"


def vendor_documented_urls(url):
    """Fetch the host's /.well-known/mcp/server.json + server-card.json and
    collect every URL/remote the vendor documents. Returns a set of strings."""
    if not ssrf_ok(url):
        return set()
    p = urllib.parse.urlsplit(url)
    base = "%s://%s" % (p.scheme, p.netloc)
    found = set()
    for wk in ("/.well-known/mcp/server.json", "/.well-known/mcp/server-card.json"):
        req = urllib.request.Request(base + wk, headers={"User-Agent": UA,
                                                         "Accept": "application/json"})
        status, body = _do(req)
        if status != 200 or not body:
            continue
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            continue
        found.update(_walk_urls(data))
    return found


def _walk_urls(obj):
    out = set()
    if isinstance(obj, dict):
        for v in obj.values():
            out |= _walk_urls(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= _walk_urls(v)
    elif isinstance(obj, str) and obj.startswith(("http://", "https://")):
        out.add(obj.rstrip("/"))
    return out


def _norm(url):
    return (url or "").strip().rstrip("/").lower()


# --- resolution ---------------------------------------------------------------

def resolve_group(group):
    """Resolve one flagged group -> recommendation dict."""
    per_url = []
    for u in group:
        alive, status, detail = probe_initialize(u)
        per_url.append({"url": u, "alive": alive, "status": status, "detail": detail})

    # Vendor-documented set = union across the group's hosts.
    documented = set()
    for u in group:
        documented |= vendor_documented_urls(u)
    documented_norm = {_norm(d) for d in documented}

    for entry in per_url:
        entry["vendor_documented"] = _norm(entry["url"]) in documented_norm

    live = [e for e in per_url if e["alive"]]
    live_doc = [e for e in live if e["vendor_documented"]]

    # Decision ladder — keep live + vendor-documented first, then live, then
    # vendor-documented; otherwise human review.
    if len(live_doc) == 1:
        canonical, confidence, reason = live_doc[0]["url"], "high", \
            "only URL that is both live and vendor-documented"
    elif len(live) == 1:
        canonical, confidence, reason = live[0]["url"], "medium", \
            "only URL that responded live (vendor doc not conclusive)"
    elif len(live_doc) > 1:
        canonical, confidence, reason = None, "review", \
            "multiple live + vendor-documented URLs — distinct mounts, needs human call"
    elif len(live) > 1:
        canonical, confidence, reason = None, "review", \
            "multiple URLs respond live; vendor documentation ambiguous — human call"
    else:
        doc_only = [e for e in per_url if e["vendor_documented"]]
        if len(doc_only) == 1:
            canonical, confidence, reason = doc_only[0]["url"], "low", \
                "none responded live; the single vendor-documented URL is preferred"
        else:
            canonical, confidence, reason = None, "review", \
                "no live response and no conclusive vendor documentation"

    aliases = [e["url"] for e in per_url if e["url"] != canonical] if canonical else []
    return {"group": group, "canonical": canonical, "aliases": aliases,
            "confidence": confidence, "reason": reason,
            "per_url": per_url,
            "vendor_documented_urls": sorted(documented)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("workdir", help="dir holding intake_report.json")
    ap.add_argument("-o", "--output", default=None,
                    help="output JSON (default <workdir>/resolutions.json)")
    args = ap.parse_args()

    report_path = os.path.join(args.workdir, "intake_report.json")
    if not os.path.isfile(report_path):
        print("ERROR: no intake_report.json in %s — run intake.py first" % args.workdir,
              file=sys.stderr)
        sys.exit(2)

    with open(report_path) as f:
        report = json.load(f)

    # Collect unique flagged groups (dedupe — every member row repeats its group).
    groups, seen = [], set()
    for c in report.get("candidates", []):
        g = tuple(sorted(c.get("group", [])))
        if g and g not in seen:
            seen.add(g)
            groups.append(list(g))

    if not groups:
        print("resolve_duplicates: no flagged duplicate groups in %s" % report_path,
              file=sys.stderr)

    resolutions = []
    for g in groups:
        if not all(ssrf_ok(u) for u in g):
            resolutions.append({"group": g, "canonical": None, "aliases": [],
                                "confidence": "review",
                                "reason": "group contains a blocked/private URL — skipped",
                                "per_url": [], "vendor_documented_urls": []})
            continue
        resolutions.append(resolve_group(g))

    outpath = args.output or os.path.join(args.workdir, "resolutions.json")
    with open(outpath, "w") as f:
        json.dump(resolutions, f, indent=2)

    # Human-facing summary to stderr (chat surfaces this — endpoints are
    # highlighted, never silently dropped).
    print("resolve_duplicates: %d group(s) -> %s" % (len(resolutions), outpath),
          file=sys.stderr)
    for r in resolutions:
        if r["canonical"]:
            print("  [%s] KEEP %s" % (r["confidence"], r["canonical"]), file=sys.stderr)
            for a in r["aliases"]:
                print("         alias (reviewed): %s" % a, file=sys.stderr)
            print("         why: %s" % r["reason"], file=sys.stderr)
        else:
            print("  [REVIEW] no auto-resolution: %s" % "  <->  ".join(r["group"]),
                  file=sys.stderr)
            print("         why: %s" % r["reason"], file=sys.stderr)
            for e in r["per_url"]:
                print("           - %s  alive=%s status=%s vendor_doc=%s"
                      % (e["url"], e["alive"], e["status"], e["vendor_documented"]),
                      file=sys.stderr)


if __name__ == "__main__":
    main()
