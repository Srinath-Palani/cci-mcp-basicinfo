#!/usr/bin/env python3
"""Layout audit for the endpoint-identity report root (hard output contract).

The frozen layout is:

    <root>/runN/batchK_active.csv            (K = 1, 2, ...)
    <root>/runN/batchK_inactive.csv
    <root>/runN/runN_master.csv              (combined active master of runN)
    <root>/runN/runN_master_inactive.csv
    <root>/Endpoint_identity_master.csv          (ONLY on request)
    <root>/Endpoint_identity_master_inactive.csv (ONLY on request)

Everything else is a violation: batch_001/-style subfolders, loose master CSVs
at the root (master_inactive.csv, MCP_32master_active.csv, ...), scratch/work
files (rows.json, sweep_out.json, ...), per-run master copies, .bak files.

Usage:
    check_layout.py --root <report_root> [--team-masters]

Exit 0 = layout clean. Exit 1 = violations listed (fix before delivering).
--team-masters asserts the fixed-name team masters were requested; without it
their presence is reported as a WARNING, not a violation (they may be a
legitimate earlier deliverable).
"""

import argparse
import os
import re
import sys

RUN_DIR_RE = re.compile(r"run([1-9][0-9]*)$")
BATCH_FILE_RE = re.compile(r"batch([1-9][0-9]*)_(active|inactive)\.csv$")
TEAM_MASTERS = ("Endpoint_identity_master.csv", "Endpoint_identity_master_inactive.csv")


def audit(root, team_masters_requested):
    violations, warnings = [], []

    if not os.path.isdir(root):
        return ["report root %s does not exist" % root], warnings

    entries = sorted(os.listdir(root))
    run_dirs = [e for e in entries if RUN_DIR_RE.match(e) and os.path.isdir(os.path.join(root, e))]

    for entry in entries:
        if entry.startswith("."):  # .DS_Store etc. — OS noise, ignored
            continue
        path = os.path.join(root, entry)
        if os.path.isdir(path):
            if not RUN_DIR_RE.match(entry):
                violations.append(
                    "unexpected folder '%s/' — only runN/ folders are allowed "
                    "(no batch_001/-style per-batch subfolders, no scratch dirs)" % entry)
            continue
        # files at root
        if entry in TEAM_MASTERS:
            if not team_masters_requested:
                warnings.append(
                    "team master '%s' present — allowed only when the user asked "
                    "for the cross-run master" % entry)
        else:
            violations.append(
                "loose file '%s' at report root — CSVs live INSIDE runN/; the only "
                "permitted root files are %s (on request). Move/merge or delete it"
                % (entry, " / ".join(TEAM_MASTERS)))

    if not run_dirs:
        violations.append("no runN/ folder found — every input set must render into run1, run2, ...")

    for run_dir in run_dirs:
        rd = os.path.join(root, run_dir)
        expected = {"%s_master.csv" % run_dir, "%s_master_inactive.csv" % run_dir}
        for entry in sorted(os.listdir(rd)):
            if entry.startswith("."):
                continue
            path = os.path.join(rd, entry)
            if os.path.isdir(path):
                violations.append(
                    "%s/%s/ — run folders are FLAT: no subfolders inside runN/" % (run_dir, entry))
            elif not (BATCH_FILE_RE.match(entry) or entry in expected):
                violations.append(
                    "%s/%s — not a contract file; runN/ holds only batchK_active/inactive.csv "
                    "and %s_master.csv / %s_master_inactive.csv" % (run_dir, entry, run_dir, run_dir))

    return violations, warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", required=True, help="report root directory")
    ap.add_argument("--team-masters", action="store_true",
                    help="fixed-name team masters were explicitly requested")
    args = ap.parse_args()

    violations, warnings = audit(args.root, args.team_masters)
    for w in warnings:
        print("WARNING: " + w)
    if violations:
        for v in violations:
            print("VIOLATION: " + v)
        print("LAYOUT: FAIL — %d violation(s). Fix the layout before delivering; "
              "do not delete any CSV that holds rows missing elsewhere (merge them "
              "into the correct runN/ files first)." % len(violations))
        sys.exit(1)
    print("LAYOUT: PASS — report root holds only runN/ folders%s"
          % (" + requested team masters" if args.team_masters else ""))


if __name__ == "__main__":
    main()
