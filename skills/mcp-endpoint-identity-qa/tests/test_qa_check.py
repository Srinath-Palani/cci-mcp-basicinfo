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


def test_final_input_is_accepted(tmp_path):
    """The final QA report can be re-audited directly."""
    path = write_report(tmp_path / "report.csv", [CLEAN])
    findings = []
    rows = qa.check_file(path, findings)
    qa.qa_rows(rows, findings, path, None)
    out = qa.write_final(path, rows, findings, set(), "")
    assert out.endswith("report_qa_final.csv")
    # Re-audit the final output: it must parse and stay clean.
    findings2 = []
    rows2 = qa.check_file(out, findings2)
    assert len(rows2) == 1
    qa.qa_rows(rows2, findings2, out, None)
    assert findings2 == []


def test_legacy_annotated_input_is_rewritten_as_qa_final(tmp_path):
    legacy = tmp_path / "report_qa_annotated.csv"
    with open(legacy, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["S.No", "qa_comment"] + qa.BATCH_HEADER)
        writer.writerow(["1", "PASS — all mechanical checks clean"] + CLEAN)

    proc = cli([legacy])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (tmp_path / "report_qa_final.csv").exists()
    assert not (tmp_path / "report_qa_annotated_qa_final.csv").exists()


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


def test_non_http_endpoint_values_are_blockers(tmp_path):
    """Hosted-only QA: N/A, stdio, malformed and relative URLs are invalid."""
    for value in ("N/A", "stdio", "not a url", "/relative/mcp", "ftp://x.dev/mcp"):
        row = list(CLEAN); row[1] = value
        findings, _ = run([row], tmp_path)
        assert any(f["check"] == "endpoint-url-invalid"
                   and f["severity"] == "BLOCKER" for f in findings), value
        assert not qa.probe_eligible(qa.Row(2, "1", dict(zip(
            qa.BATCH_HEADER, row))))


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


def cli(args, cwd=None):
    return subprocess.run([sys.executable, "-I", SCRIPT] + [str(x) for x in args],
                          capture_output=True, text=True, cwd=cwd)


def eight_rows():
    rows = []
    for i in range(8):
        r = list(CLEAN)
        r[1] = "https://s%d.example.dev/mcp" % i
        r[2] = "Server %d MCP" % i
        rows.append(r)
    return rows


def test_sampling_is_deterministic_including_exit_code(tmp_path):
    rows = eight_rows()
    report = write_report(tmp_path / "report.csv", rows)
    probe = tmp_path / "live.csv"
    _write_probe(probe, rows)
    with open(probe, "a", newline="") as f:
        pass
    records = list(csv.reader(open(probe)))
    records[-1][1] = "DEAD"
    with open(probe, "w", newline="") as f:
        csv.writer(f).writerows(records)
    outcomes = []
    for _ in range(3):
        proc = cli([report, "--probe", probe])
        annotated = (tmp_path / "report_qa_final.csv").read_bytes()
        summary = json.loads((tmp_path / "qa_summary.json").read_text())
        outcomes.append((proc.returncode, annotated, summary["probed"],
                         summary["selected"]))
    assert len(set(outcomes)) == 1
    assert outcomes[0][2:] == (2, 2)


def test_sample_plan_is_live_probe_compatible_and_replayable(tmp_path):
    rows = eight_rows()
    report = write_report(tmp_path / "report.csv", rows)
    plan = tmp_path / "selected_sample_plan.csv"
    proc = cli([report, "--sample-plan", plan])
    assert proc.returncode == 0, proc.stderr
    planned = list(csv.reader(open(plan)))
    assert planned[0] == HEADER
    assert len(planned) == 3
    assert [r[0] for r in planned[1:]] == ["1", "2"]
    # Simulate live_probe.py's file/line schema using the selected plan.
    probe = tmp_path / "live.csv"
    with open(probe, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "line", "live_status", "endpoint_url"])
        for i, row in enumerate(planned[1:], 2):
            w.writerow([plan.name, i, "OPEN", row[2]])
    proc = cli([report, "--probe", probe])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["selected"] == summary["probed"] == 2
    assert summary["probe_coverage_pct"] == 100.0


def test_sample_plan_always_includes_probe_eligible_blockers(tmp_path):
    rows = eight_rows()
    rows[0][2] = ""  # mechanical BLOCKER
    report = write_report(tmp_path / "report.csv", rows)
    plan = tmp_path / "plan.csv"
    proc = cli([report, "--sample-plan", plan])
    assert proc.returncode == 0
    planned = list(csv.DictReader(open(plan)))
    assert len(planned) == 3  # ceil(8/4) ordinary rows + one BLOCKER
    assert planned[0]["endpoint_url"] == rows[0][1]


def test_missing_selected_probe_evidence_is_blocker_not_ok(tmp_path):
    rows = eight_rows()
    report = write_report(tmp_path / "report.csv", rows)
    probe = tmp_path / "live.csv"
    with open(probe, "w", newline="") as f:
        csv.writer(f).writerow(["endpoint_url", "live_status"])
    proc = cli([report, "--probe", probe])
    assert proc.returncode == 1
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["selected"] == 2 and summary["probed"] == 0
    assert summary["probe_coverage_pct"] == 0.0
    assert summary["by_check"]["probe-missing"] == 2
    annotated = list(csv.DictReader(open(tmp_path / "report_qa_final.csv")))
    assert sum("probe-missing" in r["qa_comment"] for r in annotated) == 2
    assert all("live probe OK" not in r["qa_comment"] for r in annotated)


@pytest.mark.parametrize("status", ["", "OK", "garbage", "PROBE-ERROR"])
def test_blank_or_unrecognized_probe_status_is_invalid(tmp_path, status):
    report = write_report(tmp_path / "report.csv", [CLEAN])
    probe = tmp_path / "live.csv"
    with open(probe, "w", newline="") as f:
        csv.writer(f).writerows([["endpoint_url", "live_status"], [CLEAN[1], status]])
    proc = cli([report, "--probe", probe, "--full"])
    assert proc.returncode == 1
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["probed"] == 0
    assert summary["by_check"]["probe-invalid"] == 1
    annotated = list(csv.DictReader(open(tmp_path / "report_qa_final.csv")))
    assert "live probe OK" not in annotated[0]["qa_comment"]


def test_argparse_help_and_usage_errors(tmp_path):
    assert cli(["--help"]).returncode == 0
    assert cli([]).returncode == 2
    report = write_report(tmp_path / "r.csv", [CLEAN])
    for args in ([report, "--sample", "abc", "--probe", "x"],
                 [report, "--probe"],
                 [report, "--probe", tmp_path / "missing.csv"],
                 [report, "--unknown"]):
        proc = cli(args)
        assert proc.returncode == 2, args
        assert "Traceback" not in proc.stderr


def test_role_alias_detection_does_not_require_equal_names(tmp_path):
    rows = [CLEAN,
            ["OPEN", "https://a.example.dev/mcp/public", "Alpha Free MCP",
             "Official", "Developer and Coding Tools"]]
    findings, _ = run(rows, tmp_path)
    assert sum(f["check"] == "dup-role-alias" for f in findings) == 2
    assert not any(f["check"] == "dup-name" for f in findings)


@pytest.mark.parametrize("segment", ["open", "member", "compte"])
def test_documented_role_segments_are_aliases(tmp_path, segment):
    other = list(CLEAN)
    other[1] = "https://a.example.dev/mcp/" + segment
    findings, _ = run([CLEAN, other], tmp_path)
    assert any(f["check"] == "dup-role-alias" for f in findings)
    assert not any(f["check"] == "dup-name" for f in findings)


def test_capability_and_query_mounts_remain_distinct(tmp_path):
    rows = []
    for url, name in (("https://a.example.dev/mcp/image", "A Image MCP"),
                      ("https://a.example.dev/mcp/music", "A Music MCP")):
        r = list(CLEAN); r[1] = url; r[2] = name; rows.append(r)
    findings, _ = run(rows, tmp_path)
    assert not any(f["check"] == "dup-role-alias" for f in findings)


def test_cross_file_drift_and_duplicates_but_not_master_repetition(tmp_path):
    active = write_report(tmp_path / "batch1_active.csv", [CLEAN])
    inactive_row = ["DEAD (NXDOMAIN)", CLEAN[1], "", "", ""]
    write_report(tmp_path / "batch1_inactive.csv", [inactive_row])
    proc = cli([tmp_path])
    assert proc.returncode == 0  # drift is an open MAJOR lead
    summary = json.loads((tmp_path / "batch1_active_qa_summary.json").read_text())
    assert summary["overall"] == "WARN"
    assert summary["by_check"]["cross-file-drift"] == 1
    assert summary["result"] == "OPEN-MAJOR"

    # Remove inactive, then exact duplication across batches is a BLOCKER.
    os.unlink(tmp_path / "batch1_inactive.csv")
    other = list(CLEAN); other[1] = "https://b.example.dev/mcp"; other[2] = "Beta MCP"
    write_report(tmp_path / "batch2_active.csv", [other])
    proc = cli([tmp_path])
    assert proc.returncode == 0  # different URL/name: no collision
    write_report(tmp_path / "batch2_active.csv", [CLEAN])
    proc = cli([tmp_path])
    assert proc.returncode == 1
    summary = json.loads((tmp_path / "batch2_active_qa_summary.json").read_text())
    assert summary["by_check"]["cross-file-dup-url"] == 1

    # A master repeating a batch is legitimate, not a cross-file duplicate.
    os.unlink(tmp_path / "batch2_active.csv")
    write_report(tmp_path / "run1_master.csv", [CLEAN])
    proc = cli([tmp_path])
    assert proc.returncode == 0, proc.stdout


def test_cross_file_same_name_different_endpoint_is_blocker(tmp_path):
    other = list(CLEAN); other[1] = "https://b.example.dev/mcp"
    write_report(tmp_path / "batch1_active.csv", [CLEAN])
    write_report(tmp_path / "batch2_active.csv", [other])
    proc = cli([tmp_path])
    assert proc.returncode == 1
    summary = json.loads((tmp_path / "batch1_active_qa_summary.json").read_text())
    assert summary["by_check"]["cross-file-dup-name"] == 1


def test_directory_prefers_final_handoff_and_rejects_empty(tmp_path):
    raw = list(CLEAN); raw[2] = "Bad; Name MCP"
    write_report(tmp_path / "x.csv", [raw])
    write_report(tmp_path / "x_final_validated.csv", [CLEAN])
    (tmp_path / "x_review_needed.csv").write_text("status,priority,issue\n")
    proc = cli([tmp_path])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["input"] == "x_final_validated.csv"
    assert not (tmp_path / "x_qa_summary.json").exists()
    empty = tmp_path / "empty"; empty.mkdir()
    assert cli([empty]).returncode == 2
    handoff = tmp_path / "handoff"; handoff.mkdir()
    write_report(handoff / "x_final_validated.csv", [CLEAN])
    (handoff / "x_review_needed.csv").write_text("status,priority,issue\n")
    assert cli([handoff]).returncode == 0


def test_probe_mismatch_severity_and_removed_policy(tmp_path):
    findings, rows = run([CLEAN], tmp_path,
                         probe={CLEAN[1]: {"status": "TEMPORARILY DOWN"}})
    mismatch = next(f for f in findings if f["check"] == "probe-mismatch")
    assert mismatch["severity"] == "MAJOR"
    removed = ["REMOVED (non-production: staging)", CLEAN[1], "", "", ""]
    findings, _ = run([removed], tmp_path, probe={CLEAN[1]: {"status": "OPEN"}})
    assert not any(f["check"] == "probe-mismatch" for f in findings)
    inactive = ["DEAD (NXDOMAIN)", CLEAN[1], "", "", ""]
    findings, _ = run([inactive], tmp_path, probe={CLEAN[1]: {"status": "OPEN"}})
    assert next(f for f in findings if f["check"] == "probe-mismatch")["severity"] == "MAJOR"
    findings, _ = run([CLEAN], tmp_path, probe={CLEAN[1]: {"status": "DEAD"}})
    assert next(f for f in findings if f["check"] == "probe-mismatch")["severity"] == "BLOCKER"


def test_validator_redirect_csv_maps_by_file_and_line(tmp_path):
    report = write_report(tmp_path / "report.csv", [CLEAN])
    probe = tmp_path / "live.csv"
    final = "https://a.example.dev/mcp/"
    with open(probe, "w", newline="") as f:
        csv.writer(f).writerows([
            ["file", "line", "reported_status", "live_status", "endpoint_url"],
            [report, 2, "OPEN", "OPEN", final]])
    proc = cli([report, "--probe", probe, "--full"])
    assert proc.returncode == 0  # redirect is MAJOR
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["by_check"]["endpoint-redirect"] == 1
    assert summary["probed"] == 1


def test_serial_validation_and_legacy_header_policy(tmp_path):
    path = write_report(tmp_path / "r.csv", [CLEAN, list(CLEAN)])
    rows = list(csv.reader(open(path)))
    rows[1][0] = rows[2][0] = "9"
    rows[2][1] = "https://b.example.dev/mcp"
    rows[2][3] = "Beta MCP"
    with open(path, "w", newline="") as f:
        csv.writer(f).writerows(rows)
    proc = cli([path])
    assert proc.returncode == 1
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["by_check"]["s.no"] == 2

    legacy = tmp_path / "legacy.csv"
    with open(legacy, "w", newline="") as f:
        csv.writer(f).writerows([qa.BATCH_HEADER, CLEAN])
    proc = cli([legacy])
    assert proc.returncode == 0
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["overall"] == "WARN" and summary["result"] == "OPEN-MAJOR"
    assert summary["by_check"]["s.no-missing"] == 1
    annotated = list(csv.reader(open(tmp_path / "legacy_qa_final.csv")))
    assert annotated[0] == ["qa_comment"] + qa.BATCH_HEADER


def test_summary_records_selftest_and_honest_scope(tmp_path):
    report = write_report(tmp_path / "r.csv", [CLEAN])
    proc = cli([report])
    assert proc.returncode == 0
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    expected = json.loads((Path(FIXTURES) / "expected_findings.json").read_text())
    seed_count = sum(len(v) for v in expected.values())
    assert summary["selftest"].startswith("PASS (%d/%d exact" % (seed_count, seed_count))
    assert summary["audit_scope"] == "mechanical-only"
    assert summary["result"] == "PASS-MECHANICAL-ONLY"
    probe = tmp_path / "live.csv"; _write_probe(probe, [CLEAN])
    assert cli([report, "--probe", probe]).returncode == 0
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["audit_scope"] == "sampled-live"
    assert summary["result"] == "PASS-SAMPLED-LIVE"


def test_removed_requires_readable_reason(tmp_path):
    for status in ("REMOVED", "REMOVED ()", "REMOVED (123)"):
        row = [status, CLEAN[1], "", "", ""]
        findings, _ = run([row], tmp_path)
        assert any(f["check"] == "removed-reason" for f in findings), status
    row = ["REMOVED (non-production: staging)", CLEAN[1], "", "", ""]
    findings, _ = run([row], tmp_path)
    assert not any(f["check"] == "removed-reason" for f in findings)


def test_all_annotated_and_findings_cells_are_sanitized(tmp_path):
    row = list(CLEAN)
    row[1] = "=HYPERLINK(\"https://evil.example\")"
    row[2] = "=2+2"
    report = write_report(tmp_path / "r.csv", [row])
    proc = cli([report])
    assert proc.returncode == 1
    for output in (tmp_path / "r_qa_final.csv", tmp_path / "r_qa_findings.csv"):
        for record in csv.reader(open(output)):
            for cell in record:
                assert not cell.startswith(("=", "+", "-", "@", "\t", "\r", "\n"))


def test_utf8_bom_input_is_accepted(tmp_path):
    path = tmp_path / "bom.csv"
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([HEADER, ["1"] + CLEAN])
    proc = cli([path])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads((tmp_path / "qa_summary.json").read_text())["overall"] == "PASS"


def test_annotated_output_preserves_raw_cells_and_flags_whitespace(tmp_path):
    row = [" OPEN ", " https://a.example.dev/mcp ", " Alpha MCP ",
           " Official ", " Developer and Coding Tools "]
    report = write_report(tmp_path / "r.csv", [row])
    proc = cli([report])
    assert proc.returncode == 1
    annotated = list(csv.reader(open(tmp_path / "r_qa_final.csv")))
    # S.No and all five source cells are byte-for-byte values after CSV parsing.
    assert annotated[1][0] == "1"
    assert annotated[1][2:] == row
    summary = json.loads((tmp_path / "qa_summary.json").read_text())
    assert summary["by_check"]["value-whitespace"] == 1
    assert summary["by_check"]["name-suffix"] == 1


def test_double_space_before_mcp_is_rejected_without_repair(tmp_path):
    row = list(CLEAN); row[2] = "Alpha  MCP"
    findings, _ = run([row], tmp_path)
    assert any(f["check"] == "name-suffix" for f in findings)
    assert not any(f["check"] == "value-whitespace" for f in findings)


def test_invalid_utf8_is_usage_error_not_replacement(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_bytes(b"S.No,endpoint_status,endpoint_url,name,distribution,category\n"
                     b"1,OPEN,https://a.example.dev/mcp,\xff,Official,Developer and Coding Tools\n")
    proc = cli([path])
    assert proc.returncode == 2
    assert "codec" in proc.stderr.lower() or "utf-8" in proc.stderr.lower()
    assert not (tmp_path / "bad_qa_final.csv").exists()


def test_master_file_kinds_and_bidirectional_placement(tmp_path):
    assert qa._file_kind("run1_master.csv") == "active"
    assert qa._file_kind("Endpoint_identity_master.csv") == "active"
    assert qa._file_kind("run1_master_inactive.csv") == "inactive"
    assert qa._file_kind("Endpoint_identity_master_inactive.csv") == "inactive"
    dead = ["DEAD (DNS NXDOMAIN)", CLEAN[1], "", "", ""]
    findings, _ = run([dead], tmp_path)
    # run() uses report.csv; invoke explicitly with the master filename.
    findings = []
    rows = qa.check_file(write_report(tmp_path / "run1_master.csv", [dead]), findings)
    qa.qa_rows(rows, findings, "run1_master.csv", None)
    assert any(f["check"] == "file-placement" for f in findings)
    findings = []
    rows = qa.check_file(write_report(tmp_path / "run1_master_inactive.csv", [CLEAN]), findings)
    qa.qa_rows(rows, findings, "run1_master_inactive.csv", None)
    assert any(f["check"] == "file-placement" for f in findings)


def test_recursive_run_discovery_prefers_master_pair_over_batches(tmp_path):
    run = tmp_path / "run1"; run.mkdir()
    bad = list(CLEAN); bad[2] = "Bad; Name MCP"
    write_report(run / "batch1_active.csv", [bad])
    write_report(run / "run1_master.csv", [CLEAN])
    inactive = ["DEAD (DNS NXDOMAIN)", "https://dead.example.dev/mcp", "", "", ""]
    write_report(run / "run1_master_inactive.csv", [inactive])
    discovered = qa.discover_files(str(tmp_path))
    assert [os.path.basename(x) for x in discovered] == [
        "run1_master.csv", "run1_master_inactive.csv"]
    proc = cli([tmp_path])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (run / "batch1_active_qa_final.csv").exists()
    assert (run / "qa" / "run1_master_qa_final.csv").exists()
    assert not (run / "run1_master_qa_final.csv").exists()


def test_active_inactive_master_drift_is_detected(tmp_path):
    run = tmp_path / "run1"; run.mkdir()
    write_report(run / "run1_master.csv", [CLEAN])
    dead = ["DEAD (DNS NXDOMAIN)", CLEAN[1], "", "", ""]
    write_report(run / "run1_master_inactive.csv", [dead])
    proc = cli([tmp_path])
    assert proc.returncode == 0
    summary = json.loads((run / "qa" / "run1_master_qa_summary.json").read_text())
    assert summary["by_check"]["cross-file-drift"] == 1
    assert "cross-file-dup-url" not in summary["by_check"]


def test_url_key_retains_port_and_credentials_are_invalid(tmp_path):
    other = list(CLEAN); other[1] = "https://a.example.dev:8443/mcp"
    findings, _ = run([CLEAN, other], tmp_path)
    assert any(f["check"] == "dup-name" for f in findings)
    assert not any(f["check"] == "dup-role-alias" for f in findings)
    for url in ("https://user@a.example.dev/mcp",
                "https://user:secret@a.example.dev/mcp",
                "https://:secret@a.example.dev/mcp"):
        row = list(CLEAN); row[1] = url
        findings, rows = run([row], tmp_path)
        assert any(f["check"] == "endpoint-url-invalid" for f in findings)
        assert not qa.probe_eligible(rows[0])


@pytest.mark.parametrize("cls", [
    "WAF-BLOCKED", "RATE-LIMITED", "UNREACHABLE", "TEMPORARILY DOWN", "DEAD"])
def test_every_inactive_class_requires_readable_reason(tmp_path, cls):
    for status in (cls, cls + " ()", cls + " (123)"):
        row = [status, CLEAN[1], "", "", ""]
        if not status.startswith("DEAD"):
            row[2:] = [CLEAN[2], CLEAN[3], CLEAN[4]]
        findings, _ = run([row], tmp_path)
        assert any(f["check"] == "inactive-reason" for f in findings), status
    status = cls + " (vendor gateway unavailable)"
    row = [status, CLEAN[1], "", "", ""]
    if cls != "DEAD":
        row[2:] = [CLEAN[2], CLEAN[3], CLEAN[4]]
    findings, _ = run([row], tmp_path)
    assert not any(f["check"] == "inactive-reason" for f in findings)


def test_historical_runs_are_not_active_inactive_drift(tmp_path):
    """An intentional later re-probe may move a URL between run folders."""
    url = CLEAN[1]
    for run, status in (("run1", "OPEN"),
                        ("run2", "TEMPORARILY DOWN (gateway unavailable)")):
        directory = tmp_path / run
        directory.mkdir()
        row = list(CLEAN)
        row[0] = status
        write_report(directory / (run + "_master.csv"),
                     [row] if status == "OPEN" else [])
        write_report(directory / (run + "_master_inactive.csv"),
                     [] if status == "OPEN" else [row])
    proc = cli([tmp_path])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    findings = []
    for path in tmp_path.rglob("*_qa_findings.csv"):
        findings.extend(csv.DictReader(open(path, newline="")))
    assert not any(f["check"] == "cross-file-drift" for f in findings)


def test_combined_run_master_is_an_active_report(tmp_path):
    path = write_report(tmp_path / "Endpoint_identity_run1-2-3_master.csv",
                        [["DEAD (DNS NXDOMAIN)", CLEAN[1], "", "", ""]])
    # Exercise the real filename, not the generic report.csv used by run().
    findings = []
    rows = qa.check_file(path, findings)
    qa.qa_rows(rows, findings, path, None)
    assert any(f["check"] == "file-placement" for f in findings)


def test_run_validation_handoff_supersedes_raw_active_master(tmp_path):
    run = tmp_path / "run3"
    run.mkdir()
    bad = list(CLEAN); bad[2] = "Bad; Name MCP"
    write_report(run / "batch1_active.csv", [bad])
    write_report(run / "run3_master.csv", [bad])
    write_report(run / "run3_master_inactive.csv", [])
    (run / "validation").mkdir()
    write_report(run / "validation" / "run3_master_final_validated.csv", [CLEAN])
    (run / "validation" / "run3_master_review_needed.csv").write_text(
        "status,priority,issue\n")

    discovered = qa.discover_files(str(run))
    assert [os.path.basename(path) for path in discovered] == [
        "run3_master_inactive.csv", "run3_master_final_validated.csv"]
    proc = cli([run])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    qa_dir = run / "qa"
    assert (qa_dir / "run3_master_qa_final.csv").exists()
    assert (qa_dir / "run3_master_qa_findings.csv").exists()
    summary = json.loads((qa_dir / "run3_master_qa_summary.json").read_text())
    assert summary["input"] == "run3_master_final_validated.csv"
    assert summary["overall"] == "PASS"
    assert not (run / "run3_master_qa_final.csv").exists()
    assert not (run / "batch1_active_qa_final.csv").exists()


def test_final_active_and_raw_inactive_are_run_companions(tmp_path):
    run = tmp_path / "run2"
    run.mkdir()
    write_report(run / "run2_master.csv", [CLEAN])
    dead = ["DEAD (DNS NXDOMAIN)", CLEAN[1], "", "", ""]
    write_report(run / "run2_master_inactive.csv", [dead])
    (run / "validation").mkdir()
    write_report(run / "validation" / "run2_master_final_validated.csv", [CLEAN])

    proc = cli([run])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    summary = json.loads((run / "qa" / "run2_master_qa_summary.json").read_text())
    assert summary["by_check"]["cross-file-drift"] == 1


def test_direct_run_batch_is_rejected_without_qa_artifacts(tmp_path):
    run = tmp_path / "run3"
    run.mkdir()
    batch = write_report(run / "batch1_active.csv", [CLEAN])
    proc = cli([batch])
    assert proc.returncode == 2
    assert "researcher-only" in proc.stderr
    assert not (run / "qa" / "batch1_active_qa_final.csv").exists()
    assert not (run / "batch1_active_qa_final.csv").exists()
