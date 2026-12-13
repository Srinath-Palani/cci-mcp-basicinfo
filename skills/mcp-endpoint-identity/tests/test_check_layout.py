"""Regressions for the shared researcher/validator/QA report layout."""

import importlib.util
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_layout.py"
SPEC = importlib.util.spec_from_file_location("check_layout", SCRIPT)
check_layout = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_layout)


def touch(path, text="S.No,endpoint_status,endpoint_url,name,distribution,category\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_canonical_three_stage_run_layout_passes(tmp_path):
    run = tmp_path / "run3"
    for name in ("batch1_active.csv", "batch1_inactive.csv",
                 "run3_master.csv", "run3_master_inactive.csv"):
        touch(run / name)
    touch(run / "validation" / "run3_master_final_validated.csv")
    touch(run / "validation" / "run3_master_review_needed.csv",
          "status,priority,issue\n")
    for suffix in ("annotated.csv", "findings.csv"):
        touch(run / "qa" / ("run3_master_qa_" + suffix))
    (run / "qa").mkdir(exist_ok=True)
    (run / "qa" / "run3_master_qa_summary.json").write_text("{}\n")

    violations, warnings = check_layout.audit(str(tmp_path), False)
    assert violations == []
    assert warnings == []


def test_stage_folders_reject_batch_handoffs_and_working_files(tmp_path):
    run = tmp_path / "run1"
    touch(run / "run1_master.csv")
    touch(run / "run1_master_inactive.csv")
    touch(run / "validation" / "batch1_active_final_validated.csv")
    touch(run / "qa" / "run1_master_sample_plan.csv")
    touch(run / "qa" / "live.csv")

    violations, _ = check_layout.audit(str(tmp_path), False)
    assert len(violations) == 3
    assert all("working/probe files must stay outside" in item
               for item in violations)


def test_inactive_master_qa_artifacts_are_allowed(tmp_path):
    run = tmp_path / "run2"
    touch(run / "run2_master.csv")
    touch(run / "run2_master_inactive.csv")
    touch(run / "qa" / "run2_master_inactive_qa_annotated.csv")
    touch(run / "qa" / "run2_master_inactive_qa_findings.csv")
    (run / "qa" / "run2_master_inactive_qa_summary.json").write_text("{}\n")

    violations, _ = check_layout.audit(str(tmp_path), False)
    assert violations == []
