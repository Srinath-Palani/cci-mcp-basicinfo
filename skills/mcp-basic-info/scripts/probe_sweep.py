#!/usr/bin/env python3
"""
probe_sweep.py — mcp-basic-info Step 1 unauthenticated probe sweep.

Reads a CSV (or .txt of bare URLs) of MCP endpoints, runs ONE no-auth probe pass
per endpoint in parallel, and emits a per-endpoint JSON classification:

  OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / DEAD
  + http_status, serverInfo.{name,title}, protocolVersion, capabilities,
    WWW-Authenticate header, Mcp-Session-Id presence, /sse and /mcp structure,
    TLS 1.3 / TLS 1.2 probe results, oauth-protected-resource metadata.

NEVER sends credentials of any kind. Read-only network probes + public well-knowns.
NO dependency on any other skill or script.

Usage:
  python3 probe_sweep.py endpoints.csv -o sweep_out.json [--batch-size 50] [--workers 20] [--protocol-version 2026-07-28]

Input CSV: header row with endpoint_url column (id/name optional). Bare .txt: one URL per line.
Output: JSON array, one object per endpoint (fields below), sorted by input order.
"""

import argparse
import concurrent.futures as cf
import csv
import json
import os
import ssl
import socket
import sys
import urllib.error
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
TIMEOUT = 15
BLOCKED_PREFIXES = ("127.", "10.", "172.16.", "192.168.", "169.254.", "::1", "0.0.0.0")


def ssrf_guard(url: str) -> bool:
    """Reject private/loopback/link-local targets before any request."""
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
        if host.startswith(BLOCKED_PREFIXES) or host == "localhost":
            return False
        # resolve and re-check (private hostnames can resolve inside ranges)
        for fam in (socket.AF_INET, socket.AF_INET6):
            try:
                infos = socket.getaddrinfo(host, None, fam)
            except socket.gaierror:
                continue
            for info in infos:
                ip = info[4][0]
                if ip.startswith(BLOCKED_PREFIXES) or ip == "::1":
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


def _do(req) -> dict:
    out = {"status": None, "headers": {}, "www_authenticate": None, "mcp_session_id": None, "body": ""}
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            out["status"] = r.status
            out["headers"] = {k.lower(): v for k, v in r.headers.items()}
            out["www_authenticate"] = r.headers.get("WWW-Authenticate")
            out["mcp_session_id"] = r.headers.get("Mcp-Session-Id") or r.headers.get("mcp-session-id")
            out["body"] = r.read(200_000).decode(errors="replace")
    except urllib.error.HTTPError as e:
        out["status"] = e.code
        out["headers"] = {k.lower(): v for k, v in e.headers.items()} if e.headers else {}
        out["www_authenticate"] = e.headers.get("WWW-Authenticate") if e.headers else None
        out["mcp_session_id"] = e.headers.get("Mcp-Session-Id") if e.headers else None
        try:
            out["body"] = e.read(20_000).decode(errors="replace")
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


def parse_initialize(resp: dict) -> dict:
    out = {"serverInfo_name": None, "serverInfo_title": None,
           "protocolVersion": None, "capabilities": None}
    if resp["status"] != 200:
        return out
    obj = extract_sse_json(resp["body"])
    result = obj.get("result", {})
    si = result.get("serverInfo") or {}
    out["serverInfo_name"] = si.get("name")
    out["serverInfo_title"] = si.get("title")
    out["protocolVersion"] = result.get("protocolVersion")
    if result.get("capabilities") is not None:
        out["capabilities"] = sorted(result["capabilities"].keys())
    return out


def classify(status, www_auth, body) -> str:
    if status == 200:
        return "OPEN"
    if status in (401, 407):
        if www_auth and "resource_metadata" in www_auth:
            return "OAUTH-GATED"
        return "KEY-GATED"
    if status == 403:
        # A 403 whose body names an auth/token error is an auth gate (AWS SigV4-style:
        # MissingAuthenticationTokenException), NOT a WAF/bot block.
        b = (body or "").lower()
        auth_markers = ("missingauthenticationtoken", "missing authentication",
                        "unauthorized", "x-amzn-errortype", "invalidtoken",
                        "token is required", "authentication")
        if www_auth and "resource" in www_auth.lower():
            return "OAUTH-GATED"
        if any(m in b for m in auth_markers):
            return "KEY-GATED"
        return "WAF-BLOCKED"  # credential was never evaluated (Cloudflare etc.)
    if status in (402, 429):
        return "KEY-GATED"
    return "UNREACHABLE"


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


def probe_one(row: dict, proto: str) -> dict:
    url = row["endpoint_url"].strip()
    result = {"id": row.get("id", ""), "name": row.get("name", ""), "endpoint_url": url,
              "class": "SKIPPED", "http_status": None, "error": None,
              "serverInfo_name": None, "serverInfo_title": None,
              "protocolVersion": None, "capabilities": None,
              "www_authenticate": None, "mcp_session_id": None,
              "sse_endpoint": None, "mcp_endpoint": None, "garbage_control": None,
              "tls": None, "protected_resource": None, "as_metadata": None}

    if not ssrf_guard(url):
        result["class"] = "BLOCKED-SSRF"
        result["error"] = "private/loopback target rejected"
        return result

    parsed = urllib.parse.urlsplit(url)
    base = f"{parsed.scheme}://{parsed.netloc}"

    # 1) initialize probe (unauthenticated, offer proto)
    init_body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": proto, "capabilities": {},
                            "clientInfo": {"name": "mcp-basic-info-probe", "version": "1.0.0"}}}
    init = http_post(url, init_body)
    result["http_status"] = init["status"]
    result["www_authenticate"] = init["www_authenticate"]
    result["mcp_session_id"] = init["mcp_session_id"]
    result["error"] = init.get("error")
    parsed_init = parse_initialize(init)
    result.update(parsed_init)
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
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--batch-size", type=int, default=50, help="endpoints per chunk (max 50 per wave)")
    ap.add_argument("--workers", type=int, default=20)
    ap.add_argument("--protocol-version", default="2026-07-28",
                    help="LATEST_SPEC to offer in initialize (fetch live per run)")
    args = ap.parse_args()

    rows = []
    if args.input.endswith(".csv"):
        with open(args.input) as f:
            for r in csv.DictReader(f):
                if r.get("endpoint_url"):
                    rows.append({"id": r.get("id", ""), "name": r.get("name", ""), "endpoint_url": r["endpoint_url"]})
    else:
        with open(args.input) as f:
            for i, line in enumerate(l.strip() for l in f if l.strip()):
                rows.append({"id": str(i + 1), "name": "", "endpoint_url": line})

    if args.batch_size > 50:
        print("ERROR: batch-size capped at 50 per wave (skill wave policy)", file=sys.stderr)
        sys.exit(1)

    outdir = os.environ.get("MCP_SERVERINFO_OUTPUT_DIR") or os.path.dirname(os.path.abspath(args.output))
    os.makedirs(outdir, exist_ok=True)
    outpath = args.output if os.path.isabs(args.output) else os.path.join(outdir, args.output)

    results = []
    for start in range(0, len(rows), args.batch_size):
        chunk = rows[start:start + args.batch_size]
        print(f"wave chunk {start // args.batch_size + 1}: {len(chunk)} endpoints", file=sys.stderr)
        with cf.ThreadPoolExecutor(max_workers=min(args.workers, len(chunk) or 1)) as ex:
            futs = {ex.submit(probe_one, r, args.protocol_version): r for r in chunk}
            for fut in cf.as_completed(futs):
                try:
                    results.append(fut.result())
                except Exception as e:
                    r = futs[fut]
                    results.append({"id": r["id"], "name": r["name"], "endpoint_url": r["endpoint_url"],
                                    "class": "PROBE-ERROR", "error": f"{type(e).__name__}: {e}"})
        # keep input order within chunk
        order = {r["endpoint_url"]: i for i, r in enumerate(rows)}
        results.sort(key=lambda x: order.get(x["endpoint_url"], 0))

    # retry pass for DEAD/UNREACHABLE (single timeout is NOT proof of dead)
    for r in results:
        if r["class"] in ("UNREACHABLE", "PROBE-ERROR"):
            row = {"id": r["id"], "name": r["name"], "endpoint_url": r["endpoint_url"]}
            retry = probe_one(row, args.protocol_version)
            if retry["class"] not in ("UNREACHABLE", "PROBE-ERROR", "BLOCKED-SSRF"):
                r.update(retry)
                r["retried"] = True

    with open(outpath, "w") as f:
        json.dump(results, f, indent=2)

    # summary to stderr (chat stays clean)
    from collections import Counter
    c = Counter(r["class"] for r in results)
    print(f"\nsweep complete: {len(results)} endpoints -> {outpath}", file=sys.stderr)
    for k, v in c.most_common():
        print(f"  {k:15s} {v}", file=sys.stderr)
    print(f"  serverInfo.name captured: {sum(1 for r in results if r.get('serverInfo_name'))}", file=sys.stderr)


if __name__ == "__main__":
    main()
