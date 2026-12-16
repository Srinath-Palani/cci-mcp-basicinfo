#!/usr/bin/env python3
"""
mcp-endpoint-identity-qa — Phase 3 deterministic QA engine.

Second-line audit of the canonical S.No + 5-column identity report
(S.No, endpoint_status, endpoint_url, name, distribution, category).
Legacy missing-S.No input receives a MAJOR, never a clean PASS.
NO network calls. Same input => same output.

It re-derives every mechanical check from the raw CSV — it never reads the
validator's verdicts. Findings are trap-cited and labeled `mechanical`.
Judgment checks (name re-resolution, official-vs-public duplicate calls,
live activity) belong to the agent (Phase 4); a `--probe live.csv` file
(endpoint_url,live_status) folds live evidence into the annotation.

Artifacts for runN masters and runN/validation/ handoffs go to runN/qa/:
  <stem>_qa_final.csv  — input rows + qa_comment column BEFORE
                             endpoint_status
  <stem>_qa_findings.csv   — one row per finding
  <stem>_qa_summary.json   — machine-readable pass/fail + coverage
Standalone non-run inputs retain beside-input artifacts and qa_summary.json.

Usage:
  qa_check.py <report.csv> [--sample-plan selected.csv]
                           [--probe live.csv] [--sample N | --full]
                           [--vendor-verified evidence.json|urls.txt]
                           [--merge-judgment agent_findings.csv]
  qa_check.py --selftest              # run the seeded-defect fixtures
  qa_check.py --schema                # print the expected schema

Input may be the canonical report, legacy 5-column report (WARN), OR its own
_qa_final output (qa_comment is stripped). Directory mode prefers the
validator's final_validated handoff over the same-stem raw report.

--probe accepts a live_probe.py CSV; when it carries a final_url /
canonical_url / redirected_url column, redirect findings
(endpoint-redirect) and duplicate detection on redirect-RESOLVED urls
(dup-resolved-url) are enabled.

--vendor-verified: JSON list of
  {"endpoint_url": ..., "vendor_page": ..., "quoted_title": ...,
   "verified_date": "YYYY-MM-DD"}
(endpoint_url + vendor_page required) or a legacy plain URL list.

--merge-judgment folds agent Phase-4 findings (same findings schema)
into the report deterministically, deduplicated on
(file_line, check, endpoint_url).
  qa_check.py --selftest              # run the seeded-defect fixtures
  qa_check.py --schema                # print the expected schema

Exit code: 0 = PASS/WARN (no BLOCKER), 1 = FAIL (BLOCKER or missed seed),
2 = usage error.

Security posture (matches the validator):
  - Read-only on every inspected file; only _qa_ artifacts are written.
  - No network, no subprocess, no eval/exec, no GitHub API.
  - CSV formula-injection defense on every echoed cell.
  - Symlink rejection and a 10 MiB resource bound on inspected files.
"""

__version__ = "1.10.0"
SELFTEST_LABEL = "NOT RUN"

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import urllib.parse

MAX_BYTES = 10 * 1024 * 1024
_FORMULA_LEAD = ("=", "+", "-", "@", "\t", "\r", "\n")

BATCH_HEADER = ["endpoint_status", "endpoint_url", "name", "distribution", "category"]
DISTRIBUTION_VALUES = {"Official", "Community"}
CATEGORY_VALUES = {
    "File and Document Management",
    "Developer and Coding Tools",
    "Data and Information Retrieval",
    "Productivity and Communication",
}
STATUS_RE = re.compile(
    r"^(OPEN|OAUTH-GATED|KEY-GATED|WAF-BLOCKED|RATE-LIMITED|UNREACHABLE|"
    r"TEMPORARILY DOWN|DEAD|REMOVED)"
    r"(?:\s*\([^()]*(?:\([^()]*\)[^()]*)*\))?\s*$"
)
ACTIVE_CLASSES = {"OPEN", "OAUTH-GATED", "KEY-GATED"}
INACTIVE_CLASSES = {"WAF-BLOCKED", "RATE-LIMITED", "UNREACHABLE",
                    "TEMPORARILY DOWN", "DEAD"}
TRANSIENT_CLASSES = {"WAF-BLOCKED", "RATE-LIMITED", "UNREACHABLE",
                     "TEMPORARILY DOWN"}
LIVE_STATUS_RE = re.compile(
    r"^(OPEN|OAUTH-GATED|KEY-GATED|WAF-BLOCKED|RATE-LIMITED|UNREACHABLE|"
    r"TEMPORARILY DOWN|DEAD)(?:\s*\([^()]*(?:\([^()]*\)[^()]*)*\))?\s*$")
DEAD_STATUS_RE = re.compile(r"^\s*(DEAD|REMOVED)\b", re.IGNORECASE)
SUFFIX_EXCEPTION_RE = re.compile(r"[A-Za-z0-9]MCP|Model Context Protocol")
TOOLCOUNT_RE = re.compile(
    r"""\b\d+\s*-\s*Tool\s+Pack\b
    | \(\s*\d+\s+Tools?\b[^)]*\)
    | \(\s*part\s+\d+\s*,[^)]*\)
    | \(\s*\d+\s+Tools?\s+incl\.[^)]*\)""",
    re.IGNORECASE | re.VERBOSE,
)
DESCRIPTION_LEAK_RE = re.compile(r",\s*[A-Za-z][A-Za-z0-9-]*\s+discarded\b", re.I)
FOREIGN_TOKENS = {
    "certidao", "certidoes", "negativa", "feitos", "debitos", "processos",
    "processo", "empregador", "precos", "preco", "marcas", "alertas", "baja",
    "nuevos", "negocios", "sancoes", "punidas", "procedimentos", "pesquisa",
    "trabalho", "publico", "ministerio", "autonomos", "empresas", "cataluna",
    "iglesia", "catolica", "agentes", "trau", "dich", "raus", "muziek",
    "maken", "mors", "dag", "avec",
}
FOREIGN_TOKEN_RE = re.compile(
    r"\b(" + "|".join(sorted(map(re.escape, FOREIGN_TOKENS))) + r")\b", re.I)
PLACEHOLDER_RE = re.compile(r"\{[^}]*\}")

# Allowed name characters (user rule 2026-12-10; relaxed 2026-12-13): ASCII
# letters, digits, space, and - . & ( ) / + ! : @ _ # * (comma only when the
# resolved source title carries it — same contract as render_batch.py /
# validate.py; nothing is default in a Name, the source title is the
# authority and the allowlist only filters it).
#   / + : @ _           -> allowed without extra verification (ordinary brand
#                          characters: text/html, 07:00, focus@will, TAS_MAP,
#                          C++ — user relax 2026-12-13)
#   ! * #               -> CONDITIONAL (decoration-prone): allowed ONLY when
#                          the vendor page genuinely shows the character in
#                          the product name (Yahoo!, E*TRADE, C#). Without
#                          that vendor evidence the row is flagged
#                          name-vendor-verify (MAJOR) — never auto-accepted,
#                          never auto-normalized.
# Apostrophes, non-ASCII -> hard defects.
NAME_ALLOWED_RE = re.compile(r"^[A-Za-z0-9 &.,\-()/_+!:@#*]*$")
CONDITIONAL_CHARS = set("!*#")
# Technical terms whose hyphenated components collide with the narrow
# foreign-token list (e.g. Norwegian "dag" inside the IPFS codec "dag-pb").
# A component of a technical term present in the name is not a foreign word.
TECHNICAL_TERMS = ("dag-pb", "dag-cbor", "cidv1", "cidv0", "unixfs")
# Vendor-verified brand phrases (2026-12-14): when the full brand phrase is
# present in the name, its tokens are brand, not foreign descriptors.
# "Preco Justo" — logo/footer brand "Preço Justo AI" at https://precojusto.ai
# (ASCII-folded per the naming rules). A bare "preco" outside this phrase
# still fires the backstop.
BRAND_PHRASES = ("preco justo",)
# endpoint_urls whose special-character names are CONFIRMED on the vendor
# page (agent Phase 4 evidence), loaded via --vendor-verified.
_vendor_verified = set()
PAREN_NEST_RE = re.compile(r"\([^()]*\(")

GATEWAY_EXCEPTIONS = ("nexgendata-mcp-proxy.steve-corbeil.workers.dev",)
# Transport mounts / access-role / auth / version scaffolding. Two URLs on ONE
# host whose paths differ only in these segments are the SAME server (role /
# transport alias) per the researcher's duplicate-resolution classes — QA
# classifies them as dup-role-alias candidates, not proof of duplication.
URL_SCAFFOLD = {"mcp", "sse", "api", "v1", "v2", "v3", "mcp-server",
                "messages", "connect", "account", "public", "oauth",
                "mcp-auth", "auth", "login", "open", "member", "compte"}
NONPROD_TOKENS = {"sandbox", "preprod", "staging", "stage", "uat", "demo", "qa"}

GATEWAY_PREFIXES = (
    ("agent-observatory-sensor.nolimit-observatory.workers.dev", "Open Agent Utility Index"),
    ("gateway.pipeworx.io", "Pipeworx"),
    ("api.mcp.ai", "MCP.ai"),
    ("mcp.apify.com", "Apify"),
    ("apify.actor", "Apify"),
    ("cotlet.dev", "Cotlet"),
    ("usefulapi.io", "UsefulAPI"),
    ("api.universalmcp.app", "Universal MCP"),
    ("api.superglue.cloud", "superglue"),
    ("smithery.ai", "Smithery"),
    ("waystation", "Waystation"),
    ("agishub", "Agishub"),
    ("olyport", "Olyport"),
    ("doc2mcp", "Doc2MCP"),
)

# Trap numbers behind each check — cross-referenced with the researcher's
# rules file; a rule the QA layer does not enforce must be surfaced.
ENFORCED_TRAPS = {
    "dup-endpoint-url": "trap-40s",
    "dup-name": "trap-47-era", "dup-role-alias": "dup-resolve",
    "blank-endpoint": "contract", "endpoint-url-invalid": "contract",
    "nonprod-host": "non-prod",
    "name-apostrophe": "branch-rule",
    "name-special-char": "trap-34", "name-language": "trap-47",
    "name-toolcount": "trap-48", "name-prefix": "trap-49+52",
    "name-description-leak": "trap-50",
    "name-vendor-verify": "vendor-verbatim",
    "blank-attribute": "contract",
    "endpoint-redirect": "canonical-url",
    "dup-resolved-url": "trap-40s",
    "s.no": "contract", "value-whitespace": "contract",
    "removed-reason": "contract", "inactive-reason": "contract",
    "probe-missing": "coverage", "probe-invalid": "coverage",
    "cross-file-dup-url": "trap-40s", "cross-file-dup-name": "trap-47-era",
    "cross-file-role-alias": "dup-resolve", "cross-file-drift": "split-rule",
}

SEVERITY = {
    "dup-endpoint-url": "BLOCKER",
    "dup-name": "BLOCKER", "dup-role-alias": "MAJOR",
    "blank-endpoint": "BLOCKER", "endpoint-url-invalid": "BLOCKER",
    "nonprod-host": "MAJOR",
    "name-apostrophe": "BLOCKER",
    "name-special-char": "BLOCKER", "name-language": "BLOCKER",
    "status-vocabulary": "BLOCKER", "dead-rows-blank": "BLOCKER",
    "blank-attribute": "BLOCKER",
    "placeholder-url": "BLOCKER",
    "name-suffix": "MAJOR", "name-unofficial": "MAJOR",
    "name-toolcount": "MAJOR", "name-description-leak": "MAJOR",
    "name-prefix": "MAJOR", "file-placement": "MAJOR",
    "name-vendor-verify": "MAJOR",
    "name-case": "MAJOR",
    "endpoint-empty-path": "BLOCKER",
    "endpoint-redirect": "MAJOR", "dup-resolved-url": "BLOCKER",
    "distribution-vocab": "MAJOR", "category-vocab": "MAJOR",
    "probe-mismatch": "BLOCKER",
    "s.no": "BLOCKER", "s.no-missing": "MAJOR", "row-shape": "BLOCKER",
    "value-whitespace": "BLOCKER", "removed-reason": "BLOCKER",
    "inactive-reason": "BLOCKER",
    "probe-missing": "BLOCKER", "probe-invalid": "BLOCKER",
    "cross-file-dup-url": "BLOCKER", "cross-file-dup-name": "BLOCKER",
    "cross-file-role-alias": "MAJOR", "cross-file-drift": "MAJOR",
}

HANDOFF_SUFFIXES = ("_final_validated.csv", "_review_needed.csv")


def sanitize(v):
    s = "" if v is None else str(v)
    if s[:1] in _FORMULA_LEAD:
        s = "'" + s
    return s.replace("\r", " ").replace("\n", " ")


def safe_row(values):
    """Neutralize every cell emitted to a spreadsheet-compatible CSV."""
    return [sanitize(v) for v in values]


def gateway_prefix_for(url):
    host = (urllib.parse.urlsplit((url or "").strip()).hostname or "").lower()
    if any(x in host for x in GATEWAY_EXCEPTIONS):
        return None  # personal proxies keep the tool's own name
    for needle, prefix in GATEWAY_PREFIXES:
        if needle in host:
            return prefix
    return None


def url_key(url):
    """(host, meaningful-path-tuple, normalized-query) with transport/role/
    version scaffolding stripped from the path — the same-server key for the
    role-alias classifier. Query strings are KEPT: different ?tools= values on
    one gateway host are different packs, never aliases."""
    p = urllib.parse.urlsplit((url or "").strip())
    host = (p.hostname or "").lower()
    try:
        port = p.port
    except ValueError:
        port = None
    if port is not None:
        host = "%s:%d" % (host, port)
    segs = [seg for seg in p.path.strip("/").split("/")
            if seg and seg.lower() not in URL_SCAFFOLD]
    q = "&".join(sorted(p.query.split("&"))) if p.query else ""
    return host, tuple(segs), q


def same_server_role_alias(a, b):
    """True for a role/transport alias candidate (same host, meaningful path,
    query). Vendor/live evidence is still required; QA never merges rows."""
    ka, kb = url_key(a), url_key(b)
    return bool(ka[0]) and ka == kb


def name_base(name):
    return re.sub(r"\s+MCP$", "", (name or "").strip(), flags=re.I).strip()


def foreign_hits(name):
    """Distinctive foreign tokens in a name, EXCLUDING components of technical
    terms present in the name (the Norwegian word "dag" inside the IPFS codec
    "dag-pb" is not a foreign descriptor)."""
    hits = sorted({m.group(1).lower() for m in FOREIGN_TOKEN_RE.finditer(name or "")})
    if not hits:
        return []
    low = (name or "").lower()
    for term in TECHNICAL_TERMS:
        if term in low:
            hits = [h for h in hits if h not in term.split("-")]
    for phrase in BRAND_PHRASES:
        if phrase in low:
            hits = [h for h in hits if h not in phrase.split()]
    return hits


class Rows(list):
    """Parsed rows plus the input's serial-column policy."""
    has_sno = True


class Row(object):
    def __init__(self, line, s_no, rec):
        self.line = line          # file line (header = line 1), NOT S.No
        self.raw_s_no = "" if rec.get("S.No") is None else str(rec.get("S.No"))
        if "S.No" not in rec:
            self.raw_s_no = "" if s_no is None else str(s_no)
        self.s_no = self.raw_s_no.strip()
        self.raw_status = str(rec.get("endpoint_status") or "")
        self.raw_url = str(rec.get("endpoint_url") or "")
        self.raw_name = str(rec.get("name") or "")
        self.raw_distribution = str(rec.get("distribution") or "")
        self.raw_category = str(rec.get("category") or "")
        # Normalized copies are for checks only; output uses the raw cells.
        self.status = self.raw_status.strip()
        self.url = self.raw_url.strip()
        self.name = self.raw_name.strip()
        self.distribution = self.raw_distribution.strip()
        self.category = self.raw_category.strip()


def check_file(path, findings):
    if os.path.islink(path):
        raise ValueError("refusing symlink input: %s" % path)
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError("input exceeds 10 MiB: %s" % path)
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        has_sno = header[:1] == ["S.No"]
        cols = header[1:] if has_sno else header
        # Idempotency: accept our own final or legacy annotated output.
        if cols and cols[0] == "qa_comment":
            cols = cols[1:]
        if cols != BATCH_HEADER:
            findings.append(dict(severity="BLOCKER", s_no="", file_line=1,
                endpoint_url="", name="", check="header-contract", trap="contract",
                kind="mechanical",
                finding="header is %r — expected S.No,%s plus optional qa_comment" % (
                    ",".join(header), ",".join(BATCH_HEADER)),
                suggested_fix="return the report to the researcher/validator for "
                              "re-rendering with the canonical S.No + five columns",
                evidence="qa_check.py"))
            rows = Rows()
            rows.has_sno = has_sno
            return rows
        rows = Rows()
        rows.has_sno = has_sno
        if not has_sno:
            findings.append(dict(severity="MAJOR", s_no="", file_line=1,
                endpoint_url="", name="", check="s.no-missing", trap="contract",
                kind="mechanical",
                finding="legacy five-column input has no canonical leading S.No",
                suggested_fix="return to the researcher/validator for a canonical "
                              "S.No + five-column handoff; QA does not repair it",
                evidence="qa_check.py"))
        for i, rec in enumerate(reader, 1):
            line = reader.line_num
            s_no = (rec.get("S.No") or "").strip() if has_sno else str(i)
            row = Row(line, s_no, rec)
            rows.append(row)
            if has_sno and s_no != str(i):
                add(findings, row, "s.no",
                    "line %d: S.No %r should be %d" % (line, s_no, i),
                    "return to the researcher/validator for sequential 1..N "
                    "renumbering; QA never repairs the audited report")
            if rec.get(None):
                add(findings, row, "row-shape",
                    "line %d: row has cells beyond the frozen schema" % line,
                    "return to the researcher/validator for schema correction")
        return rows


def add(findings, row, check, finding, fix, severity=None):
    findings.append(dict(severity=severity or SEVERITY[check], s_no=row.s_no,
        file_line=row.line, endpoint_url=sanitize(row.url),
        name=sanitize(row.name), check=check,
        trap=ENFORCED_TRAPS.get(check, "contract"), kind="mechanical",
        finding=finding, suggested_fix=fix, evidence="qa_check.py"))


def probe_eligible(row):
    """Only absolute hosted HTTP(S) endpoint URLs are probe targets."""
    try:
        parsed = urllib.parse.urlsplit(row.url)
        # Accessing port also validates malformed/non-numeric port values.
        parsed.port
        return (parsed.scheme.lower() in {"http", "https"} and
                bool(parsed.hostname) and parsed.username is None and
                parsed.password is None)
    except ValueError:
        return False


def qa_rows(rows, findings, filename, probe):
    """All per-row and cross-row mechanical checks."""
    by_url, by_name, by_mount = {}, {}, {}
    for r in rows:
        if r.url:
            by_url.setdefault(r.url, []).append(r)
            by_mount.setdefault(url_key(r.url), []).append(r)
        if r.name:
            by_name.setdefault(r.name.lower(), []).append(r)

    for group in by_url.values():
        if len(group) > 1:
            for r in group:
                add(findings, r, "dup-endpoint-url",
                    "endpoint_url appears on lines %s — one endpoint = one row" %
                    ", ".join(str(x.line) for x in group),
                    "return the duplicate candidate to the researcher/validator "
                    "for evidence-based resolution; QA never drops rows")

    # URL-shape alias candidates are independent of names. This catches mounts
    # whose names differ, while meaningful path segments and queries preserve
    # capability mounts and gateway packs as distinct candidates.
    for key, group in by_mount.items():
        if key[0] and len({g.url for g in group}) > 1:
            lines = ", ".join(str(x.line) for x in group)
            for r in group:
                add(findings, r, "dup-role-alias",
                    "role/transport URL-shape candidate on lines %s; vendor and "
                    "live evidence must decide whether it is the same server" % lines,
                    "send both candidates through researcher/validator vendor and "
                    "MCP probing; QA does not merge or select a survivor")

    for group in by_name.values():
        if len(group) > 1 and len({g.url for g in group}) > 1:
            non_alias = set()
            for i, left in enumerate(group):
                for right in group[i + 1:]:
                    if left.url != right.url and not same_server_role_alias(
                            left.url, right.url):
                        non_alias.update((left.line, right.line))
            for r in group:
                if r.line in non_alias:
                    add(findings, r, "dup-name",
                        "name %r appears with different endpoints (lines %s) — "
                        "a duplicate or genuinely distinct product candidate" %
                        (r.name, ", ".join(str(x.line) for x in group)),
                        "return the pair to researcher/validator for vendor and "
                        "live evidence; genuinely distinct same-name products go "
                        "to the user for a naming/drop decision, never automatic repair")

    for r in rows:
        where = "line %d" % r.line
        cls = r.status.split("(")[0].strip().upper()
        raw_cells = (("endpoint_status", r.raw_status), ("endpoint_url", r.raw_url),
                     ("name", r.raw_name), ("distribution", r.raw_distribution),
                     ("category", r.raw_category))
        whitespace_fields = [label for label, raw in raw_cells if raw != raw.strip()]
        if whitespace_fields:
            add(findings, r, "value-whitespace",
                "%s: leading/trailing whitespace in %s" %
                (where, "/".join(whitespace_fields)),
                "return to researcher/validator for whitespace correction; "
                "annotated output preserves the raw cells")
        if cls in INACTIVE_CLASSES or cls == "REMOVED":
            reason_match = re.fullmatch(re.escape(cls) + r"\s*\((.*)\)\s*", r.status)
            reason = reason_match.group(1).strip() if reason_match else ""
            if not re.search(r"[A-Za-z]", reason):
                check = "removed-reason" if cls == "REMOVED" else "inactive-reason"
                add(findings, r, check,
                    "%s: %s row lacks a readable plain-English reason" % (where, cls),
                    "return to researcher/validator for a readable inactive-class reason")
        if not STATUS_RE.match(r.status or ""):
            add(findings, r, "status-vocabulary",
                "%s: status %r is blank/free-prose/out-of-vocabulary" % (where, r.status),
                "use the frozen 8-class vocabulary, optionally CLASS (short reason)")
        if not r.url:
            add(findings, r, "blank-endpoint",
                "%s: endpoint_url is blank; hosted MCP reports require a URL" % where,
                "return to researcher/validator for the hosted endpoint URL")
        elif not probe_eligible(r):
            add(findings, r, "endpoint-url-invalid",
                "%s: endpoint_url %r is not an absolute HTTP(S) hosted URL" %
                (where, r.url),
                "return to researcher/validator for an absolute hosted MCP URL; "
                "N/A, stdio, malformed and non-HTTP values are not accepted")
        if PLACEHOLDER_RE.search(r.url):
            add(findings, r, "placeholder-url",
                "%s: endpoint_url carries an unresolved {token} segment" % where,
                "return to researcher/validator to resolve the token or remove "
                "the row through their reviewed workflow")
        # Input-URL fidelity (user rule 2026-12-16): canonical spelling only —
        # an empty path before a query string must be surfaced to the user,
        # never silently rewritten by any skill.
        if r.url:
            _p = urllib.parse.urlsplit(r.url)
            if _p.scheme and _p.netloc and _p.path == "" and _p.query:
                _canon = urllib.parse.urlunsplit(
                    (_p.scheme, _p.netloc, "/", _p.query, _p.fragment))
                add(findings, r, "endpoint-empty-path",
                    "%s: endpoint_url has an empty path before its query string — "
                    "canonical spelling is %r" % (where, _canon),
                    "notify the user to confirm/correct the input URL; both forms "
                    "reach the same endpoint, but the report ships the canonical "
                    "spelling only")
        if DEAD_STATUS_RE.match(r.status):
            if r.name or r.distribution or r.category:
                add(findings, r, "dead-rows-blank",
                    "%s: DEAD/REMOVED row carries attributes" % where,
                    "return to researcher/validator to blank "
                    "name/distribution/category on dead rows")
        else:
            # Blank attribute values on a live/gated row are BLOCKERs: never
            # NA/blank per the identity contract (only DEAD/REMOVED rows carry
            # no attributes). TEMPORARILY DOWN rows KEEP theirs, so the blank
            # check applies to them too.
            blanks = [lbl for lbl, v in (("name", r.name),
                                         ("distribution", r.distribution),
                                         ("category", r.category)) if not v]
            if blanks:
                add(findings, r, "blank-attribute",
                    "%s: live/gated row has blank %s — never blank/NA per "
                    "contract (only DEAD/REMOVED rows carry no attributes)"
                    % (where, "/".join(blanks)),
                    "fill from vendor/registry evidence before shipping")
            if r.distribution and r.distribution not in DISTRIBUTION_VALUES:
                add(findings, r, "distribution-vocab",
                    "%s: distribution %r is invented" % (where, r.distribution),
                    "Official or Community only")
            if r.category and r.category not in CATEGORY_VALUES:
                add(findings, r, "category-vocab",
                    "%s: category %r is invented" % (where, r.category),
                    "use the 4-value taxonomy")
            if "unofficial" in r.name.lower():
                add(findings, r, "name-unofficial",
                    "%s: '(Unofficial)' must never appear in the name" % where,
                    "mark Community in distribution instead")
            if "'" in r.name or "’" in r.name:
                add(findings, r, "name-apostrophe",
                    "%s: name %r contains an apostrophe — disallowed" % (where, r.name),
                    "use the vendor's apostrophe-free rendering or drop the "
                    "possessive (Codys Data Hub MCP)")
            if r.name:
                non_ascii = sorted({c for c in r.name if ord(c) > 127})
                if non_ascii:
                    add(findings, r, "name-language",
                        "%s: non-ASCII characters %s in name" % (where,
                        " ".join(repr(c) for c in non_ascii[:8])),
                        "translate/romanize and fold accented Latin to ASCII")
                elif not NAME_ALLOWED_RE.match(r.name) or PAREN_NEST_RE.search(r.name):
                    bad = sorted({c for c in name_base(r.name)
                                  if not re.match(r"[A-Za-z0-9 &.,\-()/_+!:@#*]", c)})
                    add(findings, r, "name-special-char",
                        "%s: name uses characters outside the allowed set%s" %
                        (where, " (%s)" % " ".join(repr(c) for c in bad) if bad else ""),
                        "allowed: - . , & ( ) / + ! : @ _ # * (comma only when the "
                        "source title carries it) — apostrophes are not "
                        "(user rule 2026-12-10)")
                fh = foreign_hits(r.name)
                if fh:
                    add(findings, r, "name-language",
                        "%s: foreign-language token(s) %s — translate descriptors, "
                        "keep brands/acronyms" % (where, ", ".join(fh)),
                        "English-only final names (trap 47)")
                if TOOLCOUNT_RE.search(r.name):
                    add(findings, r, "name-toolcount",
                        "%s: tool-count/pack-size annotation in name" % where,
                        "strip it — counts describe the endpoint, not the product")
                if DESCRIPTION_LEAK_RE.search(r.name):
                    add(findings, r, "name-description-leak",
                        "%s: harness clause in name" % where,
                        "remove the ', X discarded' clause (trap 50)")
                base = name_base(r.name)
                # Conditional special characters: allowed ONLY with genuine
                # vendor-page evidence. Flag for verification, never strip.
                special = sorted(CONDITIONAL_CHARS & set(base))
                if special and r.url not in _vendor_verified:
                    add(findings, r, "name-vendor-verify",
                        "%s: name carries special character(s) %s — allowed only "
                        "if the vendor page shows them verbatim in the product "
                        "name" % (where, " ".join(special)),
                        "fetch the vendor page / endpoint-mapped registry; if "
                        "verbatim, record the URL in --vendor-verified; otherwise "
                        "send the evidence back to researcher/validator for correction")
                bad_suffix_spacing = (r.raw_name != r.raw_name.strip() or
                                      bool(re.search(r"[ \t]{2,}MCP$", r.raw_name)))
                if base and bad_suffix_spacing:
                    add(findings, r, "name-suffix",
                        "%s: name %r has leading/trailing whitespace or multiple "
                        "spaces before MCP" % (where, r.raw_name),
                        "return to researcher/validator for exactly one space before "
                        "MCP and no surrounding whitespace; QA preserves raw output")
                elif base and not SUFFIX_EXCEPTION_RE.search(r.name) \
                        and not r.name.rstrip().endswith(" MCP"):
                    add(findings, r, "name-suffix",
                        "%s: name %r does not end with ' MCP'" % (where, r.name),
                        "return to researcher/validator to append ' MCP' "
                        "(one space, uppercase, last)")
                # Casing authority (2026-12-15, trap 53): a Name's letter case
                # may be read ONLY from a title surface (H1 / JSON-LD name /
                # breadcrumb / HTML title / og:title / nav-card label). Running
                # prose carries sentence casing, not vendor intent, so a name
                # lifted mid-sentence ships as "loadbay MCP" where the catalogue
                # needs "Loadbay MCP". QA has no verdicts sidecar, so it flags
                # lowercase-first for vendor re-confirmation unless the row is
                # listed in --vendor-verified (same escape hatch as
                # name-special-char).
                if base and r.name[:1].islower() and r.url not in _vendor_verified:
                    add(findings, r, "name-case",
                        "%s: name %r starts lowercase — prose/mid-sentence casing "
                        "is never casing evidence, and a lowercase brand must be "
                        "proven from a NON-INITIAL title-surface position or 2+ "
                        "independent title surfaces" % (where, r.name),
                        "re-resolve the case from a title surface (H1 / JSON-LD "
                        "name / breadcrumb / HTML title); if the vendor truly "
                        "spells it lowercase, record the URL in --vendor-verified, "
                        "otherwise return to researcher/validator to capitalize it")
                prefix = gateway_prefix_for(r.url)
                if prefix and r.name:
                    pl = prefix.lower()
                    bare = r.name.strip().lower() in {pl, pl + " mcp"}
                    remainder = ""
                    if r.name.lower().startswith(pl):
                        remainder = re.sub(r"\s+MCP$", "",
                            r.name[len(prefix):].strip(), flags=re.I).strip()
                    if bare or (r.name.lower().startswith(pl) and
                                remainder.lower() in {"", "mcp", "server",
                                                      "tools", "data", "api"}):
                        add(findings, r, "name-prefix",
                            "%s: name is only the registry prefix for a gateway host"
                            % where,
                            "add the underlying publisher/product/capability")
                    elif not r.name.lower().startswith(pl):
                        add(findings, r, "name-prefix",
                            "%s: gateway host requires prefix %r" % (where, prefix),
                            "name it <Registry> <Product> MCP (trap 49)")
            # non-production host in the ACTIVE set (mirrors the researcher's
            # self-audit): sandbox/staging/uat/... must be REMOVED
            # (non-production) unless the vendor lists the host as production.
            if cls in ACTIVE_CLASSES and probe_eligible(r):
                host = urllib.parse.urlsplit(r.url).hostname or ""
                np_t = sorted(set(re.split(r"[.\-_]", host)) & NONPROD_TOKENS)
                if np_t:
                    add(findings, r, "nonprod-host",
                        "%s: non-production host token(s) %s on an ACTIVE row"
                        % (where, "/".join(np_t)),
                        "REMOVED (non-production) unless the vendor page lists "
                        "this host as a production endpoint")
        # Placement applies in both directions and to active/inactive masters.
        file_kind = _file_kind(filename)
        if file_kind == "active" and cls and cls not in ACTIVE_CLASSES:
            add(findings, r, "file-placement",
                "%s: class %s inside an active report/master" % (where, cls),
                "return to researcher/validator for inactive placement review")
        elif file_kind == "inactive" and cls in ACTIVE_CLASSES:
            add(findings, r, "file-placement",
                "%s: active class %s inside an inactive report/master" % (where, cls),
                "return to researcher/validator for active placement review")


def select_probe_rows(rows, findings, sample_n=None, full=False):
    """Deterministic row-based selection: 25% of total rows plus BLOCKERs.

    Only hosted HTTP(S) URLs are eligible. The stable row hash makes separate
    invocations select identical rows without relying on process randomness.
    """
    eligible = [r for r in rows if probe_eligible(r)]
    if full:
        return eligible
    blocker_lines = {f["file_line"] for f in findings
                     if f["severity"] == "BLOCKER"}
    blockers = [r for r in eligible if r.line in blocker_lines]
    blocker_set = {r.line for r in blockers}
    rest = [r for r in eligible if r.line not in blocker_set]
    n = sample_n if sample_n is not None else (len(rows) + 3) // 4

    def stable_key(r):
        raw = "%s\n%s\n%s\n%s" % (r.line, r.url, r.name, r.status)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest(), r.line

    sampled = sorted(rest, key=stable_key)[:min(n, len(rest))]
    return sorted(blockers + sampled, key=lambda r: r.line)


def read_probe(path):
    """Read validator live_probe CSV or the extended final_url variant."""
    if os.path.islink(path):
        raise ValueError("refusing symlink probe input: %s" % path)
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError("probe input exceeds 10 MiB: %s" % path)
    records = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for rec in csv.DictReader(f):
            try:
                line = int(str(rec.get("line") or "0").strip())
            except ValueError:
                line = 0
            records.append({
                "endpoint_url": (rec.get("endpoint_url") or "").strip(),
                "status": (rec.get("live_status") or rec.get("status") or "").strip(),
                "final_url": (rec.get("final_url") or rec.get("canonical_url")
                              or rec.get("redirected_url") or "").strip(),
                "source_file": (rec.get("file") or "").strip(),
                "source_line": line,
            })
    return records


def evidence_for_rows(records, rows, selected, report_path):
    """Map URL and validator file/line evidence back to original report rows.

    live_probe.py writes the final URL after a redirect. Its file/line fields
    therefore take precedence for direct full-report probes. A sample plan is
    recognized by its different filename and its selected-row line position.
    """
    by_url = {}
    for rec in records:
        if rec["endpoint_url"]:
            by_url[rec["endpoint_url"]] = rec
    selected_position = {i + 2: r.line for i, r in enumerate(selected)}
    report_name = os.path.basename(report_path)
    evidence = {}
    for r in selected:
        rec = None
        for candidate in records:
            if not candidate["source_line"]:
                continue
            if candidate["source_file"] == report_name and \
                    candidate["source_line"] == r.line:
                rec = candidate
                break
            if candidate["source_file"] and candidate["source_file"] != report_name and \
                    selected_position.get(candidate["source_line"]) == r.line:
                rec = candidate
                break
        if rec is None:
            rec = by_url.get(r.url)
        if rec is not None:
            ev = dict(rec)
            if not ev["final_url"] and ev["endpoint_url"] and \
                    ev["endpoint_url"] != r.url and ev["source_line"]:
                ev["final_url"] = ev["endpoint_url"]
            evidence[r.line] = ev
    return evidence


def fold_probe(rows, findings, probed, selected=None):
    """Fold recognized live evidence into exactly the selected rows.

    Missing/blank/unrecognized evidence is a BLOCKER coverage failure. REMOVED
    is a policy state, so any recognized live response is not a mismatch.
    Transient and inactive-to-active differences are MAJOR leads; confirmed
    DEAD and other class conflicts remain BLOCKERs.
    """
    selected = list(rows) if selected is None else list(selected)
    resolved = {}
    valid_lines = set()
    for r in selected:
        ev = probed.get(r.line) if r.line in probed else probed.get(r.url)
        if ev is None:
            add(findings, r, "probe-missing",
                "line %d: selected row has no live-probe evidence" % r.line,
                "generate --sample-plan, probe that selected report, and rerun")
            continue
        live = (ev.get("status") or "").strip()
        if not LIVE_STATUS_RE.fullmatch(live):
            add(findings, r, "probe-invalid",
                "line %d: selected row has blank/unrecognized live_status %r" %
                (r.line, live),
                "supply a validator live_probe result with a recognized class")
            continue
        valid_lines.add(r.line)
        live_cls = live.split("(")[0].strip().upper()
        report_cls = r.status.split("(")[0].strip().upper()
        if report_cls != "REMOVED" and live_cls != report_cls:
            lead = live_cls in TRANSIENT_CLASSES or (
                report_cls in INACTIVE_CLASSES and live_cls in ACTIVE_CLASSES)
            add(findings, r, "probe-mismatch",
                "line %d: live re-probe class %r conflicts with report "
                "(report: %r)%s" % (r.line, live, r.status,
                " — MAJOR lead requiring manual confirmation" if lead else ""),
                "send the evidence to researcher/validator; transient and "
                "inactive-to-active leads need manual confirmation, while a "
                "retried DEAD or other confirmed conflict is a BLOCKER",
                severity="MAJOR" if lead else "BLOCKER")
        final = (ev.get("final_url") or "").strip()
        if final and final != r.url:
            add(findings, r, "endpoint-redirect",
                "line %d: endpoint_url redirects to %r — canonical-target candidate" %
                (r.line, final),
                "return redirect evidence to researcher/validator for canonical "
                "URL review and duplicate re-checking; QA never rewrites rows")
        resolved.setdefault(final or r.url, []).append(r)
    for target, group in resolved.items():
        originals = {g.url for g in group}
        if len(originals) > 1:
            for r in group:
                add(findings, r, "dup-resolved-url",
                    "line %d: after redirect resolution, %r is shared by "
                    "distinct report URLs %s" % (r.line, target,
                    ", ".join(sorted(originals))),
                    "return both candidates to researcher/validator for an "
                    "evidence-based keep/drop decision; QA never merges rows")
    return valid_lines


def run_root(path):
    """Return the researcher runN root for raw, validation, or QA artifacts."""
    absolute = os.path.abspath(path)
    parent = os.path.dirname(absolute)
    leaf = os.path.basename(parent).lower()
    if re.fullmatch(r"run\d+", leaf):
        return parent
    if leaf in {"validation", "qa"}:
        grandparent = os.path.dirname(parent)
        if re.fullmatch(r"run\d+", os.path.basename(grandparent).lower()):
            return grandparent
    return None


def output_dir(path):
    """One QA destination per run; standalone files retain legacy placement."""
    root = run_root(path)
    return os.path.join(root, "qa") if root else \
        (os.path.dirname(os.path.abspath(path)) or ".")


def out_stem(path):
    """Output base name: strip final/legacy suffixes so re-auditing overwrites
    the same canonical artifacts instead of double-suffixing."""
    stem = re.sub(r"\.csv$", "", os.path.basename(path), flags=re.I)
    stem = re.sub(r"(_qa_final|_qa_annotated|_qa_findings|_final_validated)$", "", stem)
    return os.path.join(output_dir(path), stem)


def write_final(path, rows, findings, probed_lines, sampled_note):
    stem = out_stem(path)
    per_line = {}
    for f in findings:
        per_line.setdefault(f["file_line"], []).append(f)
    out = stem + "_qa_final.csv"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(safe_row((["S.No"] if rows.has_sno else []) +
                            ["qa_comment"] + BATCH_HEADER))
        for r in rows:
            fs = per_line.get(r.line, [])
            codes = sorted({x["check"] for x in fs})
            if not codes:
                comment = "PASS — all mechanical checks clean"
                if r.line in probed_lines:
                    comment += "; live probe OK"
                elif sampled_note:
                    comment += "; not live-probed%s" % sampled_note
            elif any(x["severity"] == "BLOCKER" for x in fs):
                comment = "FAIL — " + "; ".join(codes)
            else:
                comment = "WARN — " + "; ".join(codes)
            values = ([r.raw_s_no] if rows.has_sno else []) + [
                comment, r.raw_status, r.raw_url, r.raw_name,
                r.raw_distribution, r.raw_category]
            w.writerow(safe_row(values))
    return out


def write_findings(path, findings):
    stem = out_stem(path)
    out = stem + "_qa_findings.csv"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["severity", "s_no", "file_line",
            "endpoint_url", "name", "check", "trap", "kind", "finding",
            "suggested_fix", "evidence"])
        w.writeheader()
        for x in sorted(findings, key=lambda x: (x["file_line"], x["check"])):
            w.writerow({k: sanitize(v) for k, v in x.items()})
    return out


def write_sample_plan(report_path, rows, selected, output):
    """Write a live_probe-compatible selected report with fresh 1..N serials."""
    if os.path.abspath(output) == os.path.abspath(report_path):
        raise ValueError("sample plan must not overwrite the audited report")
    if os.path.islink(output):
        raise ValueError("refusing symlink sample-plan output: %s" % output)
    with open(output, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["S.No"] + BATCH_HEADER)
        for i, r in enumerate(selected, 1):
            w.writerow(safe_row([i, r.raw_status, r.raw_url, r.raw_name,
                                 r.raw_distribution, r.raw_category]))
    return output


def _without_final_suffix(name):
    low = name.lower()
    if low.endswith("_final_validated.csv"):
        return name[:-len("_final_validated.csv")] + ".csv"
    return name


def _is_run_master(name):
    return bool(re.fullmatch(r"run\d+_master(?:_inactive)?\.csv",
                             _without_final_suffix(name).lower()))


def discover_files(target):
    """Recursively select final handoffs and run masters, never derived batches."""
    if os.path.isfile(target):
        return [target]
    if not os.path.isdir(target):
        raise ValueError("not found: %s" % target)
    aux_exact = {"live.csv", "all_rows.csv", "agent_findings.csv",
                 "vendor_verified.csv", "resolutions.csv", "plan.csv",
                 "selected.csv", "probe.csv", "judgment.csv"}
    files = []
    for directory, dirnames, filenames in os.walk(target):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        names = sorted(fn for fn in filenames if fn.lower().endswith(".csv"))
        final_names = {fn for fn in names
                       if fn.lower().endswith("_final_validated.csv")}
        preferred_raw = {_without_final_suffix(fn).lower() for fn in final_names}
        candidates = []
        for fn in names:
            low = fn.lower()
            if low.endswith("_review_needed.csv") or "_qa_" in low or \
                    low in aux_exact or low in preferred_raw:
                continue
            if low.endswith(("_sample_plan.csv", "_probe.csv", "_live.csv",
                             "_status_fixes.csv", "_name_fixes.csv")):
                continue
            candidates.append(fn)
        # In a researcher runN directory, the master pair is authoritative;
        # derived batches may overlap partially and must not create false pairs.
        if any(_is_run_master(fn) for fn in candidates):
            candidates = [fn for fn in candidates
                          if not _without_final_suffix(fn).lower().startswith("batch")]
        files.extend(os.path.join(directory, fn) for fn in candidates)

    # A validator handoff in runN/validation/ supersedes the raw active master
    # in runN/. Keep the raw inactive companion, but never audit the same active
    # endpoints once from the raw master and again from the final handoff.
    validated_active = {
        run_root(path) for path in files
        if run_root(path) and
        os.path.basename(path).lower().endswith("_master_final_validated.csv") and
        os.path.basename(os.path.dirname(path)).lower() == "validation"
    }
    files = [
        path for path in files
        if not (run_root(path) in validated_active and
                os.path.dirname(os.path.abspath(path)) == run_root(path) and
                re.fullmatch(r"run\d+_master\.csv", os.path.basename(path).lower()))
    ]
    if not files:
        raise ValueError("no eligible report CSVs in directory: %s" % target)
    return sorted(files)


def _file_kind(path):
    base = os.path.basename(path).lower()
    if "inactive" in base:
        return "inactive"
    if "active" in base or base.endswith("_final_validated.csv"):
        return "active"
    if base.endswith("_master.csv") or base.endswith("_master_final_validated.csv"):
        return "active"
    return None


def check_cross_file(audits):
    """Add cross-file findings, excluding legitimate batch/master repetition."""
    for i, left in enumerate(audits):
        for right in audits[i + 1:]:
            lp, rp = left["path"], right["path"]
            # Different runN folders are historical re-probes, not active/
            # inactive companions. A final active handoff in runN/validation/
            # still belongs with the raw inactive master in runN/.
            left_scope = run_root(lp) or os.path.dirname(os.path.abspath(lp))
            right_scope = run_root(rp) or os.path.dirname(os.path.abspath(rp))
            if left_scope != right_scope:
                continue
            lk, rk = _file_kind(lp), _file_kind(rp)
            left_by_url = {}
            right_by_url = {}
            for r in left["rows"]:
                if r.url:
                    left_by_url.setdefault(r.url, []).append(r)
            for r in right["rows"]:
                if r.url:
                    right_by_url.setdefault(r.url, []).append(r)
            common = set(left_by_url) & set(right_by_url)
            if lk and rk and lk != rk:
                for url in sorted(common):
                    for audit, group, other in (
                            (left, left_by_url[url], rp),
                            (right, right_by_url[url], lp)):
                        for r in group:
                            add(audit["findings"], r, "cross-file-drift",
                                "line %d: endpoint_url also appears in active/inactive "
                                "companion %s" % (r.line, os.path.basename(other)),
                                "return the drift pair to researcher/validator for "
                                "placement review; QA never moves rows")
            # Active/inactive overlap is drift, not a second duplicate finding.
            if lk and rk and lk != rk:
                common = set()
            # A run master intentionally repeats its batch rows. Other exact or
            # same-name collisions across files are independent report defects.
            if "master" in os.path.basename(lp).lower() or \
                    "master" in os.path.basename(rp).lower():
                continue
            for url in sorted(common):
                for audit, group, other in ((left, left_by_url[url], rp),
                                            (right, right_by_url[url], lp)):
                    for r in group:
                        add(audit["findings"], r, "cross-file-dup-url",
                            "line %d: endpoint_url duplicated in %s" %
                            (r.line, os.path.basename(other)),
                            "return the cross-file duplicate to researcher/validator")
            right_by_name = {}
            for r in right["rows"]:
                if r.name:
                    right_by_name.setdefault(r.name.lower(), []).append(r)
            for r in left["rows"]:
                for other in right_by_name.get(r.name.lower(), []):
                    if not r.name or r.url == other.url:
                        continue
                    alias = same_server_role_alias(r.url, other.url)
                    check = "cross-file-role-alias" if alias else "cross-file-dup-name"
                    message = "line %d: name %r also appears at %s in %s" % (
                        r.line, r.name, other.url, os.path.basename(rp))
                    fix = "send the cross-file pair to researcher/validator; " \
                          "distinct same-name products require a user decision"
                    add(left["findings"], r, check, message, fix)
                    add(right["findings"], other, check,
                        "line %d: name %r also appears at %s in %s" % (
                            other.line, other.name, r.url, os.path.basename(lp)), fix)


def _nonnegative_int(value):
    try:
        parsed = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be an integer")
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return parsed


def _parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("target", nargs="?", help="identity report CSV or directory")
    p.add_argument("--probe", help="validator live_probe.py CSV")
    p.add_argument("--sample", type=_nonnegative_int,
                   help="number of non-BLOCKER rows to sample")
    p.add_argument("--full", action="store_true", help="select every eligible row")
    p.add_argument("--sample-plan", metavar="OUT.csv",
                   help="write the deterministic selected report for live_probe.py")
    p.add_argument("--vendor-verified", metavar="EVIDENCE")
    p.add_argument("--merge-judgment", metavar="FINDINGS.csv")
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--schema", action="store_true")
    p.add_argument("--version", action="version", version=__version__)
    return p


def _load_vendor_verified(path):
    _vendor_verified.clear()
    if not path:
        return
    if os.path.islink(path) or os.path.getsize(path) > MAX_BYTES:
        raise ValueError("vendor evidence is a symlink or exceeds 10 MiB")
    if path.lower().endswith(".json"):
        with open(path, encoding="utf-8-sig") as f:
            entries = json.load(f)
        if not isinstance(entries, list):
            raise ValueError("vendor-verified JSON must be a list")
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError("vendor-verified entries must be objects")
            u = (entry.get("endpoint_url") or "").strip()
            page = (entry.get("vendor_page") or "").strip()
            if u and page:
                _vendor_verified.add(u)
            elif u:
                raise ValueError("vendor-verified entry for %s lacks vendor_page" % u)
    else:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                u = line.strip().strip(",").split(",")[0].strip()
                if u.startswith("http"):
                    _vendor_verified.add(u)


def _merge_judgment(path, findings):
    if os.path.islink(path) or os.path.getsize(path) > MAX_BYTES:
        raise ValueError("judgment input is a symlink or exceeds 10 MiB")
    existing = {(str(x["file_line"]), x["check"], x["endpoint_url"])
                for x in findings}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for rec in csv.DictReader(f):
            key = (str(rec.get("file_line") or ""), rec.get("check") or "",
                   rec.get("endpoint_url") or "")
            if key in existing:
                continue
            existing.add(key)
            try:
                file_line = int(str(rec.get("file_line") or "0").strip())
            except ValueError:
                file_line = 0
            severity = (rec.get("severity") or "MAJOR").upper()
            if severity not in {"BLOCKER", "MAJOR", "MINOR"}:
                raise ValueError("invalid judgment severity: %s" % severity)
            findings.append({
                "severity": severity, "s_no": rec.get("s_no") or "",
                "file_line": file_line,
                "endpoint_url": rec.get("endpoint_url") or "",
                "name": rec.get("name") or "",
                "check": rec.get("check") or "judgment",
                "trap": rec.get("trap") or "agent", "kind": "judgment",
                "finding": rec.get("finding") or "",
                "suggested_fix": rec.get("suggested_fix") or "",
                "evidence": rec.get("evidence") or "",
            })


def _run_audit(args):
    files = discover_files(args.target)
    for path in files:
        root = run_root(path)
        if root and os.path.dirname(os.path.abspath(path)) == root and \
                re.fullmatch(r"batch\d+_(?:active|inactive)\.csv",
                             os.path.basename(path).lower()):
            raise ValueError(
                "batch files are researcher-only; pass the runN folder or its "
                "runN_master.csv so QA does not create per-batch deliverables: %s" % path)
    audits = []
    for path in files:
        findings = []
        rows = check_file(path, findings)
        qa_rows(rows, findings, path, None)
        audits.append({"path": path, "rows": rows, "findings": findings})
    check_cross_file(audits)

    if args.sample_plan:
        if len(audits) != 1:
            raise ValueError("--sample-plan requires one report file")
        audit = audits[0]
        selected = select_probe_rows(audit["rows"], audit["findings"],
                                     args.sample, args.full)
        write_sample_plan(audit["path"], audit["rows"], selected, args.sample_plan)
        print("SAMPLE PLAN: %d selected row(s) -> %s" %
              (len(selected), args.sample_plan))
        return 0

    _load_vendor_verified(args.vendor_verified)
    # Vendor evidence changes mechanical name findings, so re-run after loading.
    if args.vendor_verified:
        for audit in audits:
            audit["findings"] = []
            audit["rows"] = check_file(audit["path"], audit["findings"])
            qa_rows(audit["rows"], audit["findings"], audit["path"], None)
        check_cross_file(audits)

    probe_records = read_probe(args.probe) if args.probe else None
    total = {"BLOCKER": 0, "MAJOR": 0, "MINOR": 0}
    overall = "PASS"
    for audit in audits:
        path, rows, findings = audit["path"], audit["rows"], audit["findings"]
        selected, valid_lines = [], set()
        file_note = ""
        if probe_records is not None:
            selected = select_probe_rows(rows, findings, args.sample, args.full)
            evidence = evidence_for_rows(probe_records, rows, selected, path)
            valid_lines = fold_probe(rows, findings, evidence, selected)
            if not args.full:
                file_note = " (sampled 25%)" if args.sample is None else " (sampled)"
        if args.merge_judgment:
            _merge_judgment(args.merge_judgment, findings)
        final_path = write_final(path, rows, findings, valid_lines, file_note)
        fnd = write_findings(path, findings)
        nb = sum(1 for x in findings if x["severity"] == "BLOCKER")
        nm = sum(1 for x in findings if x["severity"] == "MAJOR")
        nn = sum(1 for x in findings if x["severity"] == "MINOR")
        for key, value in (("BLOCKER", nb), ("MAJOR", nm), ("MINOR", nn)):
            total[key] += value
        if nb:
            overall = "FAIL"
        file_overall = "FAIL" if nb else ("WARN" if nm else "PASS")
        scope = ("mechanical-only" if probe_records is None else
                 ("full-live" if args.full else "sampled-live"))
        result = ("BLOCKER" if nb else "OPEN-MAJOR" if nm else
                  "PASS-MECHANICAL-ONLY" if probe_records is None else
                  "PASS-FULL-LIVE" if args.full else "PASS-SAMPLED-LIVE")
        print("%s: %d rows, %d BLOCKER / %d MAJOR / %d MINOR -> %s (%s), %s" %
              (os.path.basename(path), len(rows), nb, nm, nn,
               file_overall, result, final_path))
        summary = {
            "input": os.path.basename(path), "rows": len(rows),
            "selected": len(selected), "probed": len(valid_lines),
            "probe_coverage_pct": (round(100.0 * len(valid_lines) / len(selected), 2)
                                   if selected else None),
            "probe_report_coverage_pct": (round(100.0 * len(valid_lines) / len(rows), 2)
                                          if rows and probe_records is not None else None),
            "sampled": probe_records is not None and not args.full,
            "sample_pct": (25 if args.sample is None else None)
                          if probe_records is not None and not args.full else None,
            "audit_scope": scope, "result": result,
            "findings": {"BLOCKER": nb, "MAJOR": nm, "MINOR": nn},
            "by_check": {c: sum(1 for x in findings if x["check"] == c)
                         for c in sorted({x["check"] for x in findings})},
            "kinds": {"mechanical": sum(1 for x in findings
                                        if x["kind"] == "mechanical"),
                      "judgment": sum(1 for x in findings
                                      if x["kind"] == "judgment")},
            "enforced_traps": sorted(set(ENFORCED_TRAPS.values())),
            "selftest": SELFTEST_LABEL,
            "overall": file_overall, "qa_skill_version": __version__,
        }
        summary_name = ("qa_summary.json" if len(files) == 1 and not run_root(path)
                        else os.path.basename(out_stem(path)) + "_qa_summary.json")
        os.makedirs(output_dir(path), exist_ok=True)
        with open(os.path.join(output_dir(path), summary_name),
                  "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
        print("findings: %s" % fnd)
    print("OVERALL: %s (%d BLOCKER / %d MAJOR / %d MINOR)" %
          (overall, total["BLOCKER"], total["MAJOR"], total["MINOR"]))
    return 1 if overall == "FAIL" else 0


def main(argv):
    parser = _parser()
    args = parser.parse_args(argv)
    if args.schema:
        print("S.No,endpoint_status,endpoint_url,name,distribution,category")
        return 0
    if args.selftest:
        return selftest(argv)
    if not args.target:
        parser.error("a report CSV or directory is required")
    if args.full and args.sample is not None:
        parser.error("--full and --sample are mutually exclusive")
    if (args.sample is not None or args.full) and not (args.probe or args.sample_plan):
        parser.error("--sample/--full require --probe or --sample-plan")
    if args.sample_plan and (args.probe or args.merge_judgment or args.vendor_verified):
        parser.error("--sample-plan is a planning mode, not a fold-in mode")
    selftest_rc = selftest([])
    if selftest_rc:
        print("real audit stopped because selftest failed", file=sys.stderr)
        return selftest_rc
    try:
        return _run_audit(args)
    except (OSError, ValueError, csv.Error) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2


def selftest(argv):
    """Exact seeded line/severity checks; any missed or extra seed is a failure."""
    global SELFTEST_LABEL
    _vendor_verified.clear()
    base = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "fixtures")
    with open(os.path.join(base, "expected_findings.json"), encoding="utf-8-sig") as f:
        expected = json.load(f)
    problems = []
    for fixture, want in expected.items():
        findings = []
        rows = check_file(os.path.join(base, fixture), findings)
        qa_rows(rows, findings, fixture, None)
        got = {(x["check"], x["severity"], x["file_line"]) for x in findings}
        wanted = set()
        for seed in want:
            for line in seed["file_lines"]:
                wanted.add((seed["check"], seed["severity"], line))
        for missing in sorted(wanted - got):
            problems.append("%s: missing exact seed %r" % (fixture, missing))
        for extra in sorted(got - wanted):
            problems.append("%s: unexpected finding %r" % (fixture, extra))

    rows = check_file(os.path.join(base, "clean_report.csv"), [])
    selected = rows[:1]
    url = selected[0].url
    fp = []
    fold_probe(rows, fp, {url: {"status": "OPEN"}}, selected)
    if fp:
        problems.append("probe fold-in: matching live class produced findings")
    fp = []
    fold_probe(rows, fp, {url: {"status": "DEAD"}}, selected)
    if not any(x["check"] == "probe-mismatch" and x["severity"] == "BLOCKER"
               for x in fp):
        problems.append("probe fold-in: confirmed DEAD conflict was not BLOCKER")
    fp = []
    fold_probe(rows, fp, {url: {"status": "TEMPORARILY DOWN"}}, selected)
    if not any(x["check"] == "probe-mismatch" and x["severity"] == "MAJOR"
               for x in fp):
        problems.append("probe fold-in: transient conflict was not a MAJOR lead")
    fp = []
    fold_probe(rows, fp, {url: {"status": ""}}, selected)
    if not any(x["check"] == "probe-invalid" and x["severity"] == "BLOCKER"
               for x in fp):
        problems.append("probe fold-in: blank evidence was not rejected")
    removed = Rows()
    removed.has_sno = True
    removed.append(Row(2, "1", {"endpoint_status": "REMOVED (non-production: test)",
        "endpoint_url": url, "name": "", "distribution": "", "category": ""}))
    fp = []
    fold_probe(removed, fp, {url: {"status": "OPEN"}}, removed)
    if any(x["check"] == "probe-mismatch" for x in fp):
        problems.append("probe fold-in: REMOVED policy row produced a mismatch")
    if problems:
        SELFTEST_LABEL = "FAIL"
        print("SELFTEST FAIL — the QA layer itself is broken:")
        for problem in problems:
            print("  " + problem)
        return 1
    total = sum(len(v) for v in expected.values())
    SELFTEST_LABEL = "PASS (%d/%d exact seeded checks across %d fixtures)" % (
        total, total, len(expected))
    print("SELFTEST " + SELFTEST_LABEL)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
