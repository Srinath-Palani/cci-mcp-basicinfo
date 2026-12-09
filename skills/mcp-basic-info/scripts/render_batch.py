#!/usr/bin/env python3
"""render_batch.py — deterministic CSV report renderer for mcp-basic-info runs.

Reads the per-server CSVs (20-row / 6-category schema) in a run directory and
renders EVERY combined report from one in-memory model, so the batch and wide
formats can never disagree with each other or with the per-server CSVs:

  1. batch  — basicinfo_YYYY-MM-DD_HHMMSS.csv      (12 columns, frozen schema)
  2. wide   — mcp_attributes_single_row_YYYY-MM-DD_HHMMSS.csv  (1 row/server, 23 cols)

(2026-12-03: the "long" combined_all_attributes format was removed — redundant
with batch + wide. Filenames now carry a datetime stamp so same-day runs never
collide.)

Per-server CSVs (e.g. 2fin-tax-mcp.csv) are WORKING INPUTS, not deliverables:
by default they are tucked into <run_dir>/per_server/ after rendering so the
output dir holds only the merged reports. Pass --keep-per-server to leave them
in place (current behavior preserved for anyone who wants the per-server files
as output).

Deterministic: same run dir => byte-identical outputs. No network, no auth.

Usage:
  render_batch.py <run_dir> [--date YYYY-MM-DD] [--formats batch,long,wide]
                  [--status-map endpoint_status.json] [--verdicts validation_verdicts.json]
                  [--out-prefix PREFIX] [--keep-per-server]

Inputs found in <run_dir>:
  - per-server CSVs      (auto-detected: 24 data rows, frozen schema header)
  - endpoint_status.json (endpoint_url -> short status code; REQUIRED unless an
                          existing batch CSV in the dir supplies the statuses)
  - validation_verdicts.json (optional; per-server-file verdicts merged into the
                          long format's last two columns)

Exit codes: 0 ok, 1 validation defects, 2 usage error.
"""
import argparse
import csv
import urllib.parse
import json
import os
import re
import shutil
import sys
from collections import OrderedDict

VERSION = "1.0.0"

SCHEMA = [
    ("Server Info", "Name"), ("Server Info", "Description"), ("Server Info", "Category"),
    ("Server Info", "Endpoint URL"), ("Distribution Type", "Official"),
    ("Distribution Type", "Community"), ("Pricing", "Free"), ("Pricing", "Paid"),
    ("Hosting Provider", "SaaS Vendor"), ("Hosting Provider", "3rd Party SaaS"),
    ("Hosting Provider", "GitHub"), ("Hosting Provider", "GitLab"),
    ("Hosting Provider", "Bitbucket"), ("Hosting Provider", "SourceHut/Gitea/Gogs"),
    ("Data Protection", "TLS 1.3"), ("Data Protection", "TLS 1.2"),
    ("Data Protection", "Lower versions or no encryption"),
    ("Transport Protocol", "STDIO"), ("Transport Protocol", "HTTP/SSE"),
    ("Transport Protocol", "StreamableHttp"), ("Transport Protocol", "FastAPI"),
    ("Deployment Approach", "Local"), ("Deployment Approach", "Container"),
    ("Deployment Approach", "Remote"),
]
# UNIFIED SCHEMA (2026-12-01, user rule): ONE skill structure — the project-scope
# variant's attribute list. 24 rows / 7 categories = the 20-row core + FastAPI
# transport + Deployment Approach (remote HTTP endpoint input ⇒ Remote=Yes).
# capabilities / tools_operations / authentication / handshake wire identity /
# compliance rows are EXCLUDED — they belong to /mcp-researcher-skill (GitHub +
# authenticated tier). No GitHub Repository row (excluded by design).
PER_SERVER_HEADER = ["Category", "Attribute", "Status", "Evidence / Value", "Verification Method"]
BATCH_HEADER = ["endpoint_status", "input_name", "endpoint_url", "name", "distribution",
                "pricing_free", "pricing_paid", "hosting", "category", "tls", "transport",
                "deployment", "description"]
# FROZEN batch contract (2026-12-01, user rule): endpoint_status is the FIRST
# column; exactly these 13 columns including deployment (remote endpoint input
# ⇒ Remote); NEVER capabilities / tools_operations / authentication_detail
# (auth-gated ground truth — /mcp-researcher-skill's job; the 2026-11-30 wave-A
# 16-column drift is the bug this freeze fixes). Any other header = a defect.
HOSTING_ORDER = ["SaaS Vendor", "3rd Party SaaS", "GitHub", "GitLab", "Bitbucket",
                 "SourceHut/Gitea/Gogs"]
# Non-per-server files that may live in a run dir — never parsed as per-server data.
ARTIFACT_FILES = {"cleaned_endpoints.csv", "intake_report.csv", "discovered_sets.csv",
                  "probe_results.csv", "intake_summary.json", "endpoint_status.json",
                  "validation_verdicts.json"}

# 2026-12-03 render-guard constants (E1–E4). Mirrors mcp-basicinfo-validator so
# the producer blocks what the checker would flag.
DOUBLED_BRAND_WHITELIST = frozenset({"coc"})  # Coc Coc = Vietnamese browser brand
BANNED_WORD_RE = re.compile(
    r"\b(specialized|amazing|powerful|super|great|excellent|helps)\b", re.I)
BANNED_WORD_BRAND_EXEMPT = frozenset({"great question", "streamline hq"})


def fail(msg):
    print(f"DEFECT: {msg}", file=sys.stderr)
    sys.exit(1)


def sanitize(v):
    """CSV formula-injection defense for any value echoed into an error line."""
    v = str(v)
    if v and v[0] in "=+-@\t\r\n":
        v = "'" + v
    return v.replace("\t", "\\t").replace("\r", "\\r").replace("\n", "\\n")


def ascii_fold(v):
    """ASCII-fold a rendered name/description (2026-12-01 user rule): accented
    letters become their plain base letter (ã→a, ç→c, á→a, ó→o) and typographic
    dashes become a plain hyphen. The batch CSV carries NO special characters —
    even when the vendor's own app text uses them (live case: Aclimação /
    Ablakunio Nyílászáró). Applied to name + description at render time."""
    import unicodedata
    if not v:
        return v
    v = "".join(c for c in unicodedata.normalize("NFKD", v)
                if not unicodedata.combining(c))
    return v.replace("—", "-").replace("–", "-")


def load_per_server(run_dir):
    """Find and validate every per-server CSV (run dir + its per_server/ subdir —
    per-server files are tucked into per_server/ by default after rendering).
    Returns OrderedDict file -> rows."""
    servers = OrderedDict()
    candidates = [os.path.join(run_dir, f) for f in sorted(os.listdir(run_dir))]
    ps_dir = os.path.join(run_dir, "per_server")
    if os.path.isdir(ps_dir):
        candidates += [os.path.join(ps_dir, f) for f in sorted(os.listdir(ps_dir))]
    for path in candidates:
        fname = os.path.basename(path)
        if not fname.endswith(".csv") or fname in ARTIFACT_FILES:
            continue
        if fname.startswith(("basicinfo_", "mcp_attributes_")):
            continue
        if os.path.islink(path):
            fail(f"{fname}: symlink refused")
        if os.path.getsize(path) > 10 * 1024 * 1024:
            fail(f"{fname}: exceeds 10 MiB guard")
        with open(path, newline="") as f:
            rows = list(csv.reader(f))
        if not rows or rows[0][:5] != PER_SERVER_HEADER:
            continue  # not a per-server file (unknown artifact) — skip, don't fail
        body = rows[1:]
        if [(r[0], r[1]) for r in body] != SCHEMA:
            fail(f"{fname}: row set/order does not match the frozen 20-row schema")
        if len(body) != 24:
            fail(f"{fname}: {len(body)} data rows (expected 24)")
        servers[fname] = body
    if not servers:
        fail(f"{run_dir}: no per-server CSVs found")
    return servers


def validate_server(fname, body):
    """Structural guards — mirrors the researcher skill's STEP 4 self-check."""
    m = {r[1]: r for r in body}
    name = m["Name"][2]
    # name must end with " MCP", or be a documented exception: MCP embedded in a
    # word ("MockMCP" — MCP immediately preceded by a letter INSIDE the same
    # token) or the protocol itself.
    mcp_embedded = bool(re.search(r"[A-Za-z]MCP", name))
    if not (name.endswith(" MCP") or name == "Model Context Protocol" or mcp_embedded):
        fail(f"{fname}: name '{sanitize(name)}' does not end with ' MCP'")
    dist_yes = [r[1] for r in body[4:6] if r[2] == "Yes"]
    price_yes = [r[1] for r in body[6:8] if r[2] == "Yes"]
    if len(dist_yes) > 1:
        fail(f"{fname}: both distribution rows Yes")
    if len(price_yes) > 1:
        fail(f"{fname}: both pricing rows Yes")
    desc = m["Description"][2]
    base = name[:-4] if name.endswith(" MCP") else name
    if not desc.startswith(f"{base} MCP Server enables AI assistants to "):
        fail(f"{fname}: description opener mismatch")
    if not desc.endswith("directly into conversational workspaces."):
        fail(f"{fname}: description tail mismatch")
    if desc.count(". ") != 2 or not desc.endswith("."):
        fail(f"{fname}: description is not exactly 3 sentences")
    if len(desc) > 450:
        fail(f"{fname}: description {len(desc)} chars > 450")
    # 2026-12-03 (E1) — doubled vendor prefix: the research step must not prepend
    # the vendor token to a description that already starts with the name base
    # ("Pipeworx Pipeworx NESO …"). Whole-word, first two tokens.
    _toks = desc.split()
    if len(_toks) >= 2 and _toks[0].lower() == _toks[1].lower():
        fail(f"{fname}: doubled prefix/word at description start "
             f"('{_toks[0]} {_toks[1]}') — vendor prepended twice (E1)")
    # 2026-12-03 (E2) — doubled word anywhere (case-insensitive), brand-whitelisted.
    _dm = re.search(r"\b(\w{3,})\s+\1\b", desc, re.I)
    if _dm and _dm.group(1).lower() not in DOUBLED_BRAND_WHITELIST:
        fail(f"{fname}: doubled word '{_dm.group(0)}' in description (E2)")
    # 2026-12-03 (E3) — name-base repetition hard-cap: whole-word, URLs stripped;
    # the fixed template allows 3 slots (opener + 'through the {base} platform'
    # + '{base} Server'); more must be rewritten with 'the platform'/'the service'.
    if len(base) >= 4:
        _nourl = re.sub(r"https?://\S+|\b\S+\.(?:com|io|ai|dev|net|org|app|co)\S*",
                        " ", desc, flags=re.I)
        _occ = len(re.findall(r"\b" + re.escape(base) + r"\b", _nourl, re.I))
        if _occ > 3:
            fail(f"{fname}: name base '{base}' appears {_occ}x in description "
                 f"(>3) — sentences 2/3 use pronouns (E3/trap 36)")
    # 2026-12-03 (E4) — banned marketing/verb words (whole-word, lowercase-only;
    # proper nouns like 'Great Britain' and brand phrases exempt).
    for _bm in BANNED_WORD_RE.finditer(desc):
        _t = _bm.group(0)
        if _t[0].isupper() or _t.lower() in BANNED_WORD_BRAND_EXEMPT:
            continue
        fail(f"{fname}: banned marketing/verb word '{_t}' in description "
             f"(use a functional term; 'helps'→'assists') (E4)")
    for r in body:
        if r[2] in ("Yes", "Connection Pass – Yes") and not r[3].strip():
            fail(f"{fname}: '{r[1]}' = Yes with empty evidence")
        if r[2] == "NA" and not r[3].strip():
            fail(f"{fname}: '{r[1]}' = NA without a reason")
    return m


# 2026-12-07 closed status vocabulary — mirrors mcp-basicinfo-validator V1. A producer
# that ships ACCESS-GATED / BROKEN / UNREACHABLE fails the validator, so
# the renderer maps the known legacy spellings and rejects everything else at render time.
STATUS_VOCAB = ("OPEN", "OAUTH-GATED", "KEY-GATED", "WAF-BLOCKED", "DEAD",
                "TEMPORARILY DOWN", "RECOVERED")
STATUS_LEGACY = (("TRANSIENT-DOWN", "TEMPORARILY DOWN"), ("RATE-LIMITED", "WAF-BLOCKED"),
                 ("BLOCKED", "WAF-BLOCKED"))


def short_status(s):
    """Normalize a verbose status to the short-code convention (Nov-27 format).
    Idempotent: an already-short status passes through unchanged. The class token must
    land in STATUS_VOCAB (legacy TRANSIENT-DOWN / BLOCKED are mapped); anything else is
    a render defect."""
    s = s.strip()
    out = _short_status(s)
    if out:
        cls = out.split(" (")[0].split(" —")[0].strip().upper()
        if cls not in STATUS_VOCAB:
            fail(f"endpoint_status class {cls!r} is not in the closed vocabulary "
                 f"({'/'.join(STATUS_VOCAB)}) — map ACCESS-GATED/BROKEN/"
                 f"UNREACHABLE to the nearest class and keep the detail in parentheses")
    return out


def _short_status(s):
    for old, new in STATUS_LEGACY:
        if s.upper().startswith(old):
            s = new + s[len(old):]
            break
    for code in ("OPEN", "OAUTH-GATED", "KEY-GATED", "WAF-BLOCKED", "DEAD", "TEMPLATE",
                 "UNREACHABLE", "BLOCKED"):
        if s.upper().startswith(code):
            if code in ("OAUTH-GATED",):
                return code
            if code == "TEMPLATE":
                return "DEAD (template/placeholder URL — no live host)"
            # already short (code alone or 'CODE (detail)') — pass through verbatim
            if s == code or (s.startswith(code + " (") and s.endswith(")")):
                return s
            detail = ""
            if "—" in s:
                detail = s[s.index("—") + 2:].strip().rstrip(")")
            elif "(" in s and s.endswith(")"):
                detail = s[s.index("(") + 1:s.rindex(")")]
            if detail:
                return f"{code} ({detail})"
            return code
    return s


def same_server_variants(rows):
    """Return [(row_a, row_b, relation)] for rows on the SAME host whose paths are known
    variants of one endpoint (trailing slash, root vs /mcp, same-mount /sse pair, doubled
    /mcp). Mirrors validator trap 44 so the producer blocks what the checker would flag."""
    by_host = {}
    for r in rows:
        u = urllib.parse.urlparse(r["endpoint_url"].strip())
        if u.netloc:
            by_host.setdefault(u.netloc.lower(), []).append(
                (r, u.path.rstrip("/") or ""))
    hits = []
    for host, entries in by_host.items():
        for i, (ra, pa) in enumerate(entries):
            for rb, pb in entries[i + 1:]:
                rel = None
                if pa == pb:
                    rel = "identical path (trailing-slash desync)"
                elif {pa, pb} == {"", "/mcp"}:
                    rel = "root vs /mcp mount"
                elif pb == pa + "/sse" or pa == pb + "/sse":
                    rel = "same-mount SSE transport pair"
                elif {pa, pb} == {"/mcp", "/mcp/mcp"}:
                    rel = "doubled /mcp mount"
                if rel:
                    hits.append((ra, rb, rel))
    return hits


def derive(m, endpoint_status):
    """Derive every condensed batch cell from the finished per-server rows."""
    # DEAD-endpoint rule (2026-12-01): a dead server's per-server rows are blank
    # by design (dead⇒blank) — render only endpoint_status/input_name/endpoint_url
    # in the batch; every derived attribute stays empty.
    if not m["Name"][2].strip() and not any(
            r[2].strip() for r in m.values() if r[1] != "Endpoint URL"):
        return {
            "input_name": "", "endpoint_url": m["Endpoint URL"][2].split(" ")[0],
            "name": "", "distribution": "", "pricing_free": "", "pricing_paid": "",
            "hosting": "", "category": "", "tls": "", "transport": "",
            "deployment": "", "description": "",
            "endpoint_status": short_status(endpoint_status.get(
                m["Endpoint URL"][2].split(" ")[0], "")),
        }
    # gated-source label ("Connection Failed, marked based on source: Yes")
    # counts as Yes for condensation — the value is evidence-backed, just
    # source-derived instead of live-probe-derived.
    def yes(row):
        return row[2] in ("Yes", "Connection Failed, marked based on source: Yes")
    dist = "Official" if yes(m["Official"]) else (
           "Community" if yes(m["Community"]) else "NA")
    hosting = " + ".join(h for h in HOSTING_ORDER if yes(m[h])) or "NA"
    tls_parts = [n for n, a in (("TLS 1.3", "TLS 1.3"), ("TLS 1.2", "TLS 1.2"))
                 if m[a][2] == "Connection Pass – Yes"]
    if m["Lower versions or no encryption"][2] == "Yes":
        tls = "Lower versions or no encryption"
    elif tls_parts:
        tls = " + ".join(tls_parts)
    else:
        # reason-bearing NA from the TLS evidence cell, else the generic NA
        ev = m["TLS 1.3"][3]
        reason = ""
        if "template" in ev.lower():
            reason = "template URL, no live host"
        elif "NXDOMAIN" in ev:
            m2 = re.search(r"DNS NXDOMAIN[^;,)]*", ev)
            reason = ("unreachable (" + m2.group(0).strip() + ")") if m2 else "unreachable (DNS NXDOMAIN)"
        elif "unreachable" in ev.lower():
            reason = "unreachable (no live host)"
        tls = f"NA — {reason}" if reason else "NA — no successful handshake"
    tr_parts = [n for n, a in (("STDIO", "STDIO"), ("HTTP/SSE", "HTTP/SSE"),
                                ("StreamableHttp", "StreamableHttp"), ("FastAPI", "FastAPI"))
                if m[a][2] == "Connection Pass – Yes"
                # gated rows: the source-labeled value counts too — a 401/402/403
                # answer on /mcp already proves the transport exists (trap 29 /
                # user rule 2026-12-01), and path inference is labeled source-
                # derived. Without this, gated rows rendered "No confirmed remote
                # transport" and tripped trap 29 (live 2026-12-01 case).
                or m[a][2] == "Connection Failed, marked based on source: Yes"]
    transport = " + ".join(tr_parts) if tr_parts else "No confirmed remote transport"
    # deployment: joined Yes rows of the Deployment Approach category (remote
    # HTTP endpoint input ⇒ Remote=Yes per the unified fill rule)
    dep_parts = [n for n, a in (("Local", "Local"), ("Container", "Container"), ("Remote", "Remote"))
                 if m[a][2].startswith("Yes") or m[a][2].startswith("Connection Failed, marked based on source: Yes")]
    deployment = " + ".join(dep_parts) if dep_parts else "NA"
    ep_field = m["Endpoint URL"][2]
    ep = ep_field.split(" ")[0]
    # gated-source Free/Paid rows carry the source label — condense to Yes/No
    def yn(v):
        if v.startswith("Connection Failed, marked based on source: "):
            return v.split(": ", 1)[1].strip()
        return v
    return {
        "input_name": "", "endpoint_url": ep, "name": ascii_fold(m["Name"][2]),
        "distribution": dist,
        "pricing_free": yn(m["Free"][2]), "pricing_paid": yn(m["Paid"][2]), "hosting": hosting,
        "category": m["Category"][2], "tls": tls, "transport": transport,
        "deployment": deployment,
        "description": ascii_fold(m["Description"][2]),
        "endpoint_status": short_status(endpoint_status.get(ep, "")),
    }


def load_order_source(run_dir):
    """Load the internal order/input_name source. Primary: .intake_order.json
    (2026-12-02 user rule — hidden dot-file, NOT a visible CSV in the user's
    folder). Fallback: cleaned_endpoints.csv (legacy run dirs, or
    INTAKE_LEGACY_CSV=1 runs) — read-only, never written by the renderer.
    Returns a list of (input_name, raw_url, normalized_url) in INPUT ORDER."""
    js = os.path.join(run_dir, ".intake_order.json")
    if os.path.exists(js):
        try:
            data = json.load(open(js))
            return [(r.get("input_name", ""), r.get("endpoint_url", ""),
                     r.get("normalized_url", "")) for r in data]
        except (json.JSONDecodeError, OSError):
            pass
    ce = os.path.join(run_dir, "cleaned_endpoints.csv")
    if os.path.exists(ce):
        with open(ce, newline="") as f:
            rows = list(csv.reader(f))[1:]
        return [(r[0] if r else "", r[2] if len(r) > 2 else "",
                 r[3] if len(r) > 3 else "") for r in rows]
    return []


def resolve_order(run_dir, models):
    """Row order = INPUT ORDER, preserved end-to-end. Priority: (1) the internal
    order source (.intake_order.json, or legacy cleaned_endpoints.csv) — the
    intake output, itself in original input order; (2) an existing batch CSV
    (carries the order of the run that produced it); (3) alphabetical fallback
    only when neither exists. The user's list order is never rearranged.

    Matching is spelling-tolerant: a model URL matches an order-source row on
    its normalized_url OR its raw endpoint_url, and trailing-slash variants are
    tried too — the per-server CSV echoes the input verbatim while intake
    normalizes (e.g. 'https://host' vs 'https://host/'), and an exact-only match
    silently re-orders the batch (live 2026-12-01 case: 3 rows appended out of
    order). A model URL never matches more than one order slot."""
    eps = {m["endpoint_url"] for m in models}
    src = load_order_source(run_dir)
    if src:
        order = []
        seen = set()
        for _name, raw, norm in src:
            spellings = [c for c in (norm, raw) if c]
            spellings += [s + "/" for s in spellings if not s.endswith("/")]
            spellings += [s.rstrip("/") for s in spellings if s.endswith("/")]
            for s in spellings:
                if s in eps and s not in seen:
                    order.append(s)
                    seen.add(s)
                    break
        if order:
            return order
    for candidate in sorted(os.listdir(run_dir)):
        if candidate.startswith("basicinfo_") and candidate.endswith(".csv"):
            with open(os.path.join(run_dir, candidate), newline="") as f:
                rows = list(csv.reader(f))
            if rows and rows[0] == BATCH_HEADER:
                order = [r[2] for r in rows[1:] if r[2] in eps]
                if order:
                    return order
    return sorted(eps)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("run_dir")
    ap.add_argument("--date", default=None, help="report datetime stamp "
                    "(default: now, YYYY-MM-DD_HHMMSS; accepts that or a plain date)")
    ap.add_argument("--formats", default="batch,wide")
    ap.add_argument("--status-map", default=None, help="JSON file: endpoint_url -> status")
    ap.add_argument("--verdicts", default=None, help="RETIRED (long format removed 2026-12-03)")
    ap.add_argument("--out-prefix", default=None, help="output filename prefix (default: dir name)")
    ap.add_argument("--keep-artifacts", action="store_true",
                    help="keep ALL run files (default: only basicinfo_* CSVs remain "
                         "in the run dir)")
    ap.add_argument("--keep-per-server", action="store_true",
                    help="leave per-server CSVs in the run dir (default: move them to "
                         "<run_dir>/per_server/ so only merged reports are output)")
    args = ap.parse_args()

    import datetime
    # 2026-12-03 (4C): datetime stamp so two runs same-day never collide/overwrite.
    date = args.date or datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    run_dir = os.path.abspath(args.run_dir)
    if not os.path.isdir(run_dir):
        print(f"usage error: {run_dir} is not a directory", file=sys.stderr)
        sys.exit(2)

    servers = load_per_server(run_dir)

    # endpoint statuses: --status-map > endpoint_status.json > existing batch column
    status_map = {}
    sm_path = args.status_map or os.path.join(run_dir, "endpoint_status.json")
    if os.path.exists(sm_path):
        status_map = json.load(open(sm_path))
    else:
        for candidate in sorted(os.listdir(run_dir)):
            if candidate.startswith("basicinfo_") and candidate.endswith(".csv"):
                with open(os.path.join(run_dir, candidate), newline="") as f:
                    rows = list(csv.reader(f))
                if rows and rows[0] == BATCH_HEADER:
                    status_map = {r[2]: r[0] for r in rows[1:]}
                    break
    if not status_map:
        fail("no endpoint statuses: provide endpoint_status.json (or --status-map) or keep an "
             "existing batch CSV in the run dir")

    models, by_endpoint = [], {}
    for fname, body in servers.items():
        # DEAD-endpoint rule (2026-12-01): a per-server CSV whose only filled
        # Server Info row is Endpoint URL belongs to a completely-dead endpoint —
        # all researched attributes are blank by design (dead⇒blank). Skip the
        # full structural validation (name/description guards) for these; the
        # batch row still renders endpoint_status + input_name + endpoint_url.
        ep_row = next((r for r in body if r[1] == "Endpoint URL"), None)
        name_row = next((r for r in body if r[1] == "Name"), None)
        if ep_row and name_row and not name_row[2].strip() and not any(
                r[2].strip() for r in body if r[1] not in ("Endpoint URL",)):
            m = {r[1]: r for r in body}
        else:
            m = validate_server(fname, body)
        row = derive(m, status_map)
        by_endpoint[row["endpoint_url"]] = (fname, row, m)
        models.append(row)

    # input_name: the internal order source (.intake_order.json / legacy
    # cleaned_endpoints.csv — the intake ground truth, has EVERY input row,
    # active and dead alike) takes PRIORITY. An existing batch CSV is only a
    # fallback: since the active/dead split (2026-12-01), the batch file no
    # longer contains the dead rows, so batch-sourced input_names silently
    # blanked every dead row on re-render (live case: 'Alpha Input' became '').
    input_names = {}
    src = load_order_source(run_dir)
    for name, raw, norm in src:
        # spelling-tolerant lookup: map BOTH the raw endpoint_url and the
        # normalized_url (plus trailing-slash variants) to input_name —
        # per-server CSVs echo the input verbatim, intake normalizes.
        spellings = [c for c in (raw, norm) if c]
        for s in spellings + [x + "/" for x in spellings if not x.endswith("/")] \
                          + [x.rstrip("/") for x in spellings if x.endswith("/")]:
            input_names.setdefault(s, name)
    if not input_names:
        for candidate in sorted(os.listdir(run_dir)):
            if candidate.startswith("basicinfo_") and candidate.endswith(".csv"):
                with open(os.path.join(run_dir, candidate), newline="") as f:
                    rows = list(csv.reader(f))
                if rows and rows[0] == BATCH_HEADER:
                    input_names = {r[2]: r[1] for r in rows[1:]}
                    break
    for row in models:
        row["input_name"] = input_names.get(row["endpoint_url"],
                                            row["name"][:-4] if row["name"].endswith(" MCP") else row["name"])

    # order the rows back to the user's input sequence: the internal order
    # source first (intake preserves input order), else an existing batch, else
    # file order — never alphabetical unless no order source exists
    order = resolve_order(run_dir, models)
    ordered = sorted(models, key=lambda r: order.index(r["endpoint_url"])
                     if r["endpoint_url"] in order else len(order))
    # same-server duplicate guard (2026-12-07): variants of ONE endpoint must be ONE row
    for ra, rb, rel in same_server_variants(ordered):
        fail(f"same-server duplicate rows ({rel}): {ra['endpoint_url']} and "
             f"{rb['endpoint_url']} — consolidate to ONE row; run scripts/canonical_endpoint.py "
             f"to pick the canonical URL and note the other in the Endpoint URL evidence")
    # servers absent from any order source (endpoint changed between runs, etc.)
    # keep their model (file-sorted) sequence after the ordered ones
    if [r["endpoint_url"] for r in ordered] != [e for e in order]:
        print(f"  note: {len(ordered) - len(order)} server(s) had no order source row "
              f"(appended in file order)", file=sys.stderr)

    prefix = args.out_prefix or os.path.basename(run_dir.rstrip("/"))
    formats = [f.strip() for f in args.formats.split(",") if f.strip()]
    written = []

    # ACTIVE/DEAD SPLIT (2026-12-01, user rule): the main basicinfo report carries
    # ONLY active rows — everything the user asked to track as active (OPEN /
    # OAUTH-GATED / KEY-GATED / WAF-BLOCKED / RATE-LIMITED / UNREACHABLE with
    # attributes). Rows that are NOT active — confirmed-DEAD AND TRANSIENT-DOWN
    # (temporarily down) — are removed from the main report and written to a
    # SEPARATE not-active report, where TEMPORARILY DOWN is labeled distinctly
    # from DEAD so the two can be identified separately (transient rows get
    # retried in a later run; dead rows do not). Both files keep the user's exact
    # input order for side-by-side spreadsheet tracking.
    def is_not_active(r):
        s = r["endpoint_status"].upper()
        return s.startswith("DEAD") or s.startswith("TRANSIENT-DOWN") \
            or s.startswith("TEMPORARILY DOWN")

    active_rows = [r for r in ordered if not is_not_active(r)]
    dead_rows = [r for r in ordered if is_not_active(r)]

    if "batch" in formats:
        path = os.path.join(run_dir, f"basicinfo_{date}.csv") if prefix == os.path.basename(run_dir) \
            else os.path.join(run_dir, f"{prefix}_basicinfo_{date}.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(BATCH_HEADER)
            for r in active_rows:
                w.writerow([r[c] for c in BATCH_HEADER])
        written.append(path)
        if dead_rows:
            # separate not-active report — same frozen 13-col contract, same input
            # order, DEAD and TRANSIENT-DOWN (temporarily down) rows. Transient
            # rows keep their source-derived attributes (they are not dead — the
            # dead⇒blank rule applies only to confirmed-DEAD); dead rows blank.
            dpath = os.path.join(run_dir, f"basicinfo_dead_{date}.csv") \
                if prefix == os.path.basename(run_dir) \
                else os.path.join(run_dir, f"{prefix}_basicinfo_dead_{date}.csv")
            with open(dpath, "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(BATCH_HEADER)
                for r in dead_rows:
                    w.writerow([r[c] for c in BATCH_HEADER])
            written.append(dpath)

    if "wide" in formats:
        wide_cols = ["endpoint_status", "input_name", "endpoint_url"] + [a for _, a in SCHEMA]
        path = os.path.join(run_dir, f"mcp_attributes_single_row_{date}.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(wide_cols)
            for r in ordered:
                fname, _, m = by_endpoint[r["endpoint_url"]]
                w.writerow([r["endpoint_status"], r["input_name"], r["endpoint_url"]]
                           + [m[a][2] for _, a in SCHEMA])
        written.append(path)

    # 2026-12-03 (4C): the "long" combined_all_attributes format is REMOVED —
    # redundant with the batch + wide formats and a source of confusion. Only
    # "batch" and "wide" are produced.

    print(f"render_batch.py v{VERSION}: {len(ordered)} servers from {run_dir}")
    for p in written:
        print(f"  wrote {os.path.basename(p)}")
    if not written:
        print("  (no formats selected)")

    # per-server CSVs are working inputs, not deliverables — tuck them away unless
    # explicitly kept (re-running with --keep-per-server finds them again: the
    # per_server/ subdir is also scanned by load_per_server)
    if not args.keep_per_server:
        ps_dir = os.path.join(run_dir, "per_server")
        os.makedirs(ps_dir, exist_ok=True)
        moved = 0
        for fname in list(servers):
            src = os.path.join(run_dir, fname)
            if os.path.exists(src):
                os.replace(src, os.path.join(ps_dir, fname))
                moved += 1
        if moved:
            print(f"  per-server CSVs: {moved} moved to per_server/ (use --keep-per-server "
                  f"to keep them in the run dir)")

    # RUN-HYGIENE SWEEP (default): the run dir ends with ONLY the deliverables —
    # basicinfo_*.csv + mcp_attributes_single_row_*.csv (user rule 2026-12-01: no
    # other files may persist in the local output folder after a run). Pipeline
    # artifacts (intake/probe/status files, per_server/, the wide report and any
    # other working files the run produced) are deleted. Pass --keep-artifacts to
    # keep everything for debugging; validation must re-probe live anyway
    # (it never trusts the run's own probe data).
    # ORDER-SOURCE PRESERVATION (2026-12-01 order bug + 2026-12-02 user rule):
    # the input order + input_name source is .intake_order.json — a HIDDEN
    # dot-file, internal to the pipeline, never a visible CSV in the user's
    # folder. It is ALWAYS kept (deleting it made later re-renders fall back to
    # alphabetical and silently rearrange the user's spreadsheet rows). A legacy
    # visible cleaned_endpoints.csv (old run dirs) is converted: loaded into the
    # hidden JSON if absent, then deleted — the user's folder never shows it.
    if args.keep_artifacts:
        print("  keeping all artifacts (--keep-artifacts)")
    else:
        keep_prefixes = ("basicinfo_", "mcp_attributes_")
        ce = os.path.join(run_dir, "cleaned_endpoints.csv")
        js = os.path.join(run_dir, ".intake_order.json")
        if os.path.exists(ce) and not os.path.exists(js):
            try:
                legacy = load_order_source(run_dir)
                with open(js, "w") as f:
                    json.dump([{"input_name": n, "endpoint_url": raw,
                                "normalized_url": norm, "tag": ""}
                               for n, raw, norm in legacy], f, ensure_ascii=False, indent=1)
            except OSError:
                pass
        removed = []
        for fname in list(os.listdir(run_dir)):
            fpath = os.path.join(run_dir, fname)
            if fname.startswith(keep_prefixes) and fname.endswith(".csv"):
                continue  # deliverables
            if fname == ".intake_order.json":
                continue  # ORDER SOURCE (internal, hidden) — always kept
            if fname in ARTIFACT_FILES or fname.endswith((".csv", ".json")) \
               or fname in ("per_server",) or os.path.isdir(fpath):
                try:
                    if os.path.isdir(fpath):
                        shutil.rmtree(fpath)
                    else:
                        os.remove(fpath)
                    removed.append(fname)
                except OSError:
                    pass
        if removed:
            print(f"  run hygiene: removed {len(removed)} working file(s)/dir(s) — "
                  f"run dir holds only the deliverable CSVs")
        else:
            print("  run hygiene: nothing to clean")


if __name__ == "__main__":
    main()
