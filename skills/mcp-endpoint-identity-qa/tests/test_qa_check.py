"""pytest suite for mcp-endpoint-identity-qa scripts/qa_check.py.

Covers the deterministic engine end-to-end: schema, duplicates, name rules,
vendor-verbatim evidence, probe fold-in (match/mismatch/redirect/resolved
duplicates), annotated-input idempotency, and judgment merging. No network.
"""

import csv
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(SKILL, "scripts", "qa_check.py")
FIXTURES = os.path.join(SKILL, "fixtures")

spec = importlib.util.spec_from_file_location("qa_check", SCRIPT)
qa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qa)

HEADER = ["S.No", "endpoint_status", "endpoint_url", "name",
          "distribution", "category"]


def write_report(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for i, r in enumerate(rows, 1):
            w.writerow([i] + r)
    return str(path)


def run(rows, tmp_path, probe=None, vendor=None, judgment=None):
    """Run the engine in-process; return (findings, rows)."""
    qa._vendor_verified = set(vendor or [])
    path = write_report(tmp_path / "report.csv", rows)
    findings = []
    parsed = qa.check_file(path, findings)
    qa.qa_rows(parsed, findings, path, None)
    if probe:
        qa.fold_probe(parsed, findings, probe)
    return findings, parsed


CLEAN = ["OPEN", "https://a.example.dev/mcp", "Alpha MCP", "Official",
         "Developer and Coding Tools"]


def test_clean_row_has_no_findings(tmp_path):
    findings, _ = run([CLEAN], tmp_path)
    assert findings == []


def test_apostrophe_is_blocker(tmp_path):
    row = list(CLEAN); row[2] = "Cody's Hub MCP"
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "name-apostrophe"
               and f["severity"] == "BLOCKER" for f in findings)


def test_semicolon_is_blocker(tmp_path):
    row = list(CLEAN); row[2] = "Alpha; Beta MCP"
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "name-special-char" for f in findings)


def test_source_carried_comma_is_allowed(tmp_path):
    """Comma passes when the resolved source title carries it (same contract as
    render_batch.py / validate.py — user rule 2026-12-12: nothing is default in
    a Name; the allowlist only filters the source title's characters)."""
    row = list(CLEAN); row[2] = "Alpha, Beta MCP"
    findings, _ = run([row], tmp_path)
    assert not any(f["check"] in ("name-special-char", "name-apostrophe")
                   for f in findings)


def test_conditional_char_needs_vendor_evidence(tmp_path):
    # After the 2026-12-13 relax, only decoration-prone ! * # are conditional.
    row = list(CLEAN); row[2] = "E-Data Now! MCP"
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "name-vendor-verify"
               and f["severity"] == "MAJOR" for f in findings)


def test_vendor_verified_clears_flag(tmp_path):
    row = list(CLEAN); row[2] = "E-Data Now! MCP"
    findings, _ = run([row], tmp_path, vendor={row[1]})
    assert not any(f["check"] == "name-vendor-verify" for f in findings)


def test_ordinary_brand_chars_not_conditional(tmp_path):
    """/ + : @ _ are ordinary brand characters (user relax 2026-12-13):
    text/html, 07:00, focus@will, TAS_MAP, C++ must NOT fire
    name-vendor-verify."""
    for name in ("EasyTrack: Oil & Gas MCP", "The 07:00 Brief MCP",
                 "focus@will MCP", "TAS_MAP MCP", "C++ Math MCP",
                 "text/html Codec MCP"):
        row = list(CLEAN); row[2] = name
        findings, _ = run([row], tmp_path)
        assert not any(f["check"] == "name-vendor-verify"
                       for f in findings), name


def test_blank_status_is_blocker(tmp_path):
    row = list(CLEAN); row[0] = ""
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "status-vocabulary" and f["severity"] == "BLOCKER"
               for f in findings)


def test_blank_attributes_are_blockers(tmp_path):
    """Live/gated rows must never carry blank name/distribution/category —
    a blank row previously audited as PASS (gap 1, 2026-12-13)."""
    row = list(CLEAN); row[2] = ""
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "blank-attribute" and f["severity"] == "BLOCKER"
               for f in findings)
    row = list(CLEAN); row[3] = ""
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "blank-attribute" for f in findings)
    row = list(CLEAN); row[4] = ""
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "blank-attribute" for f in findings)


def test_blank_attributes_on_temporarily_down_kept(tmp_path):
    """TEMPORARILY DOWN rows KEEP their attributes — blank ones are defects."""
    row = list(CLEAN); row[0] = "TEMPORARILY DOWN (probe timeout)"; row[2] = ""
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "blank-attribute" for f in findings)
    assert not any(f["check"] == "file-placement" for f in findings)


def test_technical_term_not_foreign_language(tmp_path):
    """"dag-pb" is the IPFS codec — the "dag" token hit was a false BLOCKER
    (gap 4, 2026-12-13)."""
    row = list(CLEAN); row[2] = "CIDv1 Dag-pb Codec Prefix MCP"
    findings, _ = run([row], tmp_path)
    assert not any(f["check"] == "name-language" for f in findings)


def test_dup_endpoint_url(tmp_path):
    other = list(CLEAN); other[2] = "Beta MCP"
    findings, _ = run([CLEAN, other], tmp_path)
    assert sum(f["check"] == "dup-endpoint-url" for f in findings) == 2


def test_dup_name_different_endpoint(tmp_path):
    other = list(CLEAN); other[1] = "https://b.example.dev/mcp"
    findings, _ = run([CLEAN, other], tmp_path)
    assert sum(f["check"] == "dup-name" for f in findings) == 2


def test_probe_match_is_clean_and_mismatch_fires(tmp_path):
    findings, _ = run([CLEAN], tmp_path,
                      probe={CLEAN[1]: {"status": "OPEN"}})
    assert findings == []
    findings, _ = run([CLEAN], tmp_path,
                      probe={CLEAN[1]: {"status": "DEAD"}})
    assert any(f["check"] == "probe-mismatch" for f in findings)


def test_redirect_and_resolved_duplicate(tmp_path):
    other = ["OPEN", "https://a.example.dev/mcp/", "Alpha Slash MCP",
             "Official", "Developer and Coding Tools"]
    probe = {
        CLEAN[1]: {"status": "OPEN", "final_url": "https://a.example.dev/mcp/"},
        other[1]: {"status": "OPEN"},
    }
    findings, _ = run([CLEAN, other], tmp_path, probe=probe)
    assert any(f["check"] == "endpoint-redirect" for f in findings)
    assert sum(f["check"] == "dup-resolved-url" for f in findings) == 2


def test_annotated_input_is_accepted(tmp_path):
    """The final annotated report can be re-audited directly."""
    path = write_report(tmp_path / "report.csv", [CLEAN])
    findings = []
    rows = qa.check_file(path, findings)
    qa.qa_rows(rows, findings, path, None)
    out = qa.annotate(path, rows, findings, set(), "")
    # re-audit the annotated output: must parse and stay clean
    findings2 = []
    rows2 = qa.check_file(out, findings2)
    assert len(rows2) == 1
    qa.qa_rows(rows2, findings2, out, None)
    assert findings2 == []


def test_merge_judgment_dedupes(tmp_path):
    jf = tmp_path / "j.csv"
    with open(jf, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["severity", "s_no", "file_line", "endpoint_url", "name",
                    "check", "trap", "kind", "finding", "suggested_fix",
                    "evidence"])
        w.writerow(["MAJOR", "1", "2", CLEAN[1], "Alpha MCP",
                    "name-wrong", "agent", "judgment", "vendor page shows "
                    "a different name", "rename", "https://vendor.example"])
    rc = subprocess.run(
        [sys.executable, "-I", SCRIPT,
         write_report(tmp_path / "r.csv", [CLEAN]),
         "--merge-judgment", str(jf)],
        capture_output=True, text=True, cwd=tmp_path)
    assert rc.returncode == 0  # MAJOR only
    findings = list(csv.DictReader(open(tmp_path / "r_qa_findings.csv")))
    assert len(findings) == 1 and findings[0]["kind"] == "judgment"
    summary = json.load(open(tmp_path / "qa_summary.json"))
    assert summary["kinds"]["judgment"] == 1


def test_vendor_verified_json_requires_evidence(tmp_path, capsys):
    good = tmp_path / "v.json"
    good.write_text(json.dumps([
        {"endpoint_url": CLEAN[1], "vendor_page": "https://vendor.example",
         "quoted_title": "Alpha", "verified_date": "2026-12-10"}]))
    rc = subprocess.run(
        [sys.executable, "-I", SCRIPT,
         write_report(tmp_path / "r.csv", [CLEAN]),
         "--vendor-verified", str(good)],
        capture_output=True, text=True, cwd=tmp_path)
    assert rc.returncode == 0


def test_selftest_passes():
    rc = subprocess.run([sys.executable, "-I", SCRIPT, "--selftest"],
                        capture_output=True, text=True)
    assert rc.returncode == 0, rc.stdout
    assert "SELFTEST PASS" in rc.stdout


def test_clean_fixtures_have_zero_findings():
    for name in ("clean_report.csv", "clean_inactive.csv"):
        findings = []
        rows = qa.check_file(os.path.join(FIXTURES, name), findings)
        qa.qa_rows(rows, findings, name, None)
        assert findings == [], name


def test_role_alias_classified_mergeable(tmp_path):
    """Same host + role/transport alias paths (/mcp vs /mcp/public) = ONE
    server: dup-role-alias MAJOR (merge), NOT a dup-name BLOCKER."""
    rows = []
    for i, url in enumerate(["https://bulletproofhandyman.com/mcp",
                             "https://bulletproofhandyman.com/mcp/public"]):
        r = list(CLEAN); r[1] = url; r[2] = "Bulletproof Handyman MCP"
        rows.append(r)
    findings, _ = run(rows, tmp_path)
    assert any(f["check"] == "dup-role-alias" and f["severity"] == "MAJOR"
               for f in findings)
    assert not any(f["check"] == "dup-name" for f in findings)


def test_transport_pair_is_role_alias(tmp_path):
    """/mcp vs /oauth/mcp on one host (browserbox pattern) is also mergeable."""
    rows = []
    for url in ["https://agents.browserbox.io/mcp",
                "https://agents.browserbox.io/oauth/mcp"]:
        r = list(CLEAN); r[1] = url; r[2] = "BumbleBeez MCP"
        rows.append(r)
    findings, _ = run(rows, tmp_path)
    assert any(f["check"] == "dup-role-alias" for f in findings)
    assert not any(f["check"] == "dup-name" for f in findings)


def test_distinct_host_dup_name_stays_blocker(tmp_path):
    rows = []
    for url in ["https://api.bulkemailvalidation.com/mcp",
                "https://mcp.bulkemailvalidation.com/v1/mcp"]:
        r = list(CLEAN); r[1] = url; r[2] = "BulkEmailValidation MCP"
        rows.append(r)
    findings, _ = run(rows, tmp_path)
    assert any(f["check"] == "dup-name" and f["severity"] == "BLOCKER"
               for f in findings)
    assert not any(f["check"] == "dup-role-alias" for f in findings)


def test_gateway_query_distinguishes_packs(tmp_path):
    """Different ?tools= on one gateway host are DIFFERENT packs — never
    classified as role aliases even when they share a name (the name is the
    defect, and it stays a BLOCKER)."""
    rows = []
    for url in ["https://mcp.apify.com?tools=actor-one",
                "https://mcp.apify.com?tools=actor-two"]:
        r = list(CLEAN); r[1] = url; r[2] = "Apify Same Name MCP"
        rows.append(r)
    findings, _ = run(rows, tmp_path)
    assert any(f["check"] == "dup-name" for f in findings)
    assert not any(f["check"] == "dup-role-alias" for f in findings)


def test_blank_endpoint_url_is_blocker(tmp_path):
    row = list(CLEAN); row[1] = ""
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "blank-endpoint" and f["severity"] == "BLOCKER"
               for f in findings)


def test_na_endpoint_allowed(tmp_path):
    """The literal N/A is the only permitted non-URL (stdio-only servers)."""
    row = list(CLEAN); row[1] = "N/A"; row[0] = "OPEN"
    findings, _ = run([row], tmp_path)
    assert not any(f["check"] in ("blank-endpoint", "placeholder-url",
                                  "nonprod-host") for f in findings)


def test_nonprod_host_on_active_row(tmp_path):
    row = list(CLEAN); row[1] = "https://myapp-sandbox.example.dev/mcp"
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "nonprod-host" and f["severity"] == "MAJOR"
               for f in findings)
    # an INACTIVE-class row on the same host is not flagged
    row = list(CLEAN); row[0] = "UNREACHABLE (probe timeout)"
    row[1] = "https://myapp-sandbox.example.dev/mcp"
    findings, _ = run([row], tmp_path)
    assert not any(f["check"] == "nonprod-host" for f in findings)


def test_gateway_exception_host_needs_no_prefix(tmp_path):
    """Personal-proxy exception hosts keep the tool's own name (parity with
    name_rules.GATEWAY_EXCEPTIONS)."""
    row = list(CLEAN)
    row[1] = "https://nexgendata-mcp-proxy.steve-corbeil.workers.dev/mcp"
    row[2] = "NexGen Data MCP"
    findings, _ = run([row], tmp_path)
    assert not any(f["check"] == "name-prefix" for f in findings)


def test_merge_judgment_tolerates_bad_file_line(tmp_path):
    """A hand-edited findings file with a non-numeric file_line must not crash
    the merge (previously int() raised and killed the run)."""
    import csv as _csv
    import subprocess
    import sys as _sys
    report = write_report(tmp_path / "report.csv", [CLEAN])
    bad = tmp_path / "agent_findings.csv"
    with open(bad, "w", newline="") as f:
        w = _csv.writer(f)
        w.writerow(["severity", "s_no", "file_line", "endpoint_url", "name",
                    "check", "trap", "kind", "finding", "suggested_fix",
                    "evidence"])
        w.writerow(["MAJOR", "1", "garbage", "https://x.dev/mcp", "X MCP",
                    "judgment", "agent", "judgment", "agent finding",
                    "fix", "page"])
    proc = subprocess.run(
        [_sys.executable, str(Path(qa.__file__)), str(report),
         "--merge-judgment", str(bad)],
        capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    with open(str(report).replace(".csv", "_qa_findings.csv"),
              newline="") as f:
        merged = list(_csv.DictReader(f))
    assert any(r["check"] == "judgment" and r["file_line"] == "0"
               for r in merged)


def _write_probe(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["endpoint_url", "live_status"])
        for r in rows:
            w.writerow([r[1], "OPEN"])


def test_default_probe_samples_25_percent(tmp_path):
    """User rule 2026-12-13: live-probe QA defaults to 25% of the report's
    total row count (the 20-25% band), BLOCKER rows always probed on top."""
    rows = []
    for i in range(8):
        r = list(CLEAN); r[1] = "https://s%d.example.dev/mcp" % i
        r[2] = "Server %d MCP" % i
        rows.append(r)
    report = write_report(tmp_path / "report.csv", rows)
    probe = tmp_path / "live.csv"
    _write_probe(probe, rows)
    proc = subprocess.run(
        [sys.executable, str(Path(qa.__file__)), str(report),
         "--probe", str(probe)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["sampled"] is True
    assert summary["sample_pct"] == 25
    assert summary["probed"] == 2  # ceil(8 * 0.25)


def test_full_flag_forces_full_probe(tmp_path):
    rows = []
    for i in range(8):
        r = list(CLEAN); r[1] = "https://s%d.example.dev/mcp" % i
        r[2] = "Server %d MCP" % i
        rows.append(r)
    report = write_report(tmp_path / "report.csv", rows)
    probe = tmp_path / "live.csv"
    _write_probe(probe, rows)
    proc = subprocess.run(
        [sys.executable, str(Path(qa.__file__)), str(report),
         "--probe", str(probe), "--full"], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["sampled"] is False
    assert summary["probed"] == 8


def test_sample_override_still_works(tmp_path):
    rows = []
    for i in range(8):
        r = list(CLEAN); r[1] = "https://s%d.example.dev/mcp" % i
        r[2] = "Server %d MCP" % i
        rows.append(r)
    report = write_report(tmp_path / "report.csv", rows)
    probe = tmp_path / "live.csv"
    _write_probe(probe, rows)
    proc = subprocess.run(
        [sys.executable, str(Path(qa.__file__)), str(report),
         "--probe", str(probe), "--sample", "5"], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["probed"] == 5
