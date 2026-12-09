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

def _do_full(req):
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            # 2 MB cap: a tools/list for a large server (200+ tools) exceeds 100 KB.
            return r.status, dict(r.headers.items()), r.read(2_000_000).decode(errors="replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read(20_000).decode(errors="replace")
        except Exception:
            body = ""
        return e.code, dict(e.headers.items()) if e.headers else {}, body
    except Exception:
        return None, {}, ""


def _do(req):
    status, _headers, body = _do_full(req)
    return status, body


def _post_full(url, body, headers=None):
    h = {"Content-Type": "application/json",
         "Accept": "application/json, text/event-stream",
         "User-Agent": UA, "MCP-Protocol-Version": "2025-06-18"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=h, method="POST")
    return _do_full(req)


def _post(url, body, headers=None):
    status, _headers, resp = _post_full(url, body, headers)
    return status, resp


def _jsonrpc(body):
    """Parse JSON-RPC from a plain-JSON or SSE body."""
    for c in reversed(re.findall(r"data:\s*(\{.*\})", body or "") + [(body or "").strip()]):
        try:
            obj = json.loads(c)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(obj, dict) and ("jsonrpc" in obj or "result" in obj or "error" in obj):
            return obj
    return None


def probe_initialize(url):
    """POST initialize; return (alive:bool, status, detail)."""
    if not ssrf_ok(url):
        return False, None, "blocked-ssrf"
    status, _ = _post(url, INIT_BODY)
    alive = status in _ALIVE_STATUSES
    return alive, status, ("http %s" % status) if status else "no-response"


def tools_fingerprint(url):
    """initialize -> notifications/initialized -> tools/list; hash the sorted
    tool names+schemas. Two URLs with the SAME fingerprint serve the SAME server
    (the deterministic same-server proof); different fingerprints are different
    products. Returns (fingerprint|None, tool_count). Never renders tool data."""
    if not ssrf_ok(url):
        return None, 0
    import hashlib
    status, headers, _body = _post_full(url, INIT_BODY)
    if status not in _ALIVE_STATUSES:
        return None, 0
    hlow = {k.lower(): v for k, v in headers.items()}
    sid = hlow.get("mcp-session-id")
    hdr = {"mcp-session-id": sid} if sid else {}
    _post(url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, hdr)
    _, tbody = _post(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, hdr)
    obj = _jsonrpc(tbody) or {}
    tools = (obj.get("result") or {}).get("tools") or []
    if not tools:
        return None, 0
    sig = json.dumps(sorted((t.get("name"), t.get("inputSchema")) for t in tools),
                     sort_keys=True)
    return hashlib.sha256(sig.encode()).hexdigest()[:16], len(tools)


def vendor_documented_urls(url):
    """Fetch the vendor's endpoint map and collect every URL it documents:
    /.well-known/mcp/server.json, server-card.json, mcp.json (JSON) and
    /llms.txt (plain text, host-matching URLs only). Returns a set of strings."""
    if not ssrf_ok(url):
        return set()
    p = urllib.parse.urlsplit(url)
    base = "%s://%s" % (p.scheme, p.netloc)
    host = (p.hostname or "").lower()
    found = set()
    for wk in ("/.well-known/mcp/server.json", "/.well-known/mcp/server-card.json",
               "/.well-known/mcp.json"):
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
    req = urllib.request.Request(base + "/llms.txt", headers={"User-Agent": UA})
    status, body = _do(req)
    if status == 200 and body:
        for u in re.findall(r"https?://[^\s)\"'<>]+", body):
            if (urllib.parse.urlsplit(u).hostname or "").lower() == host:
                found.add(u.rstrip(".,;"))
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
        fp, n_tools = tools_fingerprint(u) if alive else (None, 0)
        per_url.append({"url": u, "alive": alive, "status": status, "detail": detail,
                        "fingerprint": fp, "tool_count": n_tools})

    # Vendor-documented set = union across the group's hosts.
    documented = set()
    for u in group:
        documented |= vendor_documented_urls(u)
    documented_norm = {_norm(d) for d in documented}

    for entry in per_url:
        entry["vendor_documented"] = _norm(entry["url"]) in documented_norm

    live = [e for e in per_url if e["alive"]]
    live_doc = [e for e in live if e["vendor_documented"]]
    fps = {e["fingerprint"] for e in live if e["fingerprint"]}
    same_server = len(fps) == 1 and all(e["fingerprint"] for e in live)
    distinct_servers = len(fps) > 1

    # Tools fingerprint (2026-12-07) settles same-server vs distinct-product:
    # identical tools/list => ONE server (pick the canonical); different => keep
    # both rows and annotate them as distinct products.
    if distinct_servers:
        return {"group": group, "canonical": None, "aliases": [],
                "confidence": "distinct", "reason":
                "different tools/list fingerprints — DISTINCT products on one host; "
                "keep both rows (annotate the relationship, do not merge)",
                "same_server": False, "per_url": per_url,
                "vendor_documented_urls": sorted(documented)}

    # Decision ladder — keep live + vendor-documented first, then live, then
    # vendor-documented; otherwise human review.
    def _rank(e):
        # Shallowest path first, then a non-www host, then alphabetical.
        p = urllib.parse.urlsplit(e["url"])
        depth = len(p.path.strip("/").split("/")) if p.path.strip("/") else 0
        return (depth, (p.hostname or "").startswith("www."), p.hostname or "")

    if same_server and live_doc:
        pick = sorted(live_doc, key=_rank)[0]["url"]
        canonical, confidence, reason = pick, "high", \
            "identical tools/list fingerprint (same server) + vendor-documented"
    elif same_server and live:
        # same server, vendor doc silent: prefer the shallowest path / non-www host
        canonical, confidence, reason = sorted(live, key=_rank)[0]["url"], "high", \
            "identical tools/list fingerprint — same server; canonical = shallowest path, non-www host"
    elif len(live_doc) == 1:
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
            "same_server": bool(same_server),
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
        if r.get("confidence") == "distinct":
            print("  [DISTINCT] keep both rows: %s" % "  <->  ".join(r["group"]),
                  file=sys.stderr)
            print("         why: %s" % r["reason"], file=sys.stderr)
            for e in r["per_url"]:
                print("           - %s  tools=%s fp=%s"
                      % (e["url"], e["tool_count"], e["fingerprint"]), file=sys.stderr)
        elif r["canonical"]:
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
