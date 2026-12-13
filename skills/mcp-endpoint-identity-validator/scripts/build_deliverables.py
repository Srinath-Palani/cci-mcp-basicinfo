#!/usr/bin/env python3
"""
build_deliverables.py — mcp-endpoint-identity-validator OUTPUT STEP (v1.9.0).

Turns ONE validated run master into EXACTLY TWO new files:

  <stem>_final_validated.csv   the clean list: same 5 contract columns, S.No
                               renumbered 1..N, no duplicates, validate.py-clean
  <stem>_review_needed.csv     everything a human still has to see, in one file:
                               open decisions + every row removed + status fixes

For runN/runN_master.csv the default destination is runN/validation/. A runN
directory may be passed directly; its master is selected and derived batches are
never handed off separately. Other standalone CSVs retain beside-input output.
No other file is ever written (no *_corrected / *_removed / *_human_review).
The input CSV is never modified. No network, no subprocess, no eval.

Usage:
  build_deliverables.py <report.csv|runN/>
        [--probe live_probe_all.csv]     # live_probe.py --csv out (WITHOUT --only-mismatch)
        [--status-fixes fixes.csv]       # endpoint_url,new_status  (human-confirmed only;
                                         #  an INACTIVE class moves the row out of the active list)
        [--name-fixes names.csv]         # endpoint_url,new_name    (vendor-page evidence only)
        [--collapse-by-name]             # operator override, see below
        [--out-dir DIR] [--overwrite]

DUPLICATE POLICY (the point of this script)
  A row is auto-removed as a duplicate ONLY with evidence it is the same product:
    1. ROLE-PATH ALIAS   same host/name and shared alias base are only candidates;
                         removal additionally requires an identical COMPLETE
                         tools/list fingerprint. Otherwise both stay OPEN-REVIEW.
    2. SAME FINGERPRINT  same normalized name AND an identical non-empty complete
                         tools/list fingerprint on one host — one server, two
                         spellings. Cross-host canonical choice needs vendor docs.
    3. DEAD PRODUCT      every endpoint of the name is DEAD in the probe.
  Same name WITHOUT such evidence is NOT deleted, but it does NOT ship in the
  final file (user rule 2026-12-08): the extra rows are moved to the review
  sheet as REMOVED-DUPLICATE / DUPLICATE-NAME-UNVERIFIED until a human confirms
  a distinct product (user decision) or keeps only the updated,
  vendor-documented endpoint. Same name does
  not mean same product (two "Agora MCP" servers, two "Agent Data API MCP" servers
  were distinct on the wire). `--collapse-by-name` is an explicit operator
  override that removes unverified same-name rows too; each is logged
  DUPLICATE-NAME (operator override) so it stays reversible.
  Different names are never merged: a sibling that differs only by a role path
  but carries a different name ("X MCP" vs "X Free MCP") is OPEN-REVIEW.
  Exact duplicate endpoint_url (query kept) is always collapsed.
  The review sheet shows BOTH endpoints of every duplicate pair: the removed /
  alias row plus a KEPT-CANONICAL row for the endpoint that stayed, so no
  duplicate can be re-added later as a "new" MCP without review.
  A transient probe class (UNREACHABLE / TEMPORARILY DOWN / WAF-BLOCKED /
  RATE-LIMITED) NEVER removes a row — only a probe DEAD does.
  A bulk-probe mismatch NEVER rewrites a status by itself: statuses change only
  through --status-fixes, which a human/validator confirms after a retry.
"""

import argparse
import collections
import csv
import io
import os
import re
import sys
import urllib.parse

import validate as identity_validate

__version__ = "1.9.0"

MAX_BYTES = 10 * 1024 * 1024
HEADER = ["endpoint_status", "endpoint_url", "name", "distribution", "category"]
ACTIVE_STATUS = {"OPEN", "OAUTH-GATED", "KEY-GATED"}
LIVE_OK = {"OPEN", "OAUTH-GATED", "KEY-GATED", "RATE-LIMITED", "WAF-BLOCKED"}
ROLE_SEGMENTS = {"connect", "account", "public", "free", "lite", "app"}
NONPROD = {"sandbox", "preprod", "staging", "stage", "uat", "demo", "qa"}
PLATFORMS = ("workers.dev", "fly.dev", "vercel.app", "onrender.com",
             "railway.app", "ts.net", "pages.dev", "run.app")
GATEWAY_MIN_ROWS = 5
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
HASH_RE = re.compile(r"[0-9a-f]{24,}", re.I)
REVIEW_COLS = ["status", "priority", "issue", "orig_S.No", "name", "endpoint_url",
               "distribution", "live_status", "active", "endpoint_role",
               "official_vendor_endpoint", "creator_attribution", "detail",
               "kept_endpoint_url"]


def _fail(msg, code=2):
    print("ERROR: %s" % msg, file=sys.stderr)
    sys.exit(code)


def host_of(u):
    return (urllib.parse.urlsplit((u or "").strip()).hostname or "").lower()


def path_of(u):
    return urllib.parse.urlsplit((u or "").strip()).path


def norm_url(u):
    return identity_validate._norm_url(u)


def norm_name(n):
    return re.sub(r"\s+", " ", (n or "").strip().lower())


def role_base(path):
    segs = [s for s in path.split("/") if s]
    kept = [s for s in segs if s not in ROLE_SEGMENTS]
    if len(kept) == len(segs):
        return None
    return "/" + "/".join(kept) if kept else ""


def alias_base(path):
    """Sibling key for review/evidence: remove role and transport scaffolding."""
    noise = ROLE_SEGMENTS | {"mcp", "sse", "api", "v1", "v2", "v3", "mcp-server", "server"}
    kept = [s for s in path.split("/") if s and s not in noise]
    return "/" + "/".join(kept) if kept else ""


def role_of(u):
    p = path_of(u)
    if role_base(p) is not None or "mcp-auth" in p:
        segs = set(s for s in p.split("/") if s)
        return "CONNECT" if segs & {"connect", "account"} or "mcp-auth" in p else "VARIANT"
    if UUID_RE.search(p):
        return "INSTANCE"
    return "DIRECT"


ROLE_RANK = {"DIRECT": 3, "VARIANT": 2, "INSTANCE": 1, "CONNECT": 0}


def read_report(path):
    if os.path.islink(path):
        _fail("refusing symlink: %s" % path)
    if not os.path.isfile(path):
        _fail("not a file: %s" % path)
    if os.path.getsize(path) > MAX_BYTES:
        _fail("file larger than 10 MiB: %s" % path)
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        _fail("empty CSV")
    hdr = [h.strip() for h in rows[0]]
    has_sno = hdr[:1] == ["S.No"]
    if not has_sno:
        _fail("legacy five-column input is audit-only; canonical deliverables require leading S.No")
    cols = hdr[1:] if has_sno else hdr
    if cols != HEADER:
        _fail("not the 5-column identity contract: %s" % ",".join(hdr))
    out = []
    for i, r in enumerate(rows[1:], 1):
        if not any(c.strip() for c in r):
            continue
        body = r[1:] if has_sno else r
        if len(body) != 5:
            _fail("row %d has %d identity fields; expected 5" % (i + 1, len(body)))
        rec = {"S.No": (r[0].strip() if has_sno else str(i)),
               **dict(zip(HEADER, [c.strip() for c in body]))}
        if not rec["endpoint_status"].upper().startswith("REMOVED"):
            problems = []
            identity_validate.check_endpoint_url(rec["endpoint_url"], problems, "row %d" % (i + 1))
            if problems:
                _fail("; ".join(problems))
        out.append(rec)
    return out


def read_probe(path):
    live, fp = {}, {}
    if not path:
        return live, fp
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            u = norm_url(r.get("endpoint_url", ""))
            if u:
                live[u] = (r.get("live_status") or "").strip()
                if (r.get("fingerprint") or "").strip():
                    fp[u] = r["fingerprint"].strip()
    return live, fp


def read_fixes(path):
    fixes = {}
    if not path:
        return fixes
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            fixes[norm_url(r["endpoint_url"])] = r["new_status"].strip()
    return fixes


def read_name_fixes(path):
    fixes = {}
    if not path:
        return fixes
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            fixes[norm_url(r["endpoint_url"])] = r["new_name"].strip()
    return fixes


def read_drops(path):
    """endpoint_url,reason — rows the USER explicitly chose to drop. Each is
    logged REMOVED-REQUESTED with the reason, so the decision is reversible."""
    drops = {}
    if not path:
        return drops
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            drops[norm_url(r["endpoint_url"])] = (r.get("reason") or "user-requested").strip()
    return drops


def status_class(s):
    m = re.match(r"^\s*([A-Z][A-Z \-]*?)\s*(?:\(|$)", s or "")
    return m.group(1).strip() if m else ""


def resolve_report(path):
    """Resolve one run folder to its master; never fan out into its batches."""
    if not os.path.isdir(path):
        parent = os.path.dirname(os.path.abspath(path))
        run_name = os.path.basename(parent)
        if re.fullmatch(r"run\d+", run_name, re.I) and \
                os.path.basename(path).lower() != (run_name + "_master.csv").lower():
            _fail("run handoff input must be %s_master.csv or the %s folder, "
                  "not a batch/inactive/derived file: %s" %
                  (run_name, run_name, path))
        return path
    run_name = os.path.basename(os.path.normpath(path))
    if re.fullmatch(r"run\d+", run_name, re.I):
        master = os.path.join(path, run_name + "_master.csv")
        if not os.path.isfile(master):
            _fail("run master not found: %s" % master)
        return master
    _fail("directory handoff requires one runN folder, not a report root: %s" % path)


def default_out_dir(report):
    """Keep run handoffs together without cluttering the researcher's run root."""
    parent = os.path.dirname(os.path.abspath(report))
    run_name = os.path.basename(parent)
    stem = os.path.basename(report)
    if re.fullmatch(r"run\d+", run_name, re.I) and \
            stem.lower() == (run_name + "_master.csv").lower():
        return os.path.join(parent, "validation")
    return parent


def main(argv):
    ap = argparse.ArgumentParser(description="Build the two validator deliverables")
    ap.add_argument("report", help="canonical report CSV or one researcher runN folder")
    ap.add_argument("--probe")
    ap.add_argument("--status-fixes")
    ap.add_argument("--name-fixes")
    ap.add_argument("--drop")
    ap.add_argument("--collapse-by-name", action="store_true")
    ap.add_argument("--out-dir")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    a.report = resolve_report(a.report)

    for opt, p in (("--probe", a.probe), ("--status-fixes", a.status_fixes),
                   ("--name-fixes", a.name_fixes), ("--drop", a.drop)):
        if p and not os.path.isfile(p):
            _fail("%s file not found: %s" % (opt, p))
    rows = read_report(a.report)
    live, fps = read_probe(a.probe)
    fixes = read_fixes(a.status_fixes)
    name_fixes = read_name_fixes(a.name_fixes)
    drops = read_drops(a.drop)

    by_url = {norm_url(r["endpoint_url"]): r for r in rows}
    for key, new_name in name_fixes.items():
        r = by_url.get(key)
        if r is None:
            _fail("name fix does not match an input endpoint: %s" % key)
        problems = []
        identity_validate.check_name(new_name, problems, "name fix %s" % key)
        identity_validate.check_name_quality(new_name, r["endpoint_url"], problems, [],
                                             "name fix %s" % key)
        if problems:
            _fail("invalid name fix: " + "; ".join(problems))
    for key, new_status in fixes.items():
        if key not in by_url:
            _fail("status fix does not match an input endpoint: %s" % key)
        m = identity_validate.STATUS_RE.match(new_status)
        if not m or new_status != new_status.strip():
            _fail("invalid status fix for %s: %r" % (key, new_status))
        cls = m.group(1).upper()
        problem = identity_validate.status_reason_problem(
            new_status, cls, require_reason=cls in {"DEAD", "REMOVED"})
        if problem:
            _fail("invalid status fix for %s: %s" % (key, problem))

    stem = os.path.splitext(os.path.basename(a.report))[0]
    out_dir = a.out_dir or default_out_dir(a.report)
    p_final = os.path.join(out_dir, stem + "_final_validated.csv")
    p_review = os.path.join(out_dir, stem + "_review_needed.csv")
    for p in (p_final, p_review):
        if os.path.exists(p) and not a.overwrite:
            _fail("%s exists (use --overwrite)" % p)

    def live_of(r):
        return live.get(norm_url(r["endpoint_url"]), "")

    def is_active(r):
        lv = live_of(r)
        if lv:
            return status_class(lv) in ACTIVE_STATUS
        return status_class(r["endpoint_status"]) in ACTIVE_STATUS  # no probe: trust report

    review = []   # dicts keyed by REVIEW_COLS
    removed = {}  # orig S.No -> (status, issue, detail, kept_url)

    def add_review(status, prio, issue, r, detail, kept=""):
        lv = live_of(r)
        host = host_of(r["endpoint_url"])
        platform = any(host == p or host.endswith("." + p) for p in PLATFORMS) \
            or "polsia.io" in host or host.endswith(".supabase.co") \
            or host.endswith(".azurewebsites.net")
        if r["distribution"] == "Official":
            creator = "vendor name (Official)"
        elif platform:
            creator = "creator not identified — platform host used (%s)" % host
        else:
            creator = "creator not identified"
        review.append({
            "status": status, "priority": prio, "issue": issue, "orig_S.No": r["S.No"],
            "name": r["name"], "endpoint_url": r["endpoint_url"],
            "distribution": r["distribution"], "live_status": lv,
            "active": ("ACTIVE" if is_active(r) else "INACTIVE") if r["endpoint_url"].startswith("http") else "N/A",
            "endpoint_role": role_of(r["endpoint_url"]),
            "official_vendor_endpoint": "YES" if r["distribution"] == "Official" else "NO",
            "creator_attribution": creator,
            "detail": detail, "kept_endpoint_url": kept})

    # 0. confirmed fixes (never inferred from a bulk probe)
    for r in rows:
        nn = name_fixes.get(norm_url(r["endpoint_url"]))
        if nn and nn != r["name"]:
            add_review("FIXED-INFO", "RESOLVED", "NAME-FIXED", r,
                       "name corrected %r -> %r (vendor page evidence)" % (r["name"], nn))
            r["name"] = nn
        nu = fixes.get(norm_url(r["endpoint_url"]))
        if nu and nu != r["endpoint_status"]:
            old = r["endpoint_status"]
            r["endpoint_status"] = nu
            if status_class(nu) not in ACTIVE_STATUS:
                # confirmed inactive class: the row leaves the ACTIVE list. It is
                # listed in the review file with the exact row to append to the
                # inactive file (TEMPORARILY DOWN keeps its attributes).
                moved = dict(r)
                if status_class(nu) in {"DEAD", "REMOVED"}:
                    moved["name"] = moved["distribution"] = moved["category"] = ""
                s = io.StringIO()
                csv.writer(s, lineterminator="").writerow([moved[c] for c in HEADER])
                removed[r["S.No"]] = (
                    "MOVED-INACTIVE", "STATUS-MOVED-INACTIVE",
                    "status %s -> %s after confirmed re-probe; append to the inactive file as: %s"
                    % (old, nu, s.getvalue()), "")
            else:
                add_review("FIXED-INFO", "RESOLVED", "STATUS-FIXED", r,
                           "status corrected %s -> %s after confirmed re-probe" % (old, nu))

    # 0b. explicit user-requested drops (never inferred)
    for r in rows:
        why = drops.get(norm_url(r["endpoint_url"]))
        if why and r["S.No"] not in removed:
            removed[r["S.No"]] = ("REMOVED-REQUESTED", "DROPPED-BY-REQUEST", why, "")

    # 1. non-production hosts
    for r in rows:
        toks = set(re.split(r"[.\-_]", host_of(r["endpoint_url"]))) & NONPROD
        if toks and r["S.No"] not in removed:
            removed[r["S.No"]] = ("REMOVED-NONPROD", "NON-PROD-HOST",
                                  "host label %s — non-production (restore if the vendor lists it as production)"
                                  % "/".join(sorted(toks)), "")

    # 2. exact duplicate endpoint_url (query kept)
    first = {}
    for r in rows:
        k = norm_url(r["endpoint_url"])
        if k in first and r["S.No"] not in removed:
            removed[r["S.No"]] = ("REMOVED-DUPLICATE", "DUPLICATE-ENDPOINT-URL",
                                  "same endpoint_url as S.No %s" % first[k]["S.No"],
                                  first[k]["endpoint_url"])
        else:
            first.setdefault(k, r)

    # 2b. Probe-confirmed DEAD applies to singleton rows as well as name groups.
    for r in rows:
        if r["S.No"] not in removed and live_of(r) == "DEAD":
            removed[r["S.No"]] = (
                "REMOVED-DEAD", "DEAD (probe-confirmed)",
                "probe class DEAD after retry; remove from active handoff", "")

    def score(r):
        u, h = r["endpoint_url"], host_of(r["endpoint_url"])
        toks = [w for w in re.findall(r"[a-z0-9]+", norm_name(r["name"]).replace(" mcp", "")) if len(w) >= 4]
        tok = toks[-1] if toks else ""
        uh = re.sub(r"[^a-z0-9]", "", h + path_of(u))
        return (1 if is_active(r) else 0,
                1 if r["distribution"] == "Official" else 0,
                ROLE_RANK[role_of(u)],
                0 if set(re.split(r"[.\-_]", h)) & (NONPROD | {"test"}) else 1,
                1 if not any(h == x or h.endswith("." + x) for x in PLATFORMS) else 0,
                0 if "latest" in h else 1,
                1 if tok and tok in uh else 0,
                0 if HASH_RE.search(path_of(u)) else 1,
                -int(r["S.No"]) if r["S.No"].isdigit() else 0)

    # 3. same-name groups
    groups = collections.defaultdict(list)
    for r in rows:
        if r["S.No"] not in removed and r["name"]:
            groups[norm_name(r["name"])].append(r)

    for nm, rs in groups.items():
        if len(rs) < 2:
            continue
        best = max(rs, key=score)
        # 3a. all endpoints of the product dead -> remove the product
        if all(live_of(r) == "DEAD" for r in rs):
            for r in rs:
                removed[r["S.No"]] = ("REMOVED-DEAD", "DEAD (all endpoints of this product dead)",
                                      "probe class DEAD on every endpoint", "")
            continue
        for r in rs:
            if r is best:
                continue
            r_base = alias_base(path_of(r["endpoint_url"]))
            best_base = alias_base(path_of(best["endpoint_url"]))
            same_host_role = (
                host_of(r["endpoint_url"]) == host_of(best["endpoint_url"])
                and role_of(r["endpoint_url"]) in {"CONNECT", "VARIANT"}
                and r_base == best_base
                and urllib.parse.urlsplit(r["endpoint_url"]).query ==
                    urllib.parse.urlsplit(best["endpoint_url"]).query
            )
            fp_r, fp_b = fps.get(norm_url(r["endpoint_url"])), fps.get(norm_url(best["endpoint_url"]))
            same_fp = bool(fp_r) and fp_r == fp_b
            same_host = host_of(r["endpoint_url"]) == host_of(best["endpoint_url"])
            if same_host_role and same_fp:
                why = "DUPLICATE-%s (role sibling with identical complete tools/list)" % role_of(r["endpoint_url"])
            elif same_fp and same_host:
                why = "DUPLICATE-SAME-FINGERPRINT (identical complete tools/list as the kept endpoint)"
            elif a.collapse_by_name:
                why = "DUPLICATE-NAME (operator override: same name, no fingerprint evidence)"
            else:
                # 2026-12-08 user rule: an UNVERIFIED same-name row does NOT ship
                # in the final report. It is moved to the review sheet (never
                # deleted) until a human confirms a distinct product or
                # resolves it per the consolidated procedure.
                removed[r["S.No"]] = (
                    "OPEN-REVIEW", "DUPLICATE-NAME-UNVERIFIED",
                    "moved to review sheet: same name as S.No %s; no role-path or "
                    "fingerprint evidence it is the same product — resolve per the "
                    "consolidated procedure: keep only the updated, vendor-documented "
                    "endpoint, or confirm genuinely distinct products (user decision)" % best["S.No"],
                    best["endpoint_url"])
                continue
            removed[r["S.No"]] = ("REMOVED-DUPLICATE", why, "removed; kept S.No %s" % best["S.No"],
                                  best["endpoint_url"])

    # 4. role-path siblings with DIFFERENT names (relationship stated by the researcher) -> review
    by_hp = {}
    for r in rows:
        if r["S.No"] not in removed:
            by_hp.setdefault((host_of(r["endpoint_url"]), alias_base(path_of(r["endpoint_url"]))), r)
    paired_kept = set()
    for r in rows:
        if r["S.No"] in removed:
            continue
        sib = by_hp.get((host_of(r["endpoint_url"]), alias_base(path_of(r["endpoint_url"]))))
        if sib and sib is not r and role_of(r["endpoint_url"]) == "CONNECT":
            # URL shape alone is not merge evidence. Keep both and surface the pair.
            add_review("OPEN-REVIEW", "1", "ROLE-PATH-ALIAS-CONNECT", r,
                       "access-role/OAuth candidate paired with S.No %s (%s); kept in final "
                       "pending vendor evidence or identical complete tools/list fingerprint"
                       % (sib["S.No"], sib["name"]), sib["endpoint_url"])
            if sib["S.No"] not in paired_kept:
                paired_kept.add(sib["S.No"])
                add_review("OPEN-REVIEW", "1", "ROLE-PATH-ALIAS-CONNECT", sib,
                           "paired with access-role candidate %s (%s); no URL-format-only drop"
                           % (r["endpoint_url"], r["name"]), r["endpoint_url"])
        elif sib and sib is not r and norm_name(sib["name"]) != norm_name(r["name"]):
            add_review("OPEN-REVIEW", "1", "ROLE-PATH-ALIAS-DIFFERENT-NAME", r,
                       "differs from S.No %s (%s) only by an access-role path segment but carries a "
                       "different name — kept in final; decide whether it is a separate tier or an alias"
                       % (sib["S.No"], sib["name"]), sib["endpoint_url"])
            if sib["S.No"] not in paired_kept:
                paired_kept.add(sib["S.No"])
                add_review("KEPT-CANONICAL", "RESOLVED", "KEPT-CANONICAL", sib,
                           "kept in final; paired with role-path sibling %s (%s)"
                           % (r["endpoint_url"], r["name"]), r["endpoint_url"])

    kept = [r for r in rows if r["S.No"] not in removed]

    # 5. distribution consistency per host (on the KEPT rows)
    byhost = collections.defaultdict(list)
    for r in kept:
        byhost[host_of(r["endpoint_url"])].append(r)
    for h, rs in sorted(byhost.items()):
        dists = {r["distribution"] for r in rs if r["distribution"]}
        # A small (single-vendor) host cannot be both Official and Community.
        # A gateway (>= GATEWAY_MIN_ROWS rows) MIXING the two is the correct
        # per-pack state; only a UNIFORM gateway (below) needs a human.
        if len(dists) > 1 and len(rs) < GATEWAY_MIN_ROWS:
            for r in rs:
                add_review("OPEN-REVIEW", "2", "MIXED-DISTRIBUTION", r,
                           "host %s mixes %s — decide per pack" % (h, ", ".join(sorted(dists))))
        elif len(rs) >= GATEWAY_MIN_ROWS and len(dists) == 1:
            r0 = rs[0]
            add_review("OPEN-REVIEW", "3", "GATEWAY-UNIFORM-DISTRIBUTION", r0,
                       "%d rows on %s all %s — confirm per underlying pack (this line stands for the host)"
                       % (len(rs), h, next(iter(dists))))

    for r in rows:
        if r["S.No"] in removed:
            st, issue, detail, kept_url = removed[r["S.No"]]
            # an UNVERIFIED same-name removal is still an OPEN decision, not a
            # resolved one — a human must resolve it (keep the updated endpoint,
            # or confirm distinct products) before it is final.
            prio = "1" if issue == "DUPLICATE-NAME-UNVERIFIED" else "RESOLVED"
            add_review(st, prio, issue, r, detail, kept_url)

    # 2026-12-08 user rule: the review sheet must show BOTH endpoints of a
    # duplicate/alias pair, not only the removed one. Add the kept canonical row
    # next to each removed row so a human can compare them side by side.
    kept_by_url = {norm_url(r["endpoint_url"]): r for r in kept}
    for r in rows:
        if r["S.No"] in removed:
            kept_url = removed[r["S.No"]][3]
            kr = kept_by_url.get(norm_url(kept_url))
            if kr is not None and kr["S.No"] not in paired_kept:
                paired_kept.add(kr["S.No"])
                add_review("KEPT-CANONICAL", "RESOLVED", "KEPT-CANONICAL", kr,
                           "kept in final; paired with removed %s (%s)"
                           % (r["endpoint_url"], removed[r["S.No"]][1]),
                           r["endpoint_url"])

    order = {"OPEN-REVIEW": 0, "FIXED-INFO": 1, "MOVED-INACTIVE": 2, "REMOVED-NONPROD": 3,
             "REMOVED-REQUESTED": 4, "REMOVED-DUPLICATE": 5, "REMOVED-DEAD": 6,
             "KEPT-CANONICAL": 7}
    review.sort(key=lambda x: (order.get(x["status"], 9), str(x["priority"] or ""), str(x["issue"] or ""),
                               int(x["orig_S.No"]) if str(x["orig_S.No"]).isdigit() else 0))

    os.makedirs(out_dir, exist_ok=True)
    with open(p_final, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["S.No"] + HEADER)
        for i, r in enumerate(kept, 1):
            w.writerow([i] + [r[c] for c in HEADER])
    with open(p_review, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=REVIEW_COLS)
        w.writeheader()
        w.writerows(review)

    cnt = collections.Counter(x["status"] for x in review)
    print("input rows : %d" % len(rows))
    print("final rows : %d  -> %s" % (len(kept), p_final))
    print("review rows: %d  -> %s" % (len(review), p_review))
    for k in order:
        if cnt.get(k):
            print("  %-18s %d" % (k, cnt[k]))
    print("NEXT: run validate.py on the final file; it must PASS before hand-off.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
