#!/usr/bin/env python3
"""canonical_endpoint.py — pick the canonical URL among same-server endpoint variants.

2026-12-07 user rule: when an endpoint looks like a variant of another mount of the
SAME server, the advanced / updated / root endpoint wins, decided by a live,
unauthenticated initialize probe — never by guesswork:

  /mcp + /mcp/sse, /v1/sse   SSE legacy variant   -> prefer the streamable base if it answers
  /mcp/mcp                   doubled mount        -> prefer /mcp if it answers
  /v1/ + /v2/                version advance      -> prefer the newer version if it answers
  host/mcp + host (root)     root preference      -> prefer ROOT only if root completes the
                                                     initialize handshake (a gated or health-JSON
                                                     root does NOT earn the root URL)
  root that is not MCP       root fallback        -> use /mcp if it answers (live or auth-gated)

No auth, no GitHub. Safety: browser UA, curl --connect-timeout/--max-time/--max-redirs,
private-IP/localhost hosts are never probed.

Usage:
  canonical_endpoint.py URL [URL ...]      # prints one JSON object per URL
Library:
  choose(url, prober=probe) -> (canonical_url, reason)   # prober(url) -> score 0/1/2
Scores: 2 = initialize handshake answered (JSON-RPC), 1 = endpoint exists but auth-gated
(401/402/403 with an auth challenge), 0 = dead / not MCP / blocked.
"""
import ipaddress
import json
import re
import subprocess
import sys
import urllib.parse

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
INIT = ('{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":'
        '"2025-06-18","capabilities":{},"clientInfo":{"name":"canonical-probe","version":"1.0"}}}')


def _split(url):
    u = urllib.parse.urlparse(url.strip())
    return u.scheme, u.netloc, u.path.rstrip("/"), u.query


def _join(scheme, netloc, path, query=""):
    return f"{scheme}://{netloc}{path}" + (f"?{query}" if query else "")


def is_private_host(host):
    host = (host or "").split(":")[0].lower()
    if host in ("localhost", ""):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return False


def classify(code, content_type, body, www_auth):
    """Map one probe response to a score: 2 handshake, 1 auth-gated MCP, 0 otherwise."""
    code = str(code)
    body = body or ""
    if code in ("200", "201"):
        if '"jsonrpc"' in body and ("serverInfo" in body or '"result"' in body):
            return 2
        if body.lstrip().startswith("event:") and "jsonrpc" in body:
            return 2
        return 0  # health JSON / HTML / AWS-coral error: not an MCP handshake
    if code in ("401", "402"):
        return 1
    if code == "403":
        w = (www_auth or "").lower()
        return 1 if ("bearer" in w or "resource_metadata" in w) else 0
    return 0


def probe(url):
    """Live unauthenticated initialize probe -> score (0/1/2)."""
    host = urllib.parse.urlparse(url).hostname or ""
    if is_private_host(host):
        return 0
    # --compressed: many servers gzip the initialize body; without it the body is binary
    # garbage and a live handshake scores 0 (live bug: claribi, maha-os, makeitrun, masaro)
    base = ["curl", "-s", "--compressed", "--connect-timeout", "5", "--max-time", "12", "--max-redirs", "3",
            "-X", "POST", "-H", "Content-Type: application/json",
            "-H", "Accept: application/json, text/event-stream", "-H", f"User-Agent: {UA}",
            "--data", INIT]
    try:
        hdr = subprocess.run(base[:1] + ["-D", "-", "-o", "/dev/null"] + base[1:] + [url],
                             capture_output=True, timeout=20)
        body = subprocess.run(base + [url], capture_output=True, timeout=20)
    except (subprocess.TimeoutExpired, OSError):
        return 0
    code = ct = wa = ""
    for line in hdr.stdout.decode("utf-8", "replace").splitlines():
        low = line.lower()
        if line.startswith("HTTP/"):
            code = line.split()[1] if len(line.split()) > 1 else ""
        elif low.startswith("content-type"):
            ct = line.split(":", 1)[1].strip()
        elif low.startswith("www-authenticate"):
            wa = line.split(":", 1)[1].strip()
    return classify(code, ct, body.stdout.decode("utf-8", "replace")[:600], wa)


def choose(url, prober=probe):
    """Return (canonical_url, reason). Stages run in order; each may rewrite the URL."""
    scheme, netloc, path, query = _split(url)
    if not scheme or not netloc:
        return url, "unparseable"
    cur, reasons = _join(scheme, netloc, path, query), []

    # Stage 1 — SSE legacy suffix (any depth) -> streamable base
    if path.endswith("/sse"):
        alt = _join(scheme, netloc, path[:-4], query)
        if prober(alt) >= 1:
            cur, path = alt, path[:-4]
            reasons.append("sse-variant -> streamable base")
    # Stage 2 — doubled mount /mcp/mcp -> /mcp
    if path.endswith("/mcp/mcp"):
        alt = _join(scheme, netloc, path[:-4], query)
        if prober(alt) >= 1:
            cur, path = alt, path[:-4]
            reasons.append("doubled /mcp mount -> /mcp")
    # Stage 3 — version advance /vN/ -> /vN+1/ (never rewrite Supabase /functions/v1/)
    m = re.search(r"/v(\d+)(?=/|$)", path)
    if m and int(m.group(1)) < 9 and "/functions/v" not in path:
        n = int(m.group(1))
        alt_path = path[:m.start()] + f"/v{n + 1}" + path[m.end():]
        alt = _join(scheme, netloc, alt_path, query)
        if prober(alt) >= 1 and prober(alt) >= prober(cur):
            cur, path = alt, alt_path
            reasons.append(f"version advance v{n} -> v{n + 1}")
    # Stage 4 — root preference: /mcp -> root ONLY when root completes the handshake
    if path == "/mcp":
        alt = _join(scheme, netloc, "", query)
        if prober(alt) == 2:
            cur, path = alt, ""
            reasons.append("root completes initialize handshake -> root preferred")
    # Stage 5 — root fallback: root is not MCP, /mcp is (live or gated)
    elif path == "":
        if prober(cur) == 0:
            alt = _join(scheme, netloc, "/mcp", query)
            if prober(alt) >= 1:
                cur = alt
                reasons.append("root is not MCP -> /mcp mount")
    return cur, "; ".join(reasons) or "unchanged"


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    for u in argv:
        canon, why = choose(u)
        print(json.dumps({"input": u, "canonical": canon, "reason": why}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
