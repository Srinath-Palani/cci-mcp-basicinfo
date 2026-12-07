#!/usr/bin/env python3
"""
mcp-basicinfo-validator — Phase 3 live probe sweep (v1.20.0, 2026-12-07).

Hardened re-probe harness for batch/master CSVs. Every fix below traces to a
live defect from the 2026-12-07 Set8 validation session (498 endpoints):

  B1  SSRF guard resolves AF_INET ONLY. macOS getaddrinfo(AF_INET6) returns
      IPv4-mapped ::ffff:a.b.c.d addresses, which ipaddress flags private/
      reserved — the first Set8 sweep skipped 188/498 endpoints as
      "private/unresolvable host" (false positives).
  B2  The initialize probe FOLLOWS REDIRECTS (-L) and records the effective
      final URL. The Set8 sweep classified 30x responses as OTHER and needed
      5 manual re-probes (thesignup, trayo, vedavisor, washlib, whatcanido).
  B3  DEAD requires the full retry ladder mechanically: POST (10s) -> GET
      (30s) -> only then DEAD, plus a recorded last_seen timestamp so a later
      re-run can distinguish "platform pause" (top-gun vercel recovered within
      the hour) from "gone" (aftership 404, stable).
  B4  TLS verification uses openssl s_client for BOTH -tls1_2 and -tls1_3
      handshakes. curl --tlsv1.2 timeouts on slow servers proved meaningless
      (6/6 curl-timeout hosts completed openssl TLS 1.2 handshakes fine), and
      curl cannot report the negotiated version at all.
  B5  Brotli bodies (curl error 61, unrecognized content encoding) fall back
      to a no-redirect --compressed fetch and are never treated as evidence.

NO AUTHENTICATION EVER (unauthenticated probes only). No GitHub API.
Read-only with respect to any CSV it inspects; results are written ONLY to
the JSON path the caller chooses.

Usage:
  probe_sweep.py <batch.csv> [results.json]   # probes every endpoint_url row
                                               # (default results: ./probe_results.json
                                               #  next to the batch file)
Output JSON: one record per endpoint — live class (OPEN / OAUTH-GATED /
KEY-GATED(bare 401-403) / KEY-GATED(402 payment) / DEAD / TEMPORARILY-DOWN /
UNREACHABLE / OTHER(status)), http_status, www_authenticate,
final_url (after redirects), tls12/tls13 handshake results, last_seen.
KEY-vs-OAUTH split decided by the WWW-Authenticate header, never a bare code:
a 401/403 carrying Bearer/resource_metadata is OAUTH-GATED; a bare 401/403 or
a 402 is KEY-GATED.
"""

__version__ = "1.20.0"

import csv
import ipaddress
import json
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
INIT = ('{"jsonrpc":"2.0","id":1,"method":"initialize","params":{'
        '"protocolVersion":"2025-06-18","capabilities":{},'
        '"clientInfo":{"name":"basicinfo-validator","version":"' + __version__ + '"}}}')


# ---------------------------------------------------------------- B1: SSRF guard

def ssrf_guard(url):
    """B1: AF_INET only. IPv4-mapped ::ffff: results from AF_INET6 lookups on
    macOS are false 'private' hits — never consult the AF_INET6 family."""
    try:
        host = urlparse(url).hostname
        if not host:
            return False
        for a in socket.getaddrinfo(host, None, socket.AF_INET):
            ip = ipaddress.ip_address(a[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
        return True
    except (socket.gaierror, ValueError, UnicodeError):
        return False


# ---------------------------------------------------------------- helpers

def run(args, timeout):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"


def header_block(out):
    """Parse the last HTTP header block from a -i style curl output."""
    blocks = [b for b in out.split("\r\n\r\n") if b.strip()]
    h, status = {}, None
    for line in (blocks[-2] if len(blocks) > 1 else blocks[0] if blocks else "").splitlines():
        if line.startswith("HTTP/"):
            try:
                status = int(line.split()[1])
            except (IndexError, ValueError):
                pass
        elif ":" in line:
            k, v = line.split(":", 1)
            h[k.strip().lower()] = v.strip()
    return status, h


def tls_handshake(host, tlsver):
    """B4: openssl s_client handshake test. Returns True/False/None(untested)."""
    try:
        p = subprocess.run(["openssl", "s_client", "-connect", f"{host}:443", f"-{tlsver}"],
                           input="\n", capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired:
        return False
    # "Cipher is" appears in the session summary ONLY after a completed
    # handshake (formats vary: "New, TLSv1/SSLv3, Cipher is …",
    # "New, TLSv1.3, Cipher is …"). Verify return code 0 = cert ok.
    return bool(__import__("re").search(r"Cipher is", p.stdout))


# ---------------------------------------------------------------- probe (B2/B3/B5)

def probe(url):
    if not ssrf_guard(url):
        return {"url": url, "class": "UNREACHABLE",
                "error": "SSRF-guard: private/unresolvable host",
                "last_seen": None}
    res = {"url": url, "last_seen": time.strftime("%Y-%m-%dT%H:%M:%S%z")}

    # B2: follow redirects; record the effective final URL.
    rc, out, err = run(["curl", "-sS", "--compressed", "-k", "-i", "-L",
                        "--connect-timeout", "8", "--max-time", "15",
                        "--max-redirs", "3", "-A", UA,
                        "-X", "POST", url,
                        "-H", "Content-Type: application/json",
                        "-H", "Accept: application/json, text/event-stream",
                        "-d", INIT], timeout=25)
    res["post_rc"] = rc
    # B5: brotli redirect hop (curl 61) — retry the hop without -L.
    if rc != 0 and "content encoding" in (err or ""):
        rc, out, err = run(["curl", "-sS", "--compressed", "-k", "-i",
                            "--connect-timeout", "8", "--max-time", "15",
                            "-A", UA, "-X", "POST", url,
                            "-H", "Content-Type: application/json",
                            "-H", "Accept: application/json, text/event-stream",
                            "-d", INIT], timeout=25)
        res["brotli_fallback"] = True
    # final URL after redirects (plain GET, cheap, -w)
    _rc, wout, _ = run(["curl", "-sS", "-o", "/dev/null", "-w", "%{url_effective}",
                        "--compressed", "-k", "-L", "--connect-timeout", "5",
                        "--max-time", "12", "--max-redirs", "3", "-A", UA, url],
                       timeout=20)
    if _rc == 0 and wout.strip():
        res["final_url"] = wout.strip()

    status, h = header_block(out)
    res["http_status"] = status
    res["www_auth"] = h.get("www-authenticate", "")
    res["content_type"] = h.get("content-type", "")

    # B3: DEAD ladder — a single timeout is never proof of dead. Retry with a
    # longer timeout and GET before any DEAD/UNREACHABLE verdict.
    if status is None:
        rc2, out2, _ = run(["curl", "-sS", "--compressed", "-k", "-i", "-L",
                            "--connect-timeout", "10", "--max-time", "30",
                            "--max-redirs", "3", "-A", UA, "-X", "GET", url,
                            "-H", "Accept: application/json, text/event-stream"],
                           timeout=40)
        status2, h2 = header_block(out2)
        if status2 is not None:
            status, h = status2, h2
            res["get_retry"] = True
            res["http_status"] = status2
            res["www_auth"] = h2.get("www-authenticate", "")

    # classification — auth split by WWW-Authenticate, never a bare code
    if status is None:
        cls = "UNREACHABLE"          # B3: only after the 30s GET ladder
        res["last_seen"] = None
    elif status in (200, 201, 202) or status == 406:
        cls = "OPEN"                 # 406 = MCP-aware dual-Accept ask (Set8 case)
    elif status in (401, 403):
        wa = (res.get("www_auth") or "").lower()
        cls = "OAUTH-GATED" if ("bearer" in wa or "resource_metadata" in wa) \
            else "KEY-GATED(bare 401/403)"
    elif status == 402:
        cls = "KEY-GATED(402 payment)"
    elif status in (404, 410):
        cls = "DEAD(404/410)"
    elif status >= 500:
        cls = "TEMPORARILY-DOWN(5xx)"
    else:
        cls = f"OTHER({status})"
    res["class"] = cls

    # B4: openssl TLS handshake checks (1.2 + 1.3) on the final host
    fhost = urlparse(res.get("final_url") or url).hostname
    if fhost:
        res["tls12"] = tls_handshake(fhost, "tls1_2")
        res["tls13"] = tls_handshake(fhost, "tls1_3")
    return res


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    batch = argv[0] if argv else None
    if not batch:
        print(__doc__)
        return 2
    out_path = argv[1] if len(argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(batch)), "probe_results.json")
    with open(batch, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    urls, seen = [], set()
    for r in rows:
        u = (r.get("endpoint_url") or "").split(" (")[0].strip()
        if u and u not in seen:
            seen.add(u)
            urls.append(u)
    print(f"probing {len(urls)} endpoints -> {out_path}", flush=True)
    results = []
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = {ex.submit(probe, u): u for u in urls}
        for n, fut in enumerate(as_completed(futs), 1):
            try:
                results.append(fut.result())
            except Exception as e:  # never lose the sweep to one bad row
                results.append({"url": futs[fut], "class": "ERROR", "error": str(e)})
            if n % 50 == 0:
                print(f"{n}/{len(urls)}", flush=True)
    with open(out_path, "w") as f:
        json.dump(results, f, indent=1)
    from collections import Counter
    print(Counter(r.get("class", "ERROR") for r in results))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
