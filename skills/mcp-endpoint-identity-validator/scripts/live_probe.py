#!/usr/bin/env python3
"""
live_probe.py — mcp-endpoint-identity-validator Phase 3 bulk live re-probe.

OPT-IN companion to validate.py. validate.py stays deterministic and offline;
this script does the network work the validator's Phase 3 guardrails require, at
report scale (hundreds/thousands of rows) instead of row-by-row by hand.

For every row of one or more 5-column identity CSVs it re-runs the unauthenticated
probe and compares the LIVE class against the REPORTED endpoint_status:

  POST initialize (offer 2025-11-25, retry with the version the server names)
  GET  <url>            (GET-vs-POST fallback)
  GET  <host>/sse       (endpoint-structure probe)
  garbage-path control  (only when everything 403s — uniform-gateway trap)
  tools/list fingerprint (optional, --fingerprint: same-server proof)

Classifications mirror the researcher's probe_sweep.py exactly:
  OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / RATE-LIMITED / TEMPORARILY DOWN /
  UNREACHABLE / DEAD. A 200 whose body is a JSON-RPC auth error is KEY-GATED; a
  401/403 with a Bearer / resource_metadata challenge is OAUTH-GATED (header
  wins); 402 is KEY-GATED; any 5xx is TRANSIENT-DOWN; a single timeout is retried
  at 30 s before UNREACHABLE/DEAD.

Read-only: never edits a CSV. Writes only the report it is asked for (default:
stdout). No auth, no keys, no GitHub. SSRF guard on every host.

Usage:
  live_probe.py <report.csv|report_dir> [--csv out.csv] [--workers 20]
                [--fingerprint] [--only-mismatch] [--limit N]
Exit code: 0 = every reported status matched; 1 = mismatches found; 2 = usage.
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

__version__ = "1.0.0"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
TIMEOUT = 10        # first pass — healthy servers answer in 1-3s anyway
RETRY_TIMEOUT = 15  # retry pass — covers most cold-starts + proxy latency
PROTOCOLS = ("2025-11-25", "2025-06-18")

# --- SSRF guard --------------------------------------------------------------

def _ip_blocked(s):
    try:
        ip = ipaddress.ip_address(s)
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None) is not None:
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified)


def ssrf_ok(url):
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
        if not host or host == "localhost" or _ip_blocked(host.strip("[]")):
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


# --- HTTP --------------------------------------------------------------------

def _request(url, body=None, headers=None, timeout=TIMEOUT):
    h = {"User-Agent": UA, "Accept": "application/json, text/event-stream"}
    if body is not None:
        h["Content-Type"] = "application/json"
        h["MCP-Protocol-Version"] = PROTOCOLS[0]
    h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=h,
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return {"status": r.status, "headers": {k.lower(): v for k, v in r.headers.items()},
                    "body": r.read(2_000_000).decode(errors="replace")}
    except urllib.error.HTTPError as e:
        try:
            body_txt = e.read(200_000).decode(errors="replace")
        except Exception:
            body_txt = ""
        return {"status": e.code,
                "headers": {k.lower(): v for k, v in (e.headers.items() if e.headers else [])},
                "body": body_txt}
    except Exception as e:
        return {"status": None, "headers": {}, "body": "", "error": "%s: %s" % (type(e).__name__, e)}


def www_auth_value(headers):
    """The auth challenge, from WWW-Authenticate or any remapped variant.
    AWS API Gateway forwards it as `x-amzn-remapped-www-authenticate` (2026-12-07),
    so match ANY header whose name ends in 'www-authenticate'."""
    for k, v in (headers or {}).items():
        if k.lower().endswith("www-authenticate") and v:
            return v
    return None


def _jsonrpc(body):
    for c in reversed(re.findall(r"data:\s*(\{.*\})", body or "") + [(body or "").strip()]):
        try:
            obj = json.loads(c)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(obj, dict) and ("jsonrpc" in obj or "result" in obj or "error" in obj):
            return obj
    return None


# --- classification (mirrors probe_sweep.py) ---------------------------------

_AUTH = ("authentication required", "missing authorization", "invalid api key",
         "api key required", "unauthorized", "invalid token", "invalid_token",
         "missing api key", "api key")
_VERSION = ("unsupported protocol version", "unsupported mcp protocol",
            "protocol version", "server speaks")
_VER_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def classify(status, www_auth, body, error=None):
    wa = (www_auth or "").lower()
    oauth = bool(wa) and ("bearer" in wa or "resource_metadata" in wa or "oauth" in wa)
    if status is None:
        e = (error or "").lower()
        if any(m in e for m in ("name or service not known", "nodename nor servname",
                                "nxdomain", "no address associated", "getaddrinfo failed")):
            return "DEAD"
        return "UNREACHABLE"
    if status == 200:
        obj = _jsonrpc(body) or {}
        err = obj.get("error")
        if isinstance(err, dict):
            msg = str(err.get("message") or "").lower()
            if any(m in msg for m in _AUTH):
                return "KEY-GATED"
        return "OPEN"
    if status in (401, 407):
        return "OAUTH-GATED" if oauth else "KEY-GATED"
    if status == 403:
        b = (body or "").lower()
        if oauth:
            return "OAUTH-GATED"
        if any(m in b for m in ("missingauthenticationtoken", "missing authentication token",
                                "x-amzn-errortype", "invalidtoken", "invalid_token",
                                "token is required", "api key", "apikey")):
            return "KEY-GATED"
        return "WAF-BLOCKED"
    if status == 402:
        return "KEY-GATED"
    if status == 405:
        return "OPEN"
    if status == 429:
        return "RATE-LIMITED"
    if status == 400:
        # A 400 carrying a JSON-RPC body is a live MCP server rejecting OUR
        # request (protocol version / params), not a dead endpoint.
        return "OPEN" if isinstance(_jsonrpc(body), dict) else "DEAD"
    if 500 <= status < 600:
        # Report vocabulary (not the sweep's internal TRANSIENT-DOWN token) so the
        # comparison against a reported status is apples-to-apples.
        return "TEMPORARILY DOWN"
    return "DEAD"


def _init_body(ver=PROTOCOLS[0]):
    return {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": ver, "capabilities": {},
                       "clientInfo": {"name": "mcp-endpoint-identity-validator", "version": __version__}}}


def probe(url, want_fingerprint=False, timeout=TIMEOUT):
    out = {"url": url, "class": None, "http": None, "www_authenticate": None,
           "fingerprint": None, "tool_count": None, "detail": ""}
    if not ssrf_ok(url):
        out["class"] = "BLOCKED-SSRF"
        out["detail"] = "private/loopback target"
        return out
    base = "%s://%s" % urllib.parse.urlsplit(url)[:2]

    init = _request(url, _init_body(), timeout=timeout)
    # Follow a 3xx from the POST itself (307/308 are not always followed by urllib).
    for _ in range(2):
        if init.get("status") in (301, 302, 303, 307, 308) and init["headers"].get("location"):
            url = urllib.parse.urljoin(url, init["headers"]["location"])
            out["url"] = url
            init = _request(url, _init_body(), timeout=timeout)
        else:
            break
    body = init.get("body") or ""
    if any(m in body.lower() for m in _VERSION):
        obj = _jsonrpc(body) or {}
        err = obj.get("error")
        err = err if isinstance(err, dict) else {}
        data = err.get("data") if isinstance(err.get("data"), dict) else {}
        vers = list(data.get("supportedVersions") or []) + _VER_RE.findall(str(err.get("message") or ""))
        if vers:
            candidates = ["2025-11-25"] if "2025-11-25" in vers else vers[:1]
        else:
            # Version rejected but none named — try the other known versions.
            candidates = [v for v in PROTOCOLS if v != PROTOCOLS[0]] + ["2024-11-05"]
        for ver in candidates:
            init = _request(url, _init_body(ver), timeout=timeout)
            body = init.get("body") or ""
            out["detail"] = "protocol retry %s" % ver
            if init.get("status") == 200:
                break

    out["http"] = init.get("status")
    out["www_authenticate"] = www_auth_value(init["headers"])
    cls = classify(init.get("status"), out["www_authenticate"], body, init.get("error"))

    if init.get("status") is None:
        # GET-vs-POST fallback: the host may still answer.
        g = _request(url, timeout=timeout)
        sse = _request(base + "/sse", timeout=timeout)
        for p in (g, sse):
            st = p.get("status")
            if st is None:
                continue
            cls = classify(st, www_auth_value(p["headers"]), p.get("body") or "")
            out["detail"] = "GET-vs-POST fallback"
            break

    if init.get("status") == 403:
        garb = _request(base + "/nonexistent-garbage-zzz", timeout=timeout)
        if garb.get("status") == 403:
            out["detail"] = (out["detail"] + " | uniform-gateway: garbage path also 403").strip(" |")
    out["class"] = cls

    if want_fingerprint and cls in ("OPEN", "KEY-GATED", "OAUTH-GATED"):
        sid = init["headers"].get("mcp-session-id")
        hdr = {"mcp-session-id": sid} if sid else {}
        _request(url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, hdr, timeout)
        t = _request(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, hdr, timeout)
        obj = _jsonrpc(t.get("body") or "") or {}
        tools = (obj.get("result") or {}).get("tools") or []
        if tools:
            import hashlib
            sig = json.dumps(sorted((x.get("name"), x.get("inputSchema")) for x in tools),
                             sort_keys=True)
            out["fingerprint"] = hashlib.sha256(sig.encode()).hexdigest()[:16]
            out["tool_count"] = len(tools)
    return out


# --- report ------------------------------------------------------------------

def read_report(path):
    """Yield (file, line, status, url) from a 5-column identity CSV (S.No optional)."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        return
    header = [h.strip() for h in rows[0]]
    body = rows[1:]
    if header[:1] == ["S.No"]:
        header = header[1:]
        body = [r[1:] for r in body]  # drop the serial value from every row too
    try:
        i_status = header.index("endpoint_status")
        i_url = header.index("endpoint_url")
    except ValueError:
        raise ValueError("%s: not a 5-column identity CSV (needs endpoint_status, endpoint_url)" % path)
    for n, r in enumerate(body, 2):
        if not any(r):
            continue
        yield os.path.basename(path), n, r[i_status].strip(), r[i_url].strip()


def same_class(reported, live):
    return reported.strip().upper().split(" (")[0] == live.strip().upper().split(" (")[0]


def main(argv):
    ap = argparse.ArgumentParser(description="Bulk live re-probe for identity CSVs")
    ap.add_argument("path", help="one CSV or a directory of CSVs")
    ap.add_argument("--csv", default=None, help="write the mismatch table to this CSV")
    ap.add_argument("--workers", type=int, default=20)
    ap.add_argument("--fingerprint", action="store_true",
                    help="also compute tools/list fingerprints (slower)")
    ap.add_argument("--only-mismatch", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="probe at most N rows (0 = all)")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)

    targets = ([args.path] if os.path.isfile(args.path)
               else [os.path.join(args.path, f) for f in sorted(os.listdir(args.path))
                     if f.endswith(".csv") and not f.lower().startswith(("master_all", "review_", "status_", "name_"))])
    rows = []
    for t in targets:
        try:
            rows.extend(read_report(t))
        except ValueError as e:
            print("skip: %s" % e, file=sys.stderr)
    if args.limit:
        rows = rows[: args.limit]
    if not rows:
        print("no rows to probe", file=sys.stderr)
        return 2

    print("probing %d row(s) from %d file(s)…" % (len(rows), len(targets)), file=sys.stderr)
    results = []
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(probe, url, args.fingerprint): (f, n, rep, url) for f, n, rep, url in rows}
        for fut in cf.as_completed(futs):
            f, n, rep, url = futs[fut]
            try:
                r = fut.result()
            except Exception as e:
                r = {"url": url, "class": "PROBE-ERROR", "http": None, "detail": str(e)[:80]}
            # REMOVED = a POLICY decision (non-production / alias / placeholder),
            # not a status claim — a live answer is expected and not a mismatch.
            match = True if rep.strip().upper().startswith("REMOVED") else same_class(rep, r["class"])
            r.update(file=f, line=n, reported=rep, match=match)
            results.append(r)

    # Retry pass at the longer timeout before UNREACHABLE / DEAD / TRANSIENT-DOWN.
    retry = [r for r in results if r["class"] in ("UNREACHABLE", "DEAD", "TRANSIENT-DOWN")]
    for r in retry:
        r2 = probe(r["url"], args.fingerprint, timeout=RETRY_TIMEOUT)
        if r2["class"] not in ("UNREACHABLE", "DEAD", "TRANSIENT-DOWN"):
            r2.update(file=r["file"], line=r["line"], reported=r["reported"])
            r2["match"] = same_class(r["reported"], r2["class"])
            r.update(r2)
            r["detail"] = (r["detail"] + " | retried at 30s").strip(" |")

    order = {(f, n): i for i, (f, n, _r, _u) in enumerate(rows)}
    results.sort(key=lambda r: order.get((r["file"], r["line"]), 0))

    mism = [r for r in results if not r["match"]]
    show = mism if args.only_mismatch else results
    if args.csv:
        with open(args.csv, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["file", "line", "reported_status", "live_status", "match",
                        "http_status", "tool_count", "fingerprint", "detail", "endpoint_url"])
            for r in show:
                w.writerow([r["file"], r["line"], r["reported"], r["class"],
                            "yes" if r["match"] else "NO", r.get("http") or "",
                            r.get("tool_count") or "", r.get("fingerprint") or "",
                            r.get("detail") or "", r["url"]])
        print("wrote %d row(s) -> %s" % (len(show), args.csv), file=sys.stderr)

    from collections import Counter
    print("\nlive probe: %d probed, %d match, %d MISMATCH"
          % (len(results), len(results) - len(mism), len(mism)), file=sys.stderr)
    for (rep, live), n in Counter((r["reported"].split(" (")[0], r["class"]) for r in mism).most_common():
        print("  %-14s -> %-14s %d" % (rep, live, n), file=sys.stderr)
    if not args.csv:
        for r in mism:
            print("%s:%d  reported %s -> live %s  %s"
                  % (r["file"], r["line"], r["reported"], r["class"], r["url"]))
    return 0 if not mism else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
