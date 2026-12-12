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


def test_comma_is_blocker(tmp_path):
    row = list(CLEAN); row[2] = "Alpha, Beta MCP"
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "name-special-char" for f in findings)


def test_conditional_char_needs_vendor_evidence(tmp_path):
    row = list(CLEAN); row[2] = "The 07:00 Brief MCP"
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "name-vendor-verify"
               and f["severity"] == "MAJOR" for f in findings)


def test_vendor_verified_clears_flag(tmp_path):
    row = list(CLEAN); row[2] = "The 07:00 Brief MCP"
    findings, _ = run([row], tmp_path, vendor={row[1]})
    assert not any(f["check"] == "name-vendor-verify" for f in findings)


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
