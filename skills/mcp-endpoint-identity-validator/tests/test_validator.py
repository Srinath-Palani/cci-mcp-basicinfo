"""Dedicated no-network regressions for the identity validator workflow."""

import csv
import importlib.util
import json
from pathlib import Path
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


validate = load("validate")
sys.modules["validate"] = validate
live_probe = load("live_probe")
build = load("build_deliverables")

HEADER = ["S.No", "endpoint_status", "endpoint_url", "name",
          "distribution", "category"]
CLEAN = ["OPEN", "https://a.example.dev/mcp", "Alpha MCP", "Official",
         "Developer and Coding Tools"]
INIT = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
    "protocolVersion": "2025-11-25",
    "serverInfo": {"name": "example", "version": "1"},
}})


def write_report(path, rows, s_no=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER if s_no else HEADER[1:])
        for i, row in enumerate(rows, 1):
            writer.writerow(([i] if s_no else []) + row)
    return path


def write_probe(path, rows):
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["endpoint_url", "live_status", "fingerprint", "final_url"])
        for row in rows:
            writer.writerow(row)
    return path


@pytest.fixture(autouse=True)
def reset_validator_globals():
    validate._handoff = False
    validate._name_verdicts = {}
    validate._resolved = {}
    yield
    validate._handoff = False
    validate._name_verdicts = {}
    validate._resolved = {}


def test_clean_canonical_row(tmp_path):
    path = write_report(tmp_path / "batch_active.csv", [CLEAN])
    defects, reviews = validate.validate_batch(str(path))
    assert defects == []
    assert reviews == []


def test_url_case_and_query_case_are_not_exact_duplicates(tmp_path):
    other = ["OPEN", "https://a.example.dev/mcp?tools=a", "Beta MCP",
             "Official", "Developer and Coding Tools"]
    first = list(CLEAN)
    first[1] = "https://A.example.dev/MCP?tools=A"
    path = write_report(tmp_path / "batch_active.csv", [first, other])
    defects, _ = validate.validate_batch(str(path))
    assert not any(d.startswith("[dup-endpoint-url]") for d in defects)
    assert validate._norm_url(first[1]) != validate._norm_url(other[1])


def test_extra_row_cells_are_defects_not_silently_truncated(tmp_path):
    path = tmp_path / "batch_active.csv"
    path.write_text(",".join(HEADER) + "\n1," + ",".join(CLEAN) + ",unexpected\n")
    defects, _ = validate.validate_batch(str(path))
    assert any(d.startswith("[row-width]") for d in defects)


@pytest.mark.parametrize("name", ["Foo  MCP", " Foo MCP", "Foo MCP ",
                                  "Acme Model Context Protocol Tools"])
def test_exact_name_whitespace_suffix_and_protocol_exception(name):
    defects = []
    validate.check_name(name, defects, "row 2")
    assert defects


def test_exact_protocol_name_is_the_only_protocol_exception():
    defects = []
    validate.check_name("Model Context Protocol", defects, "row 2")
    assert defects == []


def test_technical_dag_pb_is_not_foreign_language():
    defects, reviews = [], []
    validate.check_name_quality("CIDv1 Dag-pb Codec Prefix MCP",
                                "https://a.example.dev/mcp", defects, reviews, "row 2")
    assert not any(d.startswith("[name-language]") for d in defects)


def test_active_master_placement_and_inactive_reason(tmp_path):
    dead = ["DEAD", "https://dead.example.dev/mcp", "", "", ""]
    path = write_report(tmp_path / "run1_master.csv", [dead])
    defects, _ = validate.validate_batch(str(path))
    assert any(d.startswith("[status-file-placement]") for d in defects)
    assert any(d.startswith("[status-reason]") for d in defects)


def test_active_row_in_inactive_master_fails(tmp_path):
    path = write_report(tmp_path / "run1_master_inactive.csv", [CLEAN])
    defects, _ = validate.validate_batch(str(path))
    assert any(d.startswith("[status-file-placement]") for d in defects)


def test_combined_run_master_is_active(tmp_path):
    dead = ["DEAD (DNS NXDOMAIN)", "https://dead.example.dev/mcp", "", "", ""]
    path = write_report(tmp_path / "Endpoint_identity_run1-2-3_master.csv", [dead])
    defects, _ = validate.validate_batch(str(path))
    assert any(d.startswith("[status-file-placement]") for d in defects)


def test_handoff_requires_serial_and_structured_name_verdict(tmp_path):
    validate._handoff = True
    path = write_report(tmp_path / "report.csv", [CLEAN], s_no=False)
    defects, _ = validate.validate_batch(str(path))
    assert any(d.startswith("[header-serial-required]") for d in defects)
    assert any(d.startswith("[name-verdict-missing]") for d in defects)


def test_recursive_inventory_prefers_run_masters_over_batches(tmp_path):
    run = tmp_path / "run1"
    write_report(run / "batch1_active.csv", [CLEAN])
    write_report(run / "batch1_inactive.csv", [])
    write_report(run / "run1_master.csv", [CLEAN])
    write_report(run / "run1_master_inactive.csv", [])
    found = validate.discover_reports(str(tmp_path))
    assert [Path(p).name for p in found] == [
        "run1_master.csv", "run1_master_inactive.csv"]


def test_header_only_inactive_companions_are_not_duplicate_files(tmp_path):
    run = tmp_path / "run1"
    for i in (1, 2):
        row = list(CLEAN)
        row[1] = "https://%d.example.dev/mcp" % i
        row[2] = "Server %d MCP" % i
        write_report(run / ("batch%d_active.csv" % i), [row])
        write_report(run / ("batch%d_inactive.csv" % i), [])
    assert validate.check_cross_file([
        str(run / "batch1_active.csv"), str(run / "batch1_inactive.csv"),
        str(run / "batch2_active.csv"), str(run / "batch2_inactive.csv")]) == []


def test_help_is_successful(capsys):
    assert validate.main(["--help"]) == 0
    assert "Usage:" in capsys.readouterr().out


@pytest.mark.parametrize("url", ["N/A", "stdio", "/relative/mcp",
                                 "ftp://example.com/mcp",
                                 "https://user:secret@example.com/mcp"])
def test_only_uncredentialed_absolute_http_urls(url):
    defects = []
    validate.check_endpoint_url(url, defects, "row 2")
    assert any(d.startswith("[endpoint-invalid]") for d in defects)


@pytest.mark.parametrize("status,body,expected", [
    (200, "<html>REST API</html>", "DEAD"),
    (200, '{"error":{"code":"challenge"}}', "WAF-BLOCKED"),
    (400, '{"jsonrpc":"2.0","error":{"message":"OAuth authorization is required"}}',
     "OAUTH-GATED"),
    (400, '{"jsonrpc":"2.0","error":{"message":"key missing, invalid or expired"}}',
     "KEY-GATED"),
    (403, '{"jsonrpc":"2.0","error":{"message":"authentication required"}}',
     "KEY-GATED"),
    (408, "", "UNREACHABLE"),
    (402, "", "KEY-GATED"),
    (429, "", "RATE-LIMITED"),
    (503, "", "TEMPORARILY DOWN"),
])
def test_live_classification_matrix(status, body, expected):
    assert live_probe.classify(status, None, body) == expected


def test_valid_initialize_200_is_open():
    assert live_probe.classify(200, None, INIT) == "OPEN"


def test_405_alone_is_not_open():
    assert live_probe.classify(405, None, "") != "OPEN"


def response(status, body="", location=None, session=None):
    headers = {}
    if location:
        headers["location"] = location
    if session:
        headers["mcp-session-id"] = session
    return {"status": status, "headers": headers, "body": body}


def test_redirect_preserves_input_and_validates_target(monkeypatch):
    calls = []

    def fake_request(url, body=None, headers=None, timeout=0):
        calls.append(url)
        if len(calls) == 1:
            return response(302, location="https://cdn.example.dev/mcp")
        return response(200, INIT)

    monkeypatch.setattr(live_probe, "ssrf_ok", lambda url: True)
    monkeypatch.setattr(live_probe, "_request", fake_request)
    result = live_probe.probe("https://origin.example.dev/mcp")
    assert result["class"] == "OPEN"
    assert result["url"] == "https://origin.example.dev/mcp"
    assert result["final_url"] == "https://cdn.example.dev/mcp"


def test_redirect_to_private_target_is_blocked_before_request(monkeypatch):
    calls = []

    def fake_request(url, body=None, headers=None, timeout=0):
        calls.append(url)
        return response(302, location="http://127.0.0.1/mcp")

    monkeypatch.setattr(live_probe, "ssrf_ok",
                        lambda url: not url.startswith("http://127.0.0.1"))
    monkeypatch.setattr(live_probe, "_request", fake_request)
    result = live_probe.probe("https://public.example.dev/mcp")
    assert result["class"] == "BLOCKED-SSRF"
    assert calls == ["https://public.example.dev/mcp"]


def test_live_root_mount_does_not_prove_failed_input(monkeypatch):
    monkeypatch.setattr(live_probe, "ssrf_ok", lambda url: True)

    def fake_request(url, body=None, headers=None, timeout=0):
        if url == "https://public.example.dev/mcp" and body is not None:
            return response(200, INIT)
        return response(404, "not found")

    result = live_probe.probe("https://public.example.dev/nonexistent")
    assert result["class"] != "OPEN"


def test_tools_fingerprint_paginates_next_cursor(monkeypatch):
    monkeypatch.setattr(live_probe, "ssrf_ok", lambda url: True)
    tool_calls = []
    request_calls = []

    def fake_request(url, body=None, headers=None, timeout=0):
        request_calls.append((url, body))
        if body and body.get("method") == "initialize":
            return response(200, INIT, session="s")
        if body and body.get("method") == "tools/list":
            tool_calls.append(body)
            if body.get("params", {}).get("cursor") == "next":
                return response(200, json.dumps({"jsonrpc": "2.0", "id": 2,
                    "result": {"tools": [{"name": "b", "inputSchema": {}}]}}))
            return response(200, json.dumps({"jsonrpc": "2.0", "id": 2,
                "result": {"tools": [{"name": "a", "inputSchema": {}}],
                           "nextCursor": "next"}}))
        return response(200, "")

    monkeypatch.setattr(live_probe, "_request", fake_request)
    result = live_probe.probe("https://a.example.dev/mcp", want_fingerprint=True)
    assert result["tool_count"] == 2, (result, request_calls)
    assert result["fingerprint"]
    assert len(tool_calls) == 2


def test_temporarily_down_is_retried_and_recovery_matched(tmp_path, monkeypatch):
    path = write_report(tmp_path / "batch_active.csv", [CLEAN])
    calls = []

    def fake_probe(url, fingerprint=False, timeout=0):
        calls.append(timeout)
        recovered = len(calls) == 2
        return {"url": url, "final_url": url,
                "class": "OPEN" if recovered else "TEMPORARILY DOWN",
                "http": 200 if recovered else 503, "detail": ""}

    monkeypatch.setattr(live_probe, "probe", fake_probe)
    out = tmp_path / "probe.csv"
    assert live_probe.main([str(path), "--csv", str(out), "--workers", "1"]) == 0
    assert len(calls) == 2
    rows = list(csv.DictReader(open(out, newline="")))
    assert rows[0]["live_status"] == "OPEN"
    assert rows[0]["match"] == "yes"


def test_probe_output_cannot_overwrite_input(tmp_path, monkeypatch):
    path = write_report(tmp_path / "batch_active.csv", [CLEAN])
    before = path.read_bytes()
    monkeypatch.setattr(live_probe, "probe",
                        lambda *a, **k: pytest.fail("probe ran before alias guard"))
    assert live_probe.main([str(path), "--csv", str(path)]) == 2
    assert path.read_bytes() == before


def test_singleton_probe_dead_leaves_final_and_is_logged(tmp_path):
    path = write_report(tmp_path / "batch_active.csv", [CLEAN])
    probe = write_probe(tmp_path / "probe.csv", [[CLEAN[1], "DEAD", "", CLEAN[1]]])
    assert build.main([str(path), "--probe", str(probe)]) == 0
    final = list(csv.DictReader(open(tmp_path / "batch_active_final_validated.csv")))
    review = list(csv.DictReader(open(tmp_path / "batch_active_review_needed.csv")))
    assert final == []
    assert any(r["status"] == "REMOVED-DEAD" for r in review)


def test_unrelated_role_paths_are_open_review_not_proven_alias(tmp_path):
    rows = [CLEAN,
            ["OPEN", "https://a.example.dev/beta/connect", "Alpha MCP",
             "Official", "Developer and Coding Tools"]]
    rows[0] = list(CLEAN)
    rows[0][1] = "https://a.example.dev/alpha/mcp"
    path = write_report(tmp_path / "batch_active.csv", rows)
    probe = write_probe(tmp_path / "probe.csv",
                        [[r[1], "OPEN", "", r[1]] for r in rows])
    assert build.main([str(path), "--probe", str(probe)]) == 0
    review = list(csv.DictReader(open(tmp_path / "batch_active_review_needed.csv")))
    unresolved = [r for r in review if r["issue"] == "DUPLICATE-NAME-UNVERIFIED"]
    assert unresolved and unresolved[0]["status"] == "OPEN-REVIEW"
    assert not any("DUPLICATE-CONNECT" in r["issue"] for r in review)


def test_dead_status_move_blanks_attributes_in_inactive_row(tmp_path):
    path = write_report(tmp_path / "batch_active.csv", [CLEAN])
    fixes = tmp_path / "fixes.csv"
    with open(fixes, "w", newline="") as f:
        csv.writer(f).writerows([["endpoint_url", "new_status"],
                                 [CLEAN[1], "DEAD (404 not found)"]])
    assert build.main([str(path), "--status-fixes", str(fixes)]) == 0
    review = list(csv.DictReader(open(tmp_path / "batch_active_review_needed.csv")))
    moved = next(r for r in review if r["status"] == "MOVED-INACTIVE")
    inactive_row = next(csv.reader([moved["detail"].split(" as: ", 1)[1]]))
    assert inactive_row[0] == "DEAD (404 not found)"
    assert inactive_row[2:] == ["", "", ""]


@pytest.mark.parametrize("option,value", [
    ("--name-fixes", "not a valid name"),
    ("--status-fixes", "NOT-A-STATUS"),
])
def test_invalid_fixes_are_rejected_before_output(tmp_path, option, value):
    path = write_report(tmp_path / "batch_active.csv", [CLEAN])
    fixes = tmp_path / "fixes.csv"
    field = "new_name" if option == "--name-fixes" else "new_status"
    with open(fixes, "w", newline="") as f:
        csv.writer(f).writerows([["endpoint_url", field], [CLEAN[1], value]])
    with pytest.raises(SystemExit) as exc:
        build.main([str(path), option, str(fixes)])
    assert exc.value.code == 2
    assert not (tmp_path / "batch_active_final_validated.csv").exists()
    assert not (tmp_path / "batch_active_review_needed.csv").exists()


def test_builder_preserves_case_distinct_urls(tmp_path):
    other = ["OPEN", "https://a.example.dev/mcp?tools=a", "Beta MCP",
             "Official", "Developer and Coding Tools"]
    first = list(CLEAN)
    first[1] = "https://A.example.dev/MCP?tools=A"
    path = write_report(tmp_path / "batch_active.csv", [first, other])
    assert build.main([str(path)]) == 0
    final = list(csv.DictReader(open(tmp_path / "batch_active_final_validated.csv")))
    assert len(final) == 2


def test_role_shape_without_fingerprint_is_not_auto_merged(tmp_path):
    rows = [CLEAN,
            ["OPEN", "https://a.example.dev/x/connect", "Alpha MCP",
             "Official", "Developer and Coding Tools"]]
    rows[0] = list(CLEAN)
    rows[0][1] = "https://a.example.dev/x/mcp"
    path = write_report(tmp_path / "batch_active.csv", rows)
    probe = write_probe(tmp_path / "probe.csv",
                        [[r[1], "OPEN", "", r[1]] for r in rows])
    assert build.main([str(path), "--probe", str(probe)]) == 0
    review = list(csv.DictReader(open(tmp_path / "batch_active_review_needed.csv")))
    assert any(r["issue"] == "DUPLICATE-NAME-UNVERIFIED" and
               r["status"] == "OPEN-REVIEW" for r in review)
    assert not any(r["status"] == "REMOVED-DUPLICATE" for r in review)


def test_complete_identical_fingerprint_can_resolve_role_alias(tmp_path):
    rows = [CLEAN,
            ["OPEN", "https://a.example.dev/x/connect", "Alpha MCP",
             "Official", "Developer and Coding Tools"]]
    rows[0] = list(CLEAN)
    rows[0][1] = "https://a.example.dev/x/mcp"
    path = write_report(tmp_path / "batch_active.csv", rows)
    probe = write_probe(tmp_path / "probe.csv",
                        [[r[1], "OPEN", "same-full-fingerprint", r[1]] for r in rows])
    assert build.main([str(path), "--probe", str(probe)]) == 0
    review = list(csv.DictReader(open(tmp_path / "batch_active_review_needed.csv")))
    assert any(r["status"] == "REMOVED-DUPLICATE" and
               "identical complete tools/list" in r["issue"] for r in review)


def test_different_name_connect_mount_is_open_review_not_auto_merge(tmp_path):
    other = ["OPEN", "https://a.example.dev/x/connect", "Alpha Free MCP",
             "Official", "Developer and Coding Tools"]
    first = list(CLEAN)
    first[1] = "https://a.example.dev/x/mcp"
    path = write_report(tmp_path / "batch_active.csv", [first, other])
    assert build.main([str(path)]) == 0
    review = list(csv.DictReader(open(tmp_path / "batch_active_review_needed.csv")))
    assert any(r["issue"].startswith("ROLE-PATH-ALIAS-") and
               r["status"] == "OPEN-REVIEW" for r in review)
    assert not any(r["status"] == "REMOVED-DUPLICATE" for r in review)


def test_probe_class_with_reason_still_marks_review_row_active(tmp_path):
    path = write_report(tmp_path / "batch_active.csv", [CLEAN])
    probe = write_probe(tmp_path / "probe.csv",
                        [[CLEAN[1], "OPEN (negotiated)", "", CLEAN[1]]])
    drops = tmp_path / "drops.csv"
    with open(drops, "w", newline="") as f:
        csv.writer(f).writerows([["endpoint_url", "reason"],
                                 [CLEAN[1], "explicit test decision"]])
    assert build.main([str(path), "--probe", str(probe), "--drop", str(drops)]) == 0
    review = list(csv.DictReader(open(tmp_path / "batch_active_review_needed.csv")))
    assert review[0]["active"] == "ACTIVE"


def test_run_directory_builds_one_master_handoff_in_validation(tmp_path):
    run = tmp_path / "run3"
    write_report(run / "batch1_active.csv", [CLEAN])
    write_report(run / "batch1_inactive.csv", [])
    master = write_report(run / "run3_master.csv", [CLEAN])
    write_report(run / "run3_master_inactive.csv", [])
    before = master.read_bytes()

    assert build.main([str(run)]) == 0

    validation = run / "validation"
    assert (validation / "run3_master_final_validated.csv").exists()
    assert (validation / "run3_master_review_needed.csv").exists()
    assert not (run / "batch1_active_final_validated.csv").exists()
    assert not (run / "run3_master_final_validated.csv").exists()
    assert master.read_bytes() == before


def test_run_master_file_defaults_to_validation_subfolder(tmp_path):
    run = tmp_path / "run4"
    master = write_report(run / "run4_master.csv", [CLEAN])
    assert build.main([str(master)]) == 0
    assert (run / "validation" / "run4_master_final_validated.csv").exists()


def test_report_root_is_not_a_multi_run_handoff_input(tmp_path):
    for number in (1, 2):
        write_report(tmp_path / ("run%d" % number) /
                     ("run%d_master.csv" % number), [CLEAN])
    with pytest.raises(SystemExit) as exc:
        build.main([str(tmp_path)])
    assert exc.value.code == 2
    assert not list(tmp_path.rglob("*_final_validated.csv"))


def test_direct_run_batch_cannot_create_a_handoff(tmp_path):
    batch = write_report(tmp_path / "run3" / "batch1_active.csv", [CLEAN])
    with pytest.raises(SystemExit) as exc:
        build.main([str(batch)])
    assert exc.value.code == 2
    assert not (tmp_path / "run3" / "batch1_active_final_validated.csv").exists()
