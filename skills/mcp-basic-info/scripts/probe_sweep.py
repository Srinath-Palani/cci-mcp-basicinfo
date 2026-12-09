#!/usr/bin/env python3
"""
probe_sweep.py — mcp-basic-info Step 1 unauthenticated probe sweep.

Reads a CSV (or .txt of bare URLs) of MCP endpoints, runs ONE no-auth probe pass
per endpoint in parallel, and emits a per-endpoint JSON classification:

  OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / DEAD
  + http_status, WWW-Authenticate header, Mcp-Session-Id presence,
    /sse and /mcp structure, TLS 1.3 / TLS 1.2 probe results,
    oauth-protected-resource metadata (classification signal only).
  (protocolVersion / capabilities / serverInfo name+title intentionally NOT
  captured — their ground truth needs an authenticated session; out of scope.)

NEVER sends credentials of any kind. Read-only network probes + public well-knowns.
NO dependency on any other skill or script.

Usage:
  python3 probe_sweep.py endpoints.csv -o sweep_out.json [--batch-size 50] [--workers 20]

Input CSV: header row with endpoint_url column (input_name/name optional). Bare .txt: one URL per line.
Output: JSON array, one object per endpoint (fields below), sorted by input order.
"""

import argparse
import concurrent.futures as cf
import csv
import ipaddress
import json
import os
import re
import socket
import sys
import gzip
import urllib.error
import zlib
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
TIMEOUT = 15


def ip_is_blocked(ip_str: str) -> bool:
    """True if the IP (v4 or v6) is private/loopback/link-local/multicast/
    reserved/unspecified — the SSRF blocklist. IPv4-mapped IPv6 (::ffff:a.b.c.d)
    is unwrapped first — classifying the mapped form would mark every public
    IPv4 host as private."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None) is not None:
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def host_is_blocked(host: str) -> bool:
    """Literal-IP block check that also catches integer/hex IPv4 notations
    (2130706433, 0x7f000001) and bracketed IPv6."""
    if host == "localhost":
        return True
    h = host.strip("[]")
    if ip_is_blocked(h):
        return True
    # Only plausible IPv4 spellings through the permissive inet_aton (it would
    # parse a single-label hostname as 0.0.x.y otherwise).
    if re.fullmatch(r"(0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)(\.(0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)){0,3}", h):
        try:
            return ip_is_blocked(socket.inet_ntoa(socket.inet_aton(h)))
        except (OSError, ValueError):
            return False
    return False


def ssrf_guard(url: str) -> bool:
    """Reject private/loopback/link-local targets before any request —
    literal host first, then every resolved IP (DNS re-check)."""
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
        if not host or host_is_blocked(host):
            return False
        for fam in (socket.AF_INET, socket.AF_INET6):
            try:
                infos = socket.getaddrinfo(host, None, fam)
            except socket.gaierror:
                continue
            for info in infos:
                if ip_is_blocked(info[4][0]):
                    return False
        return True
    except Exception:
        return False


def http_post(url: str, body: dict) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                 "User-Agent": UA, "MCP-Protocol-Version": "2025-06-18"},
        method="POST")
    return _do(req)


def http_get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json, text/event-stream"})
    return _do(req)


def decode_body(raw: bytes, content_encoding: str) -> str:
    """Decode a response body. Servers may force gzip/deflate even without Accept-Encoding;
    undecoded bytes read as binary garbage and lose serverInfo/protocolVersion (live bug
    2026-12-07: claribi, maha-os, makeitrun, masaro)."""
    enc = (content_encoding or "").lower()
    try:
        if "gzip" in enc or raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        elif "deflate" in enc:
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    except (OSError, zlib.error, EOFError):
        pass
    return raw.decode(errors="replace")


def _do(req) -> dict:
    out = {"status": None, "headers": {}, "www_authenticate": None, "mcp_session_id": None, "body": ""}
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            out["status"] = r.status
            out["headers"] = {k.lower(): v for k, v in r.headers.items()}
            out["www_authenticate"] = r.headers.get("WWW-Authenticate")
            out["mcp_session_id"] = r.headers.get("Mcp-Session-Id") or r.headers.get("mcp-session-id")
            out["body"] = decode_body(r.read(200_000), r.headers.get("Content-Encoding", ""))
    except urllib.error.HTTPError as e:
        out["status"] = e.code
        out["headers"] = {k.lower(): v for k, v in e.headers.items()} if e.headers else {}
        out["www_authenticate"] = e.headers.get("WWW-Authenticate") if e.headers else None
        out["mcp_session_id"] = e.headers.get("Mcp-Session-Id") if e.headers else None
        try:
            out["body"] = decode_body(e.read(20_000), e.headers.get("Content-Encoding", "") if e.headers else "")
        except Exception:
            out["body"] = ""
    except Exception as e:
        out["status"] = None
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def extract_sse_json(body: str) -> dict:
    """Parse an SSE-framed JSON-RPC response (data: {...} lines)."""
    for line in body.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            payload = line[5:].strip()
            try:
                obj = json.loads(payload)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
    try:
        obj = json.loads(body)
        return obj if isinstance(obj, dict) else {}
    except json.JSONDecodeError:
        return {}


def classify(status, www_auth, body) -> str:
    # 2026-12-03 (S1): the OAuth signal is ANY of bearer / resource_metadata /
    # oauth in the WWW-Authenticate header (case-insensitive) — not only the
    # literal resource_metadata. Vendors send variants ("Bearer realm=…",
    # "Bearer resource_metadata=…", "OAuth …"); a bare Bearer challenge IS OAuth.
    wa = (www_auth or "").lower()
    oauth_hint = wa and ("bearer" in wa or "resource_metadata" in wa or "oauth" in wa)
    if status == 200:
        return "OPEN"
    if status in (401, 407):
        if oauth_hint:
            return "OAUTH-GATED"
        return "KEY-GATED"
    if status == 403:
        # A 403 whose body names a SPECIFIC auth/token error is an auth gate (AWS
        # SigV4-style: MissingAuthenticationTokenException), NOT a WAF/bot block.
        # Markers must be specific signatures — generic words like "authentication"
        # appear on WAF interstitial pages and would invert the classification.
        b = (body or "").lower()
        auth_markers = ("missingauthenticationtoken", "missing authentication token",
                        "x-amzn-errortype", "invalidtoken", "invalid_token",
                        "token is required", "api key required", "api key",
                        "invalid api key", "apikey")
        if oauth_hint:
            return "OAUTH-GATED"
        if any(m in b for m in auth_markers):
            return "KEY-GATED"
        return "WAF-BLOCKED"  # credential was never evaluated (Cloudflare etc.)
    if status == 402:
        return "KEY-GATED"
    if status == 405:
        # 405 (Method Not Allowed) on the POST initialize PROVES the route exists
        # (2026-12-03, S3 — IP Address API case): the server is telling us the
        # path is real but wants a different method (GET-only SSE transport).
        # Never classify a 405 as DEAD/UNREACHABLE — the endpoint is alive; the
        # transport is SSE-shaped. classify() here runs AFTER the POST initialize
        # (probe_one already POSTs), so a 405 = route-exists / GET-only.
        return "OPEN"
    if status == 429:
        # Rate-limited ≠ auth-gated: a 429 says "slow down", not "you need a key"
        # (plausible even unauthenticated, mid-sweep with 20 parallel workers).
        # Resolved by the retry pass — only a PERSISTENT 429 is treated as gated.
        return "RATE-LIMITED"
    if status in (502, 503, 504, 522, 523, 530, 1042):
        # TRANSIENT-DOWN ≠ DEAD (2026-12-01 user rule): gateway-alive 5xx states
        # (Cloudflare 502/522/530/1042, generic 502/503/504) mean the EDGE answers
        # but the ORIGIN is not responding right now — that is not provably
        # permanent. Vercel/Render cold-start hiccups and Railway 502 "Application
        # failed to respond" fall here too. Only the retry pass decides: if the
        # state PERSISTS after retry it is still reported TEMPORARILY DOWN (never
        # DEAD — a later run may find it alive; a live 2026-12-01 recheck revived
        # a2a-artifact-handoff.onrender.com after a Render cold-start DEAD misread).
        return "TRANSIENT-DOWN"
    return "DEAD"  # no status (timeout/DNS) or any non-auth, non-OK code


def tls_probe(host: str) -> dict:
    """TLS probes via curl (NOT the Python ssl module — the system Python's OpenSSL
    build can lack TLS 1.3 and then 'negotiates' 1.2 for every host, a client-side
    false negative; curl on macOS is properly linked. Pattern #36 discipline):
      Probe A (uncapped): curl -sv, grep 'SSL connection using' — reports the
        actually-negotiated version. NEVER --tlsv1.3/--tls-max 1.3 (curl code-4 trap).
      Probe B (TLS 1.2 floor): --tlsv1.2 --tls-max 1.2 — reliably built into libcurl.
    Both probes ALWAYS run — no short-circuit (a server can support both).
    """
    import subprocess
    out = {"probe_a": None, "probe_b": None, "error": None}
    base = ["curl", "-sv", "--connect-timeout", "5", "--max-time", "10"]
    try:
        a = subprocess.run(base + [f"https://{host}"], capture_output=True, text=True, timeout=15)
        for line in (a.stdout + a.stderr).splitlines():
            if "SSL connection using" in line:
                out["probe_a"] = line.split("using")[-1].strip()
                break
    except Exception as e:
        out["error"] = f"probeA:{type(e).__name__}"
    try:
        b = subprocess.run(base + ["--tlsv1.2", "--tls-max", "1.2", f"https://{host}"],
                           capture_output=True, text=True, timeout=15)
        for line in (b.stdout + b.stderr).splitlines():
            if "SSL connection using" in line:
                out["probe_b"] = line.split("using")[-1].strip()
                break
        if out["probe_b"] is None and b.returncode != 0:
            out["probe_b"] = f"fail:curl{b.returncode}"  # server rejected the 1.2 floor
    except Exception as e:
        out["error"] = (out["error"] or "") + f" probeB:{type(e).__name__}"
    return out


def probe_one(row: dict) -> dict:
    url = row["endpoint_url"].strip()
    result = {"input_name": row.get("input_name", ""), "name": row.get("name", ""), "endpoint_url": url,
              "class": "SKIPPED", "http_status": None, "error": None,
              "www_authenticate": None, "mcp_session_id": None,
              "sse_endpoint": None, "mcp_endpoint": None, "garbage_control": None,
              "tls": None, "protected_resource": None, "as_metadata": None}

    if not ssrf_guard(url):
        result["class"] = "BLOCKED-SSRF"
        result["error"] = "private/loopback target rejected"
        return result

    parsed = urllib.parse.urlsplit(url)
    base = f"{parsed.scheme}://{parsed.netloc}"

    # 1) initialize probe (unauthenticated) — used ONLY for endpoint classification
    #    (http_status + WWW-Authenticate). protocolVersion / capabilities /
    #    serverInfo name+title are intentionally NOT captured: their ground truth
    #    needs a successful session and they are out of scope for this skill.
    init_body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                            "clientInfo": {"name": "mcp-basic-info-probe", "version": "1.0.0"}}}
    init = http_post(url, init_body)
    result["http_status"] = init["status"]
    result["www_authenticate"] = init["www_authenticate"]
    result["mcp_session_id"] = init["mcp_session_id"]
    result["error"] = init.get("error")
    result["class"] = classify(init["status"], init["www_authenticate"], init["body"])

    # 2) transport endpoint-structure probes (both always)
    sse = http_get(f"{base}/sse")
    result["sse_endpoint"] = {"status": sse["status"]}
    mcp_probe = http_post(f"{base}/mcp", init_body) if not url.rstrip("/").endswith("/mcp") else init
    result["mcp_endpoint"] = {"status": mcp_probe["status"],
                              "mcp_session_id": mcp_probe["mcp_session_id"]}
    # garbage-path control (uniform-gateway trap): only when gateway 403s everything
    if init["status"] == 403 or sse["status"] == 403:
        garbage = http_get(f"{base}/nonexistent-garbage-zzz")
        result["garbage_control"] = {"status": garbage["status"]}

    # 3) well-knowns (host root)
    for wk, key in (("/.well-known/oauth-protected-resource", "protected_resource"),
                    ("/.well-known/oauth-authorization-server", "as_metadata")):
        resp = http_get(f"{base}{wk}")
        if resp["status"] == 200:
            try:
                result[key] = json.loads(resp["body"])
            except json.JSONDecodeError:
                result[key] = {"raw": resp["body"][:500]}

    # 4) TLS probes (both always — https only)
    if parsed.scheme == "https":
        result["tls"] = tls_probe(parsed.netloc)

    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("-o", "--output", default=None,
                    help="output file (explicit path always wins, resolved against the "
                         "CWD; default: $MCP_SERVERINFO_OUTPUT_DIR/sweep_out.json)")
    ap.add_argument("--batch-size", type=int, default=50, help="endpoints per chunk (max 50 per wave)")
    ap.add_argument("--workers", type=int, default=20)
    args = ap.parse_args()

    rows = []
    if args.input.endswith(".csv"):
        with open(args.input) as f:
            for r in csv.DictReader(f):
                if r.get("endpoint_url"):
                    rows.append({"input_name": r.get("input_name", ""), "name": r.get("name", ""), "endpoint_url": r["endpoint_url"]})
    else:
        with open(args.input) as f:
            for i, line in enumerate(l.strip() for l in f if l.strip()):
                rows.append({"input_name": str(i + 1), "name": "", "endpoint_url": line})

    if args.batch_size > 50:
        print("ERROR: batch-size capped at 50 per wave (skill batch policy)", file=sys.stderr)
        sys.exit(1)

    # Output-path precedence: an explicit -o/--output ALWAYS wins and resolves
    # against the CWD (never silently redirected by the env var). The env var
    # only supplies the default location when -o is omitted.
    if args.output:
        outpath = os.path.abspath(args.output)
    else:
        env_dir = os.environ.get("MCP_SERVERINFO_OUTPUT_DIR")
        env_dir = os.path.expanduser(env_dir) if env_dir else os.getcwd()  # '~' does NOT expand in os.environ reads
        outpath = os.path.join(env_dir, "sweep_out.json")
    os.makedirs(os.path.dirname(outpath) or ".", exist_ok=True)

    results = []
    for start in range(0, len(rows), args.batch_size):
        chunk = rows[start:start + args.batch_size]
        print(f"batch chunk {start // args.batch_size + 1}: {len(chunk)} endpoints", file=sys.stderr)
        with cf.ThreadPoolExecutor(max_workers=min(args.workers, len(chunk) or 1)) as ex:
            futs = {ex.submit(probe_one, r): r for r in chunk}
            for fut in cf.as_completed(futs):
                try:
                    results.append(fut.result())
                except Exception as e:
                    r = futs[fut]
                    results.append({"input_name": r["input_name"], "name": r["name"], "endpoint_url": r["endpoint_url"],
                                    "class": "PROBE-ERROR", "error": f"{type(e).__name__}: {e}"})
        # keep input order within chunk
        order = {r["endpoint_url"]: i for i, r in enumerate(rows)}
        results.sort(key=lambda x: order.get(x["endpoint_url"], 0))

    # retry pass for DEAD/TRANSIENT-DOWN/PROBE-ERROR/RATE-LIMITED (a single
    # timeout is NOT proof of dead; a single 429 is NOT proof of gating) —
    # rate-limited endpoints get a short backoff and go last
    import time
    rl = [r for r in results if r["class"] == "RATE-LIMITED"]
    for r in [x for x in results if x["class"] in ("DEAD", "TRANSIENT-DOWN", "PROBE-ERROR")]:
        row = {"input_name": r["input_name"], "name": r["name"], "endpoint_url": r["endpoint_url"]}
        retry = probe_one(row)
        if retry["class"] not in ("DEAD", "TRANSIENT-DOWN", "PROBE-ERROR", "BLOCKED-SSRF"):
            r.update(retry)
            r["retried"] = True
        elif retry["class"] == "TRANSIENT-DOWN" and r["class"] == "DEAD":
            # a dead-classified endpoint whose retry shows a gateway-alive 5xx is
            # at best transiently down — never keep the DEAD label from it
            r["class"] = "TRANSIENT-DOWN"
            r["retried"] = True
    if rl:
        time.sleep(5)  # let the rate-limit window slide before the retry
        for r in rl:
            row = {"input_name": r["input_name"], "name": r["name"], "endpoint_url": r["endpoint_url"]}
            retry = probe_one(row)
            if retry["class"] not in ("DEAD", "PROBE-ERROR", "BLOCKED-SSRF", "RATE-LIMITED"):
                r.update(retry)
                r["retried"] = True
            # a PERSISTENT 429 is genuinely throttled per-request: keep the honest
            # RATE-LIMITED class (endpoint_status detail says why) — never claim
            # KEY-GATED from a 429 alone.

    with open(outpath, "w") as f:
        json.dump(results, f, indent=2)

    # summary to stderr (chat stays clean)
    from collections import Counter
    c = Counter(r["class"] for r in results)
    print(f"\nsweep complete: {len(results)} endpoints -> {outpath}", file=sys.stderr)
    for k, v in c.most_common():
        print(f"  {k:15s} {v}", file=sys.stderr)


if __name__ == "__main__":
    main()
