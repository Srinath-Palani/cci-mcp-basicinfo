#!/usr/bin/env python3
"""End-to-end regressions for repeat-safe endpoint-identity rendering."""

import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "render_batch.py"
HEADER = ["S.No", "endpoint_status", "endpoint_url", "name", "distribution", "category"]


def row(url, name="FluxIQ MCP", status="OPEN", source_title=None):
    dead = status.startswith("DEAD")
    return {
        "endpoint_status": status,
        "endpoint_url": url,
        "name": "" if dead else name,
        "distribution": "" if dead else "Official",
        "category": "" if dead else "Data and Information Retrieval",
        "name_source_title": source_title or name,
        "name_source_language": "English",
        "name_english_rendering": name,
        "name_brand_tokens": [name.split()[0]],
    }


def invoke(tmp_path, rows, *args):
    root = tmp_path / "report"
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    rows_path = work / "rows.json"
    rows_path.write_text(json.dumps(rows))
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(rows_path), "--root", str(root), *args],
        cwd=tmp_path, capture_output=True, text=True, check=False,
    )


def read_csv(path):
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == HEADER
        return list(reader)


def tree_hashes(root):
    if not root.exists():
        return {}
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*")) if p.is_file()
    }


def test_initial_render_preserves_layout_headers_and_serials(tmp_path):
    rows = [row("https://one.example/mcp", "One MCP"),
            row("https://dead.example/mcp", status="DEAD (DNS NXDOMAIN)")]
    result = invoke(tmp_path, rows, "--run-dir", "run1")
    assert result.returncode == 0, result.stderr
    root = tmp_path / "report"
    assert sorted(tree_hashes(root)) == [
        "run1/batch1_active.csv", "run1/batch1_inactive.csv",
        "run1/run1_master.csv", "run1/run1_master_inactive.csv",
    ]
    active = read_csv(root / "run1" / "batch1_active.csv")
    inactive = read_csv(root / "run1" / "batch1_inactive.csv")
    assert active[0]["S.No"] == "1"
    assert active[0]["name"] == "One MCP"
    assert inactive[0]["endpoint_status"] == "DEAD (Domain no longer exists, DNS lookup failed)"
    assert inactive[0]["name"] == ""


def test_same_run_exact_repeat_writes_nothing(tmp_path):
    rows = [row("https://one.example/mcp", "One MCP"),
            row("https://two.example/mcp", "Two MCP")]
    assert invoke(tmp_path, rows, "--run-dir", "run1").returncode == 0
    root = tmp_path / "report"
    before = tree_hashes(root)
    result = invoke(tmp_path, rows, "--run-dir", "run1")
    assert result.returncode == 2
    assert "endpoint set already rendered in run1/batch1" in result.stderr
    assert "No files were written" in result.stderr
    assert not (root / "run1" / "batch2_active.csv").exists()
    assert tree_hashes(root) == before


def test_auto_new_run_exact_repeat_writes_nothing(tmp_path):
    rows = [row("https://one.example/mcp", "One MCP")]
    assert invoke(tmp_path, rows).returncode == 0
    root = tmp_path / "report"
    before = tree_hashes(root)
    result = invoke(tmp_path, rows)
    assert result.returncode == 2
    assert "run1/batch1" in result.stderr
    assert not (root / "run2").exists()
    assert tree_hashes(root) == before


def test_reordered_and_evidence_only_repeat_is_unchanged(tmp_path):
    rows = [row("https://one.example/mcp", "One MCP"),
            row("https://two.example/mcp", "Two MCP")]
    assert invoke(tmp_path, rows, "--run-dir", "run1").returncode == 0
    changed_evidence = [
        row("https://two.example/mcp", "Two MCP", source_title="Two vendor documentation"),
        row("https://one.example/mcp", "One MCP", source_title="One vendor documentation"),
    ]
    result = invoke(tmp_path, changed_evidence)
    assert result.returncode == 2
    assert "The payload is unchanged" in result.stderr
    assert not (tmp_path / "report" / "run2").exists()


def test_changed_same_set_cannot_append_parallel_batch(tmp_path):
    original = [row("https://fluxiq.example/api/mcp", "FluxIQ Agent MCP")]
    corrected = [row("https://fluxiq.example/api/mcp", "FluxIQ MCP")]
    assert invoke(tmp_path, original, "--run-dir", "run1").returncode == 0
    root = tmp_path / "report"
    before = tree_hashes(root)
    result = invoke(tmp_path, corrected, "--run-dir", "run1")
    assert result.returncode == 2
    assert "The researched values have changed" in result.stderr
    assert "--batch-no 1 --overwrite" in result.stderr
    assert not (root / "run1" / "batch2_active.csv").exists()
    assert tree_hashes(root) == before


def test_explicit_overwrite_corrects_batch_and_master(tmp_path):
    original = [row("https://fluxiq.example/api/mcp", "FluxIQ Agent MCP")]
    corrected = [row("https://fluxiq.example/api/mcp", "FluxIQ MCP")]
    assert invoke(tmp_path, original, "--run-dir", "run1").returncode == 0
    result = invoke(tmp_path, corrected, "--run-dir", "run1", "--batch-no", "1", "--overwrite")
    assert result.returncode == 0, result.stderr
    root = tmp_path / "report" / "run1"
    assert not (root / "batch2_active.csv").exists()
    assert read_csv(root / "batch1_active.csv")[0]["name"] == "FluxIQ MCP"
    assert read_csv(root / "run1_master.csv")[0]["name"] == "FluxIQ MCP"


def test_downloaded_five_endpoint_repeat_scenario(tmp_path):
    endpoints = [
        ("https://fluxiq.xyz/api/mcp", "FluxIQ Agent MCP"),
        ("https://mcp.hiveintelligence.xyz/mcp", "Hive Intelligence MCP"),
        ("https://loadbay.xyz/api/mcp", "Loadbay MCP"),
        ("https://0nmcp.com/api/mcp", "0nMCP"),
        ("https://mcp.0xarchive.io/mcp", "0xArchive MCP"),
    ]
    original = [row(url, name) for url, name in endpoints]
    assert invoke(tmp_path, original, "--run-dir", "run1").returncode == 0
    corrected = list(original)
    corrected[0] = row(endpoints[0][0], "FluxIQ MCP")
    result = invoke(tmp_path, corrected, "--run-dir", "run1", "--batch-no", "1", "--overwrite")
    assert result.returncode == 0, result.stderr

    root = tmp_path / "report"
    before = tree_hashes(root)
    repeat = invoke(tmp_path, corrected)
    assert repeat.returncode == 2
    assert not (root / "run2").exists()
    assert not (root / "run1" / "batch2_active.csv").exists()
    assert tree_hashes(root) == before
    master = read_csv(root / "run1" / "run1_master.csv")
    assert len(master) == 5
    assert master[0]["name"] == "FluxIQ MCP"


def test_unchanged_overwrite_is_rejected(tmp_path):
    rows = [row("https://one.example/mcp", "One MCP")]
    assert invoke(tmp_path, rows, "--run-dir", "run1").returncode == 0
    root = tmp_path / "report"
    before = tree_hashes(root)
    result = invoke(tmp_path, rows, "--run-dir", "run1", "--batch-no", "1", "--overwrite")
    assert result.returncode == 2
    assert "payload is unchanged" in result.stderr
    assert tree_hashes(root) == before


def test_overwrite_requires_explicit_existing_matching_target(tmp_path):
    rows = [row("https://one.example/mcp", "One MCP")]
    assert invoke(tmp_path, rows, "--run-dir", "run1").returncode == 0
    root = tmp_path / "report"
    before = tree_hashes(root)

    missing_args = invoke(tmp_path, rows, "--overwrite")
    assert missing_args.returncode == 2
    assert "requires explicit --run-dir" in missing_args.stderr

    missing_target = invoke(tmp_path, rows, "--run-dir", "run1", "--batch-no", "2", "--overwrite")
    assert missing_target.returncode == 2
    assert "requires an existing target" in missing_target.stderr

    different = [row("https://other.example/mcp", "Other MCP")]
    different_target = invoke(
        tmp_path, different, "--run-dir", "run1", "--batch-no", "1", "--overwrite")
    assert different_target.returncode == 2
    assert "different endpoint set" in different_target.stderr
    assert tree_hashes(root) == before


def test_existing_target_requires_overwrite_even_for_different_chunk(tmp_path):
    assert invoke(tmp_path, [row("https://one.example/mcp", "One MCP")],
                  "--run-dir", "run1").returncode == 0
    result = invoke(tmp_path, [row("https://two.example/mcp", "Two MCP")],
                    "--run-dir", "run1", "--batch-no", "1")
    assert result.returncode == 2
    assert "refusing to overwrite without --overwrite" in result.stderr
    assert read_csv(tmp_path / "report" / "run1" / "batch1_active.csv")[0]["name"] == "One MCP"


def test_allow_rerun_only_permits_a_new_run(tmp_path):
    rows = [row("https://one.example/mcp", "One MCP")]
    assert invoke(tmp_path, rows, "--run-dir", "run1").returncode == 0

    blocked = invoke(tmp_path, rows, "--run-dir", "run2")
    assert blocked.returncode == 2
    assert not (tmp_path / "report" / "run2").exists()

    allowed = invoke(tmp_path, rows, "--run-dir", "run2", "--allow-rerun")
    assert allowed.returncode == 0, allowed.stderr
    assert (tmp_path / "report" / "run2" / "batch1_active.csv").exists()

    existing = invoke(tmp_path, rows, "--run-dir", "run2", "--allow-rerun")
    assert existing.returncode == 2
    assert "requires a NEW run folder" in existing.stderr

    incompatible = invoke(tmp_path, rows, "--run-dir", "run2", "--batch-no", "1",
                          "--overwrite", "--allow-rerun")
    assert incompatible.returncode == 2
    assert "cannot be combined" in incompatible.stderr


def test_changed_reprobe_requires_allow_rerun_in_new_run(tmp_path):
    original = [row("https://one.example/mcp", "One MCP")]
    changed = [row("https://one.example/mcp", "One MCP", "TEMPORARILY DOWN (503)")]
    assert invoke(tmp_path, original, "--run-dir", "run1").returncode == 0
    blocked = invoke(tmp_path, changed, "--run-dir", "run2")
    assert blocked.returncode == 2
    assert "The researched values have changed" in blocked.stderr
    allowed = invoke(tmp_path, changed, "--run-dir", "run2", "--allow-rerun")
    assert allowed.returncode == 0, allowed.stderr
    assert read_csv(tmp_path / "report" / "run2" / "run2_master_inactive.csv")[0][
        "endpoint_status"].startswith("TEMPORARILY DOWN")


def test_distinct_and_partially_overlapping_chunks_append(tmp_path):
    first = [row("https://one.example/mcp", "One MCP"),
             row("https://two.example/mcp", "Two MCP")]
    second = [row("https://two.example/mcp", "Two MCP"),
              row("https://three.example/mcp", "Three MCP")]
    assert invoke(tmp_path, first, "--run-dir", "run1").returncode == 0
    result = invoke(tmp_path, second, "--run-dir", "run1")
    assert result.returncode == 0, result.stderr
    root = tmp_path / "report" / "run1"
    assert (root / "batch2_active.csv").exists()
    master = read_csv(root / "run1_master.csv")
    assert [r["endpoint_url"] for r in master] == [
        "https://one.example/mcp", "https://two.example/mcp", "https://three.example/mcp"]


def test_whole_run_repeat_is_detected_from_source_batches(tmp_path):
    first = [row("https://one.example/mcp", "One MCP"),
             row("https://two.example/mcp", "Two MCP")]
    second = [row("https://two.example/mcp", "Two MCP"),
              row("https://three.example/mcp", "Three MCP")]
    assert invoke(tmp_path, first, "--run-dir", "run1").returncode == 0
    assert invoke(tmp_path, second, "--run-dir", "run1").returncode == 0
    unique_union = first + [row("https://three.example/mcp", "Three MCP")]
    result = invoke(tmp_path, unique_union, "--run-dir", "run2")
    assert result.returncode == 2
    assert "run1 (all batches)" in result.stderr
    assert not (tmp_path / "report" / "run2").exists()


def test_derived_masters_alone_do_not_trigger_repeat_guard(tmp_path):
    root = tmp_path / "report"
    historical = root / "run9"
    historical.mkdir(parents=True)
    rows = [row("https://one.example/mcp", "One MCP")]
    with (historical / "run9_master.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerow([1, "OPEN", rows[0]["endpoint_url"], "One MCP", "Official",
                         "Data and Information Retrieval"])
    result = invoke(tmp_path, rows, "--run-dir", "run1")
    assert result.returncode == 0, result.stderr
    assert (root / "run1" / "batch1_active.csv").exists()


def test_active_to_inactive_correction_removes_stale_master_row(tmp_path):
    original = [row("https://one.example/mcp", "One MCP")]
    corrected = [row("https://one.example/mcp", "One MCP", "TEMPORARILY DOWN (503)")]
    assert invoke(tmp_path, original, "--run-dir", "run1").returncode == 0
    result = invoke(tmp_path, corrected, "--run-dir", "run1", "--batch-no", "1", "--overwrite")
    assert result.returncode == 0, result.stderr
    root = tmp_path / "report" / "run1"
    assert read_csv(root / "batch1_active.csv") == []
    assert len(read_csv(root / "batch1_inactive.csv")) == 1
    assert read_csv(root / "run1_master.csv") == []
    assert len(read_csv(root / "run1_master_inactive.csv")) == 1


def test_incomplete_existing_batch_pair_fails_before_writes(tmp_path):
    rows = [row("https://one.example/mcp", "One MCP")]
    assert invoke(tmp_path, rows, "--run-dir", "run1").returncode == 0
    root = tmp_path / "report"
    (root / "run1" / "batch1_inactive.csv").unlink()
    before = tree_hashes(root)
    result = invoke(tmp_path, [row("https://two.example/mcp", "Two MCP")],
                    "--run-dir", "run2")
    assert result.returncode == 2
    assert "incomplete batch pair at run1/batch1" in result.stderr
    assert not (root / "run2").exists()
    assert tree_hashes(root) == before


def test_render_preserves_and_accepts_downstream_stage_folders(tmp_path):
    first = [row("https://one.example/mcp", "One MCP")]
    assert invoke(tmp_path, first, "--run-dir", "run1").returncode == 0
    run = tmp_path / "report" / "run1"
    final = run / "validation" / "run1_master_final_validated.csv"
    final.parent.mkdir()
    final.write_bytes((run / "run1_master.csv").read_bytes())
    (run / "validation" / "run1_master_review_needed.csv").write_text(
        "status,priority,issue\n")
    qa = run / "qa"
    qa.mkdir()
    (qa / "run1_master_qa_summary.json").write_text("{}\n")

    second = first + [row("https://two.example/mcp", "Two MCP")]
    result = invoke(tmp_path, second, "--run-dir", "run1")
    assert result.returncode == 0, result.stderr
    assert "LAYOUT: PASS" in result.stderr
    assert final.exists()
    assert (qa / "run1_master_qa_summary.json").exists()


def test_render_returns_failure_when_layout_audit_fails(tmp_path):
    rows = [row("https://one.example/mcp", "One MCP")]
    root = tmp_path / "report"
    root.mkdir()
    (root / "loose.csv").write_text("not a canonical deliverable\n")
    result = invoke(tmp_path, rows, "--run-dir", "run1")
    assert result.returncode == 1
    assert "LAYOUT: FAIL" in result.stderr
