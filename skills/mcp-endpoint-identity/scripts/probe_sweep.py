#!/usr/bin/env python3
"""
probe_sweep.py — mcp-endpoint-identity Step 1 unauthenticated probe sweep.

Scoped from mcp-basic-info probe_sweep.py to what the identity skill needs: ONE
no-auth probe pass per endpoint to classify endpoint_status and confirm the
endpoint is reachable — the reachability proof behind the endpoint_url column.

  Classes: OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / RATE-LIMITED /
           TRANSIENT-DOWN / DEAD
  Signals: http_status, WWW-Authenticate header, Mcp-Session-Id presence,
           /sse and /mcp structure (reachability only), oauth well-knowns.

Name / distribution / category are NOT probed here — they come from the
source-research step (Step 2). protocolVersion / capabilities / serverInfo
name+title are intentionally NOT captured (out of scope for this skill); only a
BOOLEAN `serverinfo_confirmed` is recorded, as the proof a 200 is really an MCP
answer (2026-12-07).

NEVER sends credentials of any kind. Read-only network probes + public
well-knowns. NO dependency on any other skill or script.

Usage:
  python3 probe_sweep.py endpoints.csv -o sweep_out.json [--batch-size 50] [--workers 20]

Input CSV: header row with endpoint_url column (input_name/name optional).
Bare .txt: one URL per line.
Output: JSON array, one object per endpoint, sorted by input order.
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
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
TIMEOUT = 10        # first pass — healthy servers answer in 1-3s anyway
RETRY_TIMEOUT = 15  # retry pass — covers most cold-starts + proxy latency


def ip_is_blocked(ip_str: str) -> bool:
    """True if the IP (v4 or v6) is private/loopback/link-local/multicast/
    reserved/unspecified — the SSRF blocklist. IPv4-mapped IPv6 is unwrapped."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None) is not None:
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def host_is_blocked(host: str) -> bool:
    if host == "localhost":
        return True
    h = host.strip("[]")
    if ip_is_blocked(h):
        return True
    if re.fullmatch(r"(0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)(\.(0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)){0,3}", h):
        try:
            return ip_is_blocked(socket.inet_ntoa(socket.inet_aton(h)))
        except (OSError, ValueError):
            return False
    return False


def ssrf_guard(url: str) -> bool:
    """Reject private/loopback/link-local targets before any request."""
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


def http_post(url: str, body: dict, timeout: int = TIMEOUT) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                 "User-Agent": UA, "MCP-Protocol-Version": body.get("params", {}).get("protocolVersion", "2025-06-18")},
        method="POST")
    return _do(req, timeout)


def http_get(url: str, timeout: int = TIMEOUT) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json, text/event-stream"})
    return _do(req, timeout)


def www_auth_value(headers) -> str:
    """The auth challenge from WWW-Authenticate or any remapped variant. AWS API
    Gateway forwards it as `x-amzn-remapped-www-authenticate` (2026-12-07), so
    match ANY header whose name ends in 'www-authenticate'."""
    for k, v in (headers or {}).items():
        if k.lower().endswith("www-authenticate") and v:
            return v
    return None


def _do(req, timeout: int = TIMEOUT) -> dict:
    out = {"status": None, "headers": {}, "www_authenticate": None, "mcp_session_id": None, "body": ""}
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out["status"] = r.status
            out["headers"] = {k.lower(): v for k, v in r.headers.items()}
            out["www_authenticate"] = www_auth_value(r.headers)
            out["mcp_session_id"] = r.headers.get("Mcp-Session-Id") or r.headers.get("mcp-session-id")
            out["body"] = r.read(200_000).decode(errors="replace")
    except urllib.error.HTTPError as e:
        out["status"] = e.code
        out["headers"] = {k.lower(): v for k, v in e.headers.items()} if e.headers else {}
        out["www_authenticate"] = www_auth_value(e.headers) if e.headers else None
        out["mcp_session_id"] = e.headers.get("Mcp-Session-Id") if e.headers else None
        try:
            out["body"] = e.read(20_000).decode(errors="replace")
        except Exception:
            out["body"] = ""
    except Exception as e:
        out["status"] = None
        out["error"] = f"{type(e).__name__}: {e}"
    return out


_AUTH_ERROR_MARKERS = ("authentication required", "missing authorization",
                       "invalid api key", "api key required", "unauthorized",
                       "invalid token", "invalid_token", "missing api key",
                       "no valid session", "api key")
_VERSION_ERROR_MARKERS = ("unsupported protocol version", "unsupported_protocol_version",
                          "unsupported mcp protocol", "protocol version", "server speaks")
_SUPPORTED_VERSION_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def jsonrpc_payload(body: str):
    """Parse a JSON-RPC payload from a plain-JSON or SSE (`data: {...}`) body.
    Returns the dict, or None when the body is not JSON-RPC."""
    if not body:
        return None
    candidates = re.findall(r"data:\s*(\{.*\})", body)
    candidates.append(body.strip())
    for c in reversed(candidates):
        try:
            obj = json.loads(c)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(obj, dict) and ("jsonrpc" in obj or "result" in obj or "error" in obj):
            return obj
    return None


def supported_version(body: str):
    """The protocol version a server asks us to use, from `data.supportedVersions`
    or the message text ("This server speaks 2025-11-25"). Prefers 2025-11-25."""
    obj = jsonrpc_payload(body) or {}
    err = obj.get("error")
    err = err if isinstance(err, dict) else {}
    data = err.get("data") if isinstance(err.get("data"), dict) else {}
    vers = list(data.get("supportedVersions") or data.get("supported") or [])
    msg = " ".join(str(x) for x in (err.get("message"), data.get("message")) if x)
    vers += _SUPPORTED_VERSION_RE.findall(msg)
    if not vers:
        return None
    return "2025-11-25" if "2025-11-25" in vers else vers[0]


def serverinfo_confirmed(body: str) -> bool:
    """True when the body is a JSON-RPC initialize RESULT carrying serverInfo or a
    protocolVersion — the proof that this really is a live MCP endpoint."""
    obj = jsonrpc_payload(body) or {}
    res = obj.get("result")
    return isinstance(res, dict) and bool(res.get("serverInfo") or res.get("protocolVersion"))


def classify(status, www_auth, body, error: str = None) -> str:
    """endpoint_status classification (R4). The OAuth signal is ANY of bearer /
    resource_metadata / oauth in WWW-Authenticate (case-insensitive).

    2026-12-05 fix: a missing status is NOT automatically DEAD. A DNS NXDOMAIN
    is DEAD evidence; a timeout / connection failure on a resolvable host is
    UNREACHABLE (retried once at a longer timeout before this verdict stands).
    Any 5xx (not only the gateway list) is gateway-alive -> TRANSIENT-DOWN.

    2026-12-07 fix: a bare HTTP 200 is NOT proof of OPEN. A JSON-RPC auth error
    (200 + "Authentication required" / "invalid api key") is KEY-GATED; a 401
    whose body still carries a JSON-RPC result with a Bearer challenge stays
    OAUTH-GATED (header wins over body shape)."""
    wa = (www_auth or "").lower()
    oauth_hint = wa and ("bearer" in wa or "resource_metadata" in wa or "oauth" in wa)
    if status is None:
        e = (error or "").lower()
        dns_markers = ("name or service not known", "nodename nor servname",
                       "nxdomain", "no address associated", "getaddrinfo failed")
        if any(m in e for m in dns_markers):
            return "DEAD (DNS NXDOMAIN)"
        return "UNREACHABLE"  # timeout / refused / TLS failure on a live host
    if status == 200:
        obj = jsonrpc_payload(body)
        if obj and isinstance(obj.get("error"), dict):
            emsg = str(obj["error"].get("message") or "").lower()
            if any(m in emsg for m in _AUTH_ERROR_MARKERS):
                return "KEY-GATED"  # 200 + JSON-RPC auth error — alive but needs a key
        return "OPEN"
    if status in (401, 407):
        return "OAUTH-GATED" if oauth_hint else "KEY-GATED"
    if status == 403:
        b = (body or "").lower()
        auth_markers = ("missingauthenticationtoken", "missing authentication token",
                        "x-amzn-errortype", "invalidtoken", "invalid_token",
                        "token is required", "api key required", "api key",
                        "invalid api key", "apikey")
        if oauth_hint:
            return "OAUTH-GATED"
        if any(m in b for m in auth_markers):
            return "KEY-GATED"
        return "WAF-BLOCKED"
    if status == 402:
        return "KEY-GATED"  # payment-gated — never DEAD
    if status == 405:
        return "OPEN"  # route exists (GET-only SSE) — never UNREACHABLE
    if status == 429:
        return "RATE-LIMITED"
    if status == 400:
        # A 400 carrying a JSON-RPC body is a live MCP server rejecting OUR
        # request (protocol version / params), not a dead endpoint (2026-12-07).
        obj = jsonrpc_payload(body)
        if isinstance(obj, dict) and isinstance(obj.get("error"), dict):
            emsg = str(obj["error"].get("message") or "").lower()
            if any(m in emsg for m in _AUTH_ERROR_MARKERS):
                return "KEY-GATED"
        return "OPEN" if isinstance(obj, dict) else "DEAD"
    if 500 <= status < 600:
        return "TRANSIENT-DOWN"  # gateway-alive 5xx ≠ DEAD (500/501 included)
    return "DEAD"  # any non-auth, non-OK, non-5xx code


def probe_one(row: dict, timeout: int = TIMEOUT) -> dict:
    url = row["endpoint_url"].strip()
    result = {"input_name": row.get("input_name", ""), "name": row.get("name", ""), "endpoint_url": url,
              "class": "SKIPPED", "http_status": None, "error": None,
              "www_authenticate": None, "mcp_session_id": None,
              "sse_endpoint": None, "mcp_endpoint": None, "garbage_control": None,
              "protected_resource": None, "as_metadata": None}

    if not ssrf_guard(url):
        result["class"] = "BLOCKED-SSRF"
        result["error"] = "private/loopback target rejected"
        return result

    parsed = urllib.parse.urlsplit(url)
    base = f"{parsed.scheme}://{parsed.netloc}"

    # 1) initialize probe (unauthenticated) — endpoint classification only.
    init_body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                            "clientInfo": {"name": "mcp-endpoint-identity-probe", "version": "1.0.0"}}}
    init = http_post(url, init_body, timeout)
    # Follow an explicit 3xx redirect (308 is not always followed by urllib).
    for _ in range(2):
        if init["status"] in (301, 302, 303, 307, 308) and init["headers"].get("location"):
            url = urllib.parse.urljoin(url, init["headers"]["location"])
            result["resolved_url"] = url
            init = http_post(url, init_body, timeout)
        else:
            break
    # Protocol-version retry (2026-12-07): some servers reject our offered version
    # and name the one they speak. Re-post once with that version before classifying.
    if init["status"] == 200 or (init["status"] or 0) >= 400:
        _b = (init.get("body") or "").lower()
        if any(m in _b for m in _VERSION_ERROR_MARKERS):
            ver = supported_version(init.get("body") or "")
            # Version rejected but none named: try the other known versions.
            for cand in ([ver] if ver else ["2025-11-25", "2024-11-05"]):
                init_body["params"]["protocolVersion"] = cand
                init = http_post(url, init_body, timeout)
                result["protocol_retry"] = cand
                if init["status"] == 200:
                    break
    result["http_status"] = init["status"]
    result["www_authenticate"] = init["www_authenticate"]
    result["mcp_session_id"] = init["mcp_session_id"]
    result["error"] = init.get("error")
    result["serverinfo_confirmed"] = serverinfo_confirmed(init.get("body") or "")
    result["class"] = classify(init["status"], init["www_authenticate"], init["body"],
                               init.get("error"))

    # A POST 405 only proves a live MCP route when the advertised GET transport
    # also answers. Some web frameworks return 405 for a non-existent API route;
    # confirm with GET before accepting the 405 as OPEN.
    if init["status"] == 405:
        get_route = http_get(url, timeout)
        if get_route["status"] != 200:
            result["http_status"] = get_route["status"]
            result["www_authenticate"] = get_route["www_authenticate"]
            result["error"] = get_route.get("error")
            result["class"] = classify(get_route["status"], get_route["www_authenticate"],
                                       get_route.get("body") or "", get_route.get("error"))

    # 2) transport endpoint-structure probes (reachability only, both always)
    sse = http_get(f"{base}/sse", timeout)
    result["sse_endpoint"] = {"status": sse["status"]}
    mcp_probe = http_post(f"{base}/mcp", init_body, timeout) if not url.rstrip("/").endswith("/mcp") else init
    result["mcp_endpoint"] = {"status": mcp_probe["status"],
                              "mcp_session_id": mcp_probe["mcp_session_id"]}

    # GET-vs-POST fallback (R4): when the initialize POST got no response but a
    # transport probe DID answer, the host is alive — classify from that answer
    # rather than declaring the endpoint dead.
    if init["status"] is None:
        for probe in (sse, mcp_probe):
            st = probe["status"]
            if st is None:
                continue
            if st == 200 or st in (401, 402, 403, 405, 407, 429):
                result["class"] = classify(st, probe["www_authenticate"], probe["body"])
            elif 500 <= st < 600:
                result["class"] = "TRANSIENT-DOWN"
            else:
                result["class"] = "UNREACHABLE"  # host alive, no MCP route answer
            break
    # garbage-path control (uniform-gateway trap): only when gateway 403s everything
    if init["status"] == 403 or sse["status"] == 403:
        garbage = http_get(f"{base}/nonexistent-garbage-zzz")
        result["garbage_control"] = {"status": garbage["status"]}

    # 3) well-knowns (host root) — auth classification signal
    for wk, key in (("/.well-known/oauth-protected-resource", "protected_resource"),
                    ("/.well-known/oauth-authorization-server", "as_metadata")):
        resp = http_get(f"{base}{wk}")
        if resp["status"] == 200:
            try:
                result[key] = json.loads(resp["body"])
            except json.JSONDecodeError:
                result[key] = {"raw": resp["body"][:500]}

    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("-o", "--output", default=None,
                    help="output file (explicit path always wins, resolved against the "
                         "CWD; default: $MCP_ENDPOINT_IDENTITY_REPORT_DIR/sweep_out.json)")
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

    if args.batch_size > 70:
        print("ERROR: batch-size capped at 70 per batch (skill batch policy)", file=sys.stderr)
        sys.exit(1)

    # Output-path precedence: explicit -o wins and resolves against CWD; the env
    # var only supplies the default when -o is omitted. '~' does NOT expand in
    # os.environ reads — expanduser explicitly.
    if args.output:
        outpath = os.path.abspath(args.output)
    else:
        env_dir = os.environ.get("MCP_ENDPOINT_IDENTITY_REPORT_DIR")
        env_dir = os.path.expanduser(env_dir) if env_dir else os.getcwd()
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
        order = {r["endpoint_url"]: i for i, r in enumerate(rows)}
        results.sort(key=lambda x: order.get(x["endpoint_url"], 0))

    # Retry pass for DEAD/UNREACHABLE/TRANSIENT-DOWN/PROBE-ERROR/RATE-LIMITED
    # (a single timeout is NOT proof of dead; a single 429 is NOT proof of
    # gating). The retry runs at the LONGER RETRY_TIMEOUT and re-does both the
    # POST initialize and the GET transport probe (R4 retry-once).
    import time
    rl = [r for r in results if r["class"] == "RATE-LIMITED"]
    for r in [x for x in results if x["class"].split(" (")[0] in
              ("DEAD", "UNREACHABLE", "TRANSIENT-DOWN", "PROBE-ERROR")]:
        row = {"input_name": r["input_name"], "name": r["name"], "endpoint_url": r["endpoint_url"]}
        retry = probe_one(row, timeout=RETRY_TIMEOUT)
        if retry["class"].split(" (")[0] not in ("DEAD", "UNREACHABLE", "TRANSIENT-DOWN",
                                                 "PROBE-ERROR", "BLOCKED-SSRF"):
            r.update(retry)
            r["retried"] = True
        elif retry["class"] == "TRANSIENT-DOWN" and r["class"].split(" (")[0] == "DEAD":
            r["class"] = "TRANSIENT-DOWN"
            r["retried"] = True
    if rl:
        time.sleep(5)
        for r in rl:
            row = {"input_name": r["input_name"], "name": r["name"], "endpoint_url": r["endpoint_url"]}
            retry = probe_one(row)
            if retry["class"] not in ("DEAD", "PROBE-ERROR", "BLOCKED-SSRF", "RATE-LIMITED"):
                r.update(retry)
                r["retried"] = True

    with open(outpath, "w") as f:
        json.dump(results, f, indent=2)

    from collections import Counter
    c = Counter(r["class"] for r in results)
    print(f"\nsweep complete: {len(results)} endpoints -> {outpath}", file=sys.stderr)
    for k, v in c.most_common():
        print(f"  {k:15s} {v}", file=sys.stderr)


if __name__ == "__main__":
    main()
