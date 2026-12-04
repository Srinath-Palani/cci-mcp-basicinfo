#!/usr/bin/env python3
"""tools_sweep.py — best-effort unauthenticated tools/list for OPEN endpoints.

initialize (offer protocol versions newest-first until accepted) → capture
Mcp-Session-Id → tools/list. Stateless servers answer without a session.
Output: JSON array [{input_name, endpoint_url, status, session, tools:[names],
error}] in input order. NO credentials ever. Read-only probes.
"""
import argparse, concurrent.futures as cf, csv, json, sys, urllib.request, urllib.error

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05", "2026-07-28"]


def post(url, body, session=None):
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
         "User-Agent": UA}
    if session:
        h["Mcp-Session-Id"] = session
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            return r.status, r.headers.get("Mcp-Session-Id"), r.read(400_000).decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Mcp-Session-Id"), (e.read(20_000).decode(errors="replace") if e.fp else "")
    except Exception as e:
        return None, None, f"{type(e).__name__}: {e}"


def parse_tools(body):
    if not body:
        return []
    for line in body.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            try:
                obj = json.loads(line[5:].strip())
                if isinstance(obj, dict) and "result" in obj:
                    body = json.dumps(obj); break
            except json.JSONDecodeError:
                pass
    try:
        obj = json.loads(body)
        if isinstance(obj, dict):
            res = obj.get("result") or {}
            tools = res.get("tools") or []
            return [t.get("name", "") for t in tools if isinstance(t, dict) and t.get("name")]
    except (json.JSONDecodeError, AttributeError):
        pass
    return []


def probe(row):
    url = row["endpoint_url"].rstrip("/")
    out = {"input_name": row["input_name"], "endpoint_url": row["endpoint_url"],
           "status": None, "session": None, "tools": [], "error": None}
    session, negotiated = None, None
    for pv in VERSIONS:
        body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": pv, "capabilities": {},
                           "clientInfo": {"name": "mcp-basic-info-probe", "version": "1.0.0"}}}
        st, sid, resp = post(url, body)
        if st == 200 and "result" in (resp or ""):
            session, negotiated = sid, pv
            try:
                out["server_name"] = json.loads(resp).get("result", {}).get("serverInfo", {}).get("name", "")
            except Exception:
                pass
            break
        if st in (400,):
            continue  # unsupported version, try next
        if st in (401, 402, 403, 404, 410):
            out["status"] = st
            out["error"] = "gated/blocked at initialize"
            return out
    if negotiated is None:
        out["error"] = "no initialize accepted"
        return out
    if session:  # notify (some servers require it before tools/list)
        post(url, {"jsonrpc": "2.0", "method": "notifications/initialized"})
    st, sid2, resp = post(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}, session)
    out["status"] = st
    out["session"] = bool(session)
    out["tools"] = parse_tools(resp)
    if st != 200:
        out["error"] = (resp or "")[:150]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input"); ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--workers", type=int, default=15)
    a = ap.parse_args()
    rows = []
    with open(a.input, newline="") as f:
        for r in csv.DictReader(f):
            if r.get("endpoint_url"):
                rows.append({"input_name": r.get("input_name", ""), "endpoint_url": r["endpoint_url"]})
    results = []
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        results = list(ex.map(probe, rows))
    with open(a.output, "w") as f:
        json.dump(results, f, indent=1)
    ok = sum(1 for r in results if r["tools"])
    print(f"tools sweep: {len(results)} probed, {ok} with tool lists -> {a.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
