#!/usr/bin/env python3
"""
mcp-endpoint-identity-qa — Phase 3 deterministic QA engine.

Second-line audit of the frozen 5-column identity report
(endpoint_status, endpoint_url, name, distribution, category; optional
leading S.No). NO network calls. Same input => same output.

It re-derives every mechanical check from the raw CSV — it never reads the
validator's verdicts. Findings are trap-cited and labeled `mechanical`.
Judgment checks (name re-resolution, official-vs-public duplicate calls,
live activity) belong to the agent (Phase 4); a `--probe live.csv` file
(endpoint_url,live_status) folds live evidence into the annotation.

Artifacts written beside the input:
  <stem>_qa_annotated.csv  — input rows + qa_comment column BEFORE
                             endpoint_status
  <stem>_qa_findings.csv   — one row per finding
  qa_summary.json          — machine-readable pass/fail + coverage

Usage:
  qa_check.py <report.csv> [--probe live.csv] [--sample N]
                           [--vendor-verified evidence.json|urls.txt]
                           [--merge-judgment agent_findings.csv]
  qa_check.py --selftest              # run the seeded-defect fixtures
  qa_check.py --schema                # print the expected schema

Input may be the plain 5-column report OR its own _qa_annotated output
(the qa_comment column is detected and stripped, so a final annotated
report can be re-audited directly).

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

__version__ = "1.3.0"

import csv
import json
import os
import random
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

# Allowed name characters (user rule 2026-12-10): ASCII letters, digits,
# space, and - . & ( ) / + ! : @ _ # *.
#   - . & ( )           -> always allowed, no verification needed
#   / + ! : @ _ # *     -> CONDITIONAL: allowed ONLY when the vendor page
#                          genuinely shows the character in the product name
#                          (C++, Yahoo!, 07:00, text/html). Without that
#                          vendor evidence the row is flagged
#                          name-vendor-verify (MAJOR) — never auto-accepted,
#                          never auto-normalized.
# Apostrophes, non-ASCII -> hard defects.
# Comma: permitted when the resolved source title carries it (same contract
# as render_batch.py / validate.py — user rule: nothing is default in a Name;
# the source title is the authority, the allowlist only filters it).
NAME_ALLOWED_RE = re.compile(r"^[A-Za-z0-9 &.,\-()/_+!:@#*]*$")
CONDITIONAL_CHARS = set("/+!:@#*_")
# endpoint_urls whose special-character names are CONFIRMED on the vendor
# page (agent Phase 4 evidence), loaded via --vendor-verified.
_vendor_verified = set()
PAREN_NEST_RE = re.compile(r"\([^()]*\(")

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
    ("doc2mcp", "Doc2mcp"),
)

# Trap numbers behind each check — cross-referenced with the researcher's
# rules file; a rule the QA layer does not enforce must be surfaced.
ENFORCED_TRAPS = {
    "dup-endpoint-url": "trap-40s", "dup-name-endpoint": "trap-40s",
    "dup-name": "trap-47-era", "name-apostrophe": "branch-rule",
    "name-special-char": "trap-34", "name-language": "trap-47",
    "name-toolcount": "trap-48", "name-prefix": "trap-49+52",
    "name-description-leak": "trap-50",
    "name-vendor-verify": "vendor-verbatim",
    "endpoint-redirect": "canonical-url",
    "dup-resolved-url": "trap-40s",
}

SEVERITY = {
    "dup-endpoint-url": "BLOCKER", "dup-name-endpoint": "BLOCKER",
    "dup-name": "BLOCKER", "name-apostrophe": "BLOCKER",
    "name-special-char": "BLOCKER", "name-language": "BLOCKER",
    "status-vocabulary": "BLOCKER", "dead-rows-blank": "BLOCKER",
    "placeholder-url": "BLOCKER",
    "name-suffix": "MAJOR", "name-unofficial": "MAJOR",
    "name-toolcount": "MAJOR", "name-description-leak": "MAJOR",
    "name-prefix": "MAJOR", "file-placement": "MAJOR",
    "name-vendor-verify": "MAJOR",
    "endpoint-redirect": "MAJOR", "dup-resolved-url": "BLOCKER",
    "distribution-vocab": "MAJOR", "category-vocab": "MAJOR",
    "probe-mismatch": "BLOCKER",
}

HANDOFF_SUFFIXES = ("_final_validated.csv", "_review_needed.csv")


def sanitize(v):
    s = str(v or "")
    if s[:1] in _FORMULA_LEAD:
        s = "'" + s
    return s.replace("\r", " ").replace("\n", " ")


def gateway_prefix_for(url):
    host = (urllib.parse.urlsplit((url or "").strip()).hostname or "").lower()
    for needle, prefix in GATEWAY_PREFIXES:
        if needle in host:
            return prefix
    return None


def name_base(name):
    return re.sub(r"\s+MCP$", "", (name or "").strip(), flags=re.I).strip()


class Row(object):
    def __init__(self, line, s_no, rec):
        self.line = line          # file line (header = line 1), NOT S.No
        self.s_no = s_no
        self.status = (rec.get("endpoint_status") or "").strip()
        self.url = (rec.get("endpoint_url") or "").strip()
        self.name = (rec.get("name") or "").strip()
        self.distribution = (rec.get("distribution") or "").strip()
        self.category = (rec.get("category") or "").strip()


def check_file(path, findings):
    if os.path.islink(path):
        raise SystemExit("refusing symlink input: %s" % path)
    if os.path.getsize(path) > MAX_BYTES:
        raise SystemExit("input exceeds 10 MiB: %s" % path)
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        has_sno = header and header[0].strip().lower() in {"s.no", "s_no", "sno"}
        cols = header[1:] if has_sno else header
        # Idempotency: accept our own annotated output (qa_comment column).
        if cols and cols[0].strip().lower() == "qa_comment":
            cols = cols[1:]
        rest = [h.strip().lower() for h in cols]
        if rest != BATCH_HEADER:
            findings.append(dict(severity="BLOCKER", s_no="", file_line=1,
                endpoint_url="", name="", check="header-contract", trap="contract",
                kind="mechanical",
                finding="header is %r — expected %s%s" % (
                    ",".join(header), "S.No," if has_sno else "", ",".join(BATCH_HEADER)),
                suggested_fix="re-render the batch with the frozen 5-column contract",
                evidence="qa_check.py"))
            return []
        rows = []
        for i, rec in enumerate(reader):
            rows.append(Row(i + 2,
                            rec.get(header[0]) if has_sno else str(i + 1), rec))
        return rows


def add(findings, row, check, finding, fix):
    findings.append(dict(severity=SEVERITY[check], s_no=row.s_no,
        file_line=row.line, endpoint_url=sanitize(row.url),
        name=sanitize(row.name), check=check,
        trap=ENFORCED_TRAPS.get(check, "contract"), kind="mechanical",
        finding=finding, suggested_fix=fix, evidence="qa_check.py"))


def qa_rows(rows, findings, filename, probe):
    """All per-row and cross-row mechanical checks."""
    by_url, by_name = {}, {}
    for r in rows:
        if r.url:
            by_url.setdefault(r.url, []).append(r)
        if r.name:
            by_name.setdefault(r.name.lower(), []).append(r)

    for group in by_url.values():
        if len(group) > 1:
            others = ", ".join(str(x.line) for x in group[1:])
            for r in group:
                add(findings, r, "dup-endpoint-url",
                    "endpoint_url appears on lines %s — one endpoint = one row" %
                    ", ".join(str(x.line) for x in group),
                    "keep one canonical row, move the alias to review with "
                    "kept_endpoint_url")
    for group in by_name.values():
        if len(group) > 1 and len({g.url for g in group}) > 1:
            for r in group:
                add(findings, r, "dup-name",
                    "name %r appears with different endpoints (lines %s) — names "
                    "are unique per report" % (r.name,
                    ", ".join(str(x.line) for x in group)),
                    "consolidate one product or disambiguate distinct products; "
                    "an OPEN public copy vs official auth-gated copy of the SAME "
                    "product is a keep/drop decision, never both")

    for r in rows:
        where = "line %d" % r.line
        if r.status and not STATUS_RE.match(r.status):
            add(findings, r, "status-vocabulary",
                "%s: status %r is blank/free-prose/out-of-vocabulary" % (where, r.status),
                "use the frozen 8-class vocabulary, optionally CLASS (short reason)")
        if PLACEHOLDER_RE.search(r.url):
            add(findings, r, "placeholder-url",
                "%s: endpoint_url carries an unresolved {token} segment" % where,
                "drop the row or resolve the token before shipping")
        if DEAD_STATUS_RE.match(r.status):
            if r.name or r.distribution or r.category:
                add(findings, r, "dead-rows-blank",
                    "%s: DEAD/REMOVED row carries attributes" % where,
                    "blank name/distribution/category on dead rows")
        else:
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
                fh = sorted({m.group(1).lower() for m in FOREIGN_TOKEN_RE.finditer(r.name)})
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
                        "verbatim, record the URL in --vendor-verified; if the "
                        "character is decoration, normalize the name")
                if base and not SUFFIX_EXCEPTION_RE.search(r.name) \
                        and not r.name.rstrip().endswith(" MCP"):
                    add(findings, r, "name-suffix",
                        "%s: name %r does not end with ' MCP'" % (where, r.name),
                        "append ' MCP' (one space, uppercase, last)")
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
            # active-file placement
            cls = r.status.split("(")[0].strip().upper()
            base = os.path.basename(filename).lower()
            is_active_file = "active" in base and "inactive" not in base
            if is_active_file and cls and cls not in ACTIVE_CLASSES:
                add(findings, r, "file-placement",
                    "%s: class %s inside an *active* file" % (where, cls),
                    "move the row to the inactive companion")


def fold_probe(rows, findings, probed):
    """Second pass: fold live-probe evidence in for the chosen rows only.

    probed: url -> {"status": live_class, "final_url": optional redirect
    target}. Adds probe-mismatch (class conflict), endpoint-redirect
    (canonical URL differs), and dup-resolved-url (two distinct report URLs
    resolve to the same canonical endpoint).
    """
    resolved = {}
    for r in rows:
        if r.url not in probed:
            continue
        ev = probed[r.url]
        live = (ev.get("status") or "").strip()
        live_cls = live.split("(")[0].strip().upper()
        report_cls = r.status.split("(")[0].strip().upper()
        if live_cls and live_cls != "OK" and live_cls != report_cls:
            add(findings, r, "probe-mismatch",
                "line %d: live re-probe class %r conflicts with report "
                "(report: %r)" % (r.line, live, r.status),
                "re-probe by hand with longer timeout before rewriting the "
                "status — a mismatch is a lead, never a verdict")
        final = (ev.get("final_url") or "").strip()
        if final and final != r.url:
            add(findings, r, "endpoint-redirect",
                "line %d: endpoint_url redirects to %r — report the canonical "
                "target" % (r.line, final),
                "update endpoint_url to the redirect target and re-check "
                "duplicates against existing rows")
        resolved.setdefault(final or r.url, []).append(r)
    for target, group in resolved.items():
        originals = {g.url for g in group}
        if len(originals) > 1:
            for r in group:
                add(findings, r, "dup-resolved-url",
                    "line %d: after redirect resolution, %r is shared by "
                    "distinct report URLs %s" % (r.line, target,
                    ", ".join(sorted(originals))),
                    "keep one canonical row; move the other to review with "
                    "kept_endpoint_url")


def out_stem(path):
    """Output base name: strip our own artifact suffixes so re-auditing an
    annotated report overwrites its artifacts instead of double-suffixing."""
    stem = re.sub(r"\.csv$", "", path, flags=re.I)
    return re.sub(r"(_qa_annotated|_qa_findings)$", "", stem)


def annotate(path, rows, findings, probed_urls, sampled_note):
    stem = out_stem(path)
    per_line = {}
    for f in findings:
        per_line.setdefault(f["file_line"], []).append(f)
    out = stem + "_qa_annotated.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["S.No", "qa_comment"] + BATCH_HEADER)
        for r in rows:
            fs = per_line.get(r.line, [])
            codes = sorted({x["check"] for x in fs})
            if not codes:
                comment = "PASS — all mechanical checks clean"
                if r.url in probed_urls:
                    comment += "; live probe OK"
                elif probed_urls:
                    comment += "; not live-probed%s" % sampled_note
            elif any(x["severity"] == "BLOCKER" for x in fs):
                comment = "FAIL — " + "; ".join(codes)
            else:
                comment = "WARN — " + "; ".join(codes)
            w.writerow([r.s_no, comment, r.status, r.url, r.name,
                        r.distribution, r.category])
    return out


def write_findings(path, findings):
    stem = out_stem(path)
    out = stem + "_qa_findings.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["severity", "s_no", "file_line",
            "endpoint_url", "name", "check", "trap", "kind", "finding",
            "suggested_fix", "evidence"])
        w.writeheader()
        for x in sorted(findings, key=lambda x: (x["file_line"], x["check"])):
            w.writerow(x)
    return out


def main(argv):
    if "--schema" in argv:
        print("S.No?,endpoint_status,endpoint_url,name,distribution,category")
        return 0
    if "--version" in argv:
        print(__version__)
        return 0
    if "--selftest" in argv:
        return selftest(argv)

    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    target = args[0]
    probe_map, sample_n, sampled_note = None, None, ""
    if "--probe" in argv:
        probe_map = {}
        with open(argv[argv.index("--probe") + 1], newline="",
                  encoding="utf-8") as f:
            for rec in csv.DictReader(f):
                u = (rec.get("endpoint_url") or "").strip()
                probe_map[u] = {
                    "status": (rec.get("live_status") or rec.get("status")
                               or "").strip(),
                    "final_url": (rec.get("final_url")
                                  or rec.get("canonical_url")
                                  or rec.get("redirected_url") or "").strip(),
                }
    if "--sample" in argv:
        sample_n = int(argv[argv.index("--sample") + 1])
        sampled_note = " (sampled)"
    if "--vendor-verified" in argv:
        # JSON evidence list (preferred): {"endpoint_url", "vendor_page",
        # "quoted_title", "verified_date"} — endpoint_url + vendor_page are
        # required. A legacy plain URL list (one per line) is also accepted.
        vp = argv[argv.index("--vendor-verified") + 1]
        if vp.lower().endswith(".json"):
            with open(vp) as f:
                for entry in json.load(f):
                    u = (entry.get("endpoint_url") or "").strip()
                    page = (entry.get("vendor_page") or "").strip()
                    if u and page:
                        _vendor_verified.add(u)
                    elif u:
                        print("vendor-verified entry for %s lacks vendor_page "
                              "— ignored (evidence required)" % u,
                              file=sys.stderr)
        else:
            with open(vp) as f:
                for line in f:
                    u = line.strip().strip(",").split(",")[0].strip()
                    if u.startswith("http"):
                        _vendor_verified.add(u)

    files = ([target] if os.path.isfile(target) else
             sorted(os.path.join(target, fn) for fn in os.listdir(target)
                    if fn.lower().endswith(".csv")
                    and not fn.endswith(HANDOFF_SUFFIXES)
                    and "_qa_" not in fn)) \
        if os.path.isdir(target) or os.path.isfile(target) else None
    if files is None:
        print("not found: %s" % target)
        return 2

    total = {"BLOCKER": 0, "MAJOR": 0, "MINOR": 0}
    overall = "PASS"
    for path in files:
        findings = []
        rows = check_file(path, findings)
        # Mechanical checks run on ALL rows first — sampling only limits the
        # LIVE probe, never the deterministic audit.
        qa_rows(rows, findings, path, None)
        probed = {}
        if probe_map is not None:
            if sample_n is not None and rows:
                # BLOCKER-found rows are always probed; the rest are sampled.
                blocker_urls = {r.url for r in rows
                                if any(x["file_line"] == r.line
                                       and x["severity"] == "BLOCKER"
                                       for x in findings)}
                rest = [r for r in rows if r.url not in blocker_urls]
                chosen = blocker_urls | {r.url for r in random.sample(
                    rest, min(sample_n, len(rest)))}
            else:
                chosen = {r.url for r in rows}
            probed = {u: probe_map[u] for u in chosen if u in probe_map}
            fold_probe(rows, findings, probed)
        if "--merge-judgment" in argv:
            # Fold agent Phase-4 findings in deterministically; dedupe on
            # (file_line, check, endpoint_url) so re-merging is idempotent.
            existing = {(str(x["file_line"]), x["check"], x["endpoint_url"])
                        for x in findings}
            with open(argv[argv.index("--merge-judgment") + 1], newline="",
                      encoding="utf-8") as f:
                for rec in csv.DictReader(f):
                    key = (str(rec.get("file_line") or ""),
                           rec.get("check") or "", rec.get("endpoint_url") or "")
                    if key in existing:
                        continue
                    existing.add(key)
                    findings.append({
                        "severity": rec.get("severity") or "MAJOR",
                        "s_no": rec.get("s_no") or "",
                        "file_line": int(rec.get("file_line") or 0),
                        "endpoint_url": sanitize(rec.get("endpoint_url")),
                        "name": sanitize(rec.get("name")),
                        "check": rec.get("check") or "judgment",
                        "trap": rec.get("trap") or "agent",
                        "kind": "judgment",
                        "finding": rec.get("finding") or "",
                        "suggested_fix": rec.get("suggested_fix") or "",
                        "evidence": rec.get("evidence") or "",
                    })
        ann = annotate(path, rows, findings, set(probed), sampled_note)
        fnd = write_findings(path, findings)
        nb = sum(1 for x in findings if x["severity"] == "BLOCKER")
        nm = sum(1 for x in findings if x["severity"] == "MAJOR")
        nn = sum(1 for x in findings if x["severity"] == "MINOR")
        for k, v in (("BLOCKER", nb), ("MAJOR", nm), ("MINOR", nn)):
            total[k] += v
        if nb:
            overall = "FAIL"
        print("%s: %d rows, %d BLOCKER / %d MAJOR / %d MINOR -> %s, %s" %
              (os.path.basename(path), len(rows), nb, nm, nn,
               "FAIL" if nb else ("WARN" if nm else "PASS"), ann))
        summary = {
            "input": os.path.basename(path),
            "rows": len(rows),
            "probed": len(probed),
            "sampled": sample_n is not None,
            "findings": {"BLOCKER": nb, "MAJOR": nm, "MINOR": nn},
            "by_check": {c: sum(1 for x in findings if x["check"] == c)
                         for c in sorted({x["check"] for x in findings})},
            "kinds": {"mechanical": sum(1 for x in findings
                                        if x["kind"] == "mechanical"),
                      "judgment": sum(1 for x in findings
                                      if x["kind"] == "judgment")},
            "enforced_traps": sorted(set(ENFORCED_TRAPS.values())),
            "overall": "FAIL" if nb else ("WARN" if nm else "PASS"),
            "qa_skill_version": __version__,
        }
        summary_name = ("qa_summary.json" if len(files) == 1 else
                        os.path.basename(out_stem(path)) + "_qa_summary.json")
        with open(os.path.join(os.path.dirname(path) or ".",
                  summary_name), "w") as f:
            json.dump(summary, f, indent=2)
        print("findings: %s" % fnd)
    print("OVERALL: %s (%d BLOCKER / %d MAJOR / %d MINOR)" %
          (overall, total["BLOCKER"], total["MAJOR"], total["MINOR"]))
    return 1 if overall == "FAIL" else 0


def selftest(argv):
    """Run the seeded-defect fixtures; a missed seed is a FAIL of THIS skill."""
    base = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "fixtures")
    with open(os.path.join(base, "expected_findings.json")) as f:
        expected = json.load(f)
    missed = []
    for fixture, want in expected.items():
        findings = []
        rows = check_file(os.path.join(base, fixture), findings)
        qa_rows(rows, findings, fixture, None)
        got = {x["check"] for x in findings}
        for check in want:
            if check not in got:
                missed.append("%s: expected %s, not caught" % (fixture, check))
        if not want and got:
            # Clean fixtures: ANY finding is a false positive — an over-firing
            # QA layer is as broken as one that misses defects.
            missed.append("%s: clean fixture produced false positive(s): %s"
                          % (fixture, ", ".join(sorted(got))))
    # Probe fold-in: a MATCHING live class must stay clean, a conflict must fire.
    rows = check_file(os.path.join(base, "clean_report.csv"), [])
    fp = []
    fold_probe(rows, fp, {"https://mcp.linear.app/sse": {"status": "OPEN"}})
    if fp:
        missed.append("probe fold-in: matching live class produced a false "
                      "probe-mismatch")
    fp = []
    fold_probe(rows, fp, {"https://mcp.linear.app/sse": {"status": "DEAD"}})
    if not any(x["check"] == "probe-mismatch" for x in fp):
        missed.append("probe fold-in: live DEAD vs report OPEN not caught")
    if missed:
        print("SELFTEST FAIL — the QA layer itself is broken:")
        for m in missed:
            print("  " + m)
        return 1
    total = sum(len(v) for v in expected.values())
    print("SELFTEST PASS (%d/%d seeded defects caught across %d fixtures)" %
          (total, total, len(expected)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
