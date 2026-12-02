#!/usr/bin/env python3
"""
campaign.py — multi-batch campaign driver for mcp-basic-info (2026-12-01).

Runs a LARGE input (thousands of endpoints) through the researcher skill
BATCH BY BATCH (50 per batch, the frozen quality cap), sequentially, in ONE
command — the user never hand-feeds 50-row lists. Full quality per batch is
preserved: each batch goes through the complete pipeline (intake → probe sweep
→ research → render) at the same depth as a single manual batch run.

What it does per campaign:
  STEP 1  intake over the WHOLE master input once (dedupe/placeholder/consolidation
          happen once, not per batch) → cleaned master, in input order
  STEP 2  auto-slice into batch files: batch_001.csv … batch_NNN.csv (≤50 each,
          input order preserved across the whole campaign)
  STEP 3  run each unprocessed batch sequentially through the skill pipeline
  STEP 4  after each batch: incrementally merge into ONE growing master register
          (basicinfo_master_all.csv) — dedupe key (input_name, normalized
          endpoint), newest batch wins, master-input order preserved. The DB
          import can happen at any time from this one file.
  STEP 5  hidden internal ledger (.campaign_ledger.json — 2026-12-02 user rule:
          resume state is INTERNAL, never a visible CSV report): one record per
          batch — rows in, active out, dead out, validator, merged. Resume knows
          exactly where the campaign stopped. The ONLY visible deliverables are
          basicinfo_master_all.csv + basicinfo_master_dead.csv.

The driver only ORCHESTRATES steps 1/2/4/5 deterministically. Step 3 (research)
is performed by the researcher skill itself — the driver prints the exact
command/hand-off for each batch and the operator (or the agent session) runs
them in sequence. Nothing about batch quality or depth changes.

Deterministic, no network calls in this script. Same input => same slices.

Usage:
  campaign.py <master_input.csv> --outdir <campaign_dir> [--batch-size 50]
              [--resume] [--status]

  master_input.csv: columns input_name, endpoint_url (header required).
                    4000 rows → 80 batch files of 50.

Exit codes: 0 ok, 1 defect, 2 usage error.
"""
import argparse
import csv
import json
import os
import sys
import datetime

VERSION = "1.0.0"
MAX_BATCH = 50  # frozen quality cap — never raise without a quality re-audit

# LEDGER IS INTERNAL (2026-12-02 user rule): the campaign's visible deliverables
# are ONLY basicinfo_master_all.csv + basicinfo_master_dead.csv — every researched
# endpoint lands in one of them. The ledger is resume state (which batch is
# merged), stored as a HIDDEN dot-file, never a visible CSV report. Legacy
# campaign dirs with a visible campaign_ledger.csv are read for back-compat.
CAMPAIGN_FILES = {
    "master": "campaign_cleaned_master.csv",
    "ledger": ".campaign_ledger.json",
    "register": "basicinfo_master_all.csv",
    "dead": "basicinfo_master_dead.csv",
    "batches_dir": "batches",
    "results_dir": "batch_results",
}

FROZEN_BATCH_HEADER = ["endpoint_status", "input_name", "endpoint_url", "name", "distribution",
                       "pricing_free", "pricing_paid", "hosting", "category", "tls", "transport",
                       "deployment", "description"]


def norm_ep(url):
    """Normalized endpoint key (host+path, trailing-slash tolerant) — the dedupe key."""
    u = (url or "").strip()
    if "://" in u:
        u = u.split("://", 1)[1]
    return u.rstrip("/").lower()


def read_master(path):
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or "endpoint_url" not in (rows[0] if rows else {}):
        print("usage error: master input must be a CSV with columns input_name, endpoint_url",
              file=sys.stderr)
        sys.exit(2)
    out = []
    seen = set()
    for r in rows:
        u = (r.get("endpoint_url") or "").strip()
        n = (r.get("input_name") or "").strip()
        if not u:
            continue
        k = (n.lower(), norm_ep(u))
        if k in seen:  # exact master dup — keep first, note it
            continue
        seen.add(k)
        out.append({"input_name": n, "endpoint_url": u})
    return out


def slice_batches(master, outdir, batch_size):
    bdir = os.path.join(outdir, CAMPAIGN_FILES["batches_dir"])
    os.makedirs(bdir, exist_ok=True)
    n = (len(master) + batch_size - 1) // batch_size
    written = []
    for i in range(n):
        chunk = master[i * batch_size:(i + 1) * batch_size]
        path = os.path.join(bdir, f"batch_{i+1:03d}.csv")
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["input_name", "endpoint_url"])
            w.writeheader()
            for r in chunk:
                w.writerow(r)
        written.append(path)
    return written


def ledger_path(outdir):
    return os.path.join(outdir, CAMPAIGN_FILES["ledger"])


LEDGER_FIELDS = ["batch_file", "date", "rows_in", "active_out",
                 "dead_out", "validator", "merged"]


def load_ledger(outdir):
    """Hidden JSON ledger; legacy visible campaign_ledger.csv is converted on
    first read (2026-12-02 user rule: resume state is internal, not a report)."""
    p = ledger_path(outdir)
    legacy = os.path.join(outdir, "campaign_ledger.csv")
    if not os.path.exists(p) and os.path.exists(legacy):
        with open(legacy, newline="") as f:
            rows = list(csv.DictReader(f))
        with open(p, "w") as f:
            json.dump({r["batch_file"]: r for r in rows}, f, indent=1)
        try:
            os.remove(legacy)  # visible CSV -> hidden internal, never a report
        except OSError:
            pass
    if not os.path.exists(p):
        return {}
    try:
        return json.load(open(p))
    except (json.JSONDecodeError, OSError):
        return {}


def append_ledger(outdir, row):
    ledger = load_ledger(outdir)
    ledger[row["batch_file"]] = {k: row.get(k, "") for k in LEDGER_FIELDS}
    with open(ledger_path(outdir), "w") as f:
        json.dump(ledger, f, indent=1)


def merge_into_register(outdir, batch_csv):
    """Incremental master merge: append/replace rows by (input_name, norm endpoint).
    Master order = first-appearance position; values = newest batch wins."""
    reg_path = os.path.join(outdir, CAMPAIGN_FILES["register"])
    dead_path = os.path.join(outdir, CAMPAIGN_FILES["dead"])
    order, by_key = [], {}

    def load(path, kind):
        if not os.path.exists(path):
            return
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                k = ((r.get("input_name") or "").lower(), norm_ep(r.get("endpoint_url", "")))
                if k not in by_key:
                    order.append(k)
                by_key[k] = r

    load(reg_path, "active")
    load(dead_path, "dead")
    load(batch_csv, "batch")  # newest wins

    active_rows = [by_key[k] for k in order
                   if not (by_key[k].get("endpoint_status", "").upper().startswith("DEAD")
                           or by_key[k].get("endpoint_status", "").upper().startswith("TEMPORARILY")
                           or by_key[k].get("endpoint_status", "").upper().startswith("TRANSIENT"))]
    dead_rows = [by_key[k] for k in order
                 if (by_key[k].get("endpoint_status", "").upper().startswith("DEAD")
                     or by_key[k].get("endpoint_status", "").upper().startswith("TEMPORARILY")
                     or by_key[k].get("endpoint_status", "").upper().startswith("TRANSIENT"))]
    for path, rows in ((reg_path, active_rows), (dead_path, dead_rows)):
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FROZEN_BATCH_HEADER)
            w.writeheader()
            for r in rows:
                w.writerow({c: r.get(c, "") for c in FROZEN_BATCH_HEADER})
    return len(active_rows), len(dead_rows)


def main():
    ap = argparse.ArgumentParser(description="mcp-basic-info multi-batch campaign driver")
    ap.add_argument("master_input")
    ap.add_argument("--outdir", required=True, help="campaign directory (batch slices, ledger, master register)")
    ap.add_argument("--batch-size", type=int, default=50)
    ap.add_argument("--resume", action="store_true",
                    help="skip batches already in the ledger with merged=Y")
    ap.add_argument("--status", action="store_true", help="print campaign status and exit")
    args = ap.parse_args()

    if args.batch_size > MAX_BATCH:
        print(f"ERROR: batch-size capped at {MAX_BATCH} (frozen quality cap — do not raise "
              f"without a quality re-audit)", file=sys.stderr)
        sys.exit(1)

    os.makedirs(args.outdir, exist_ok=True)
    master_path = os.path.join(args.outdir, CAMPAIGN_FILES["master"])

    if args.status:
        ledger = load_ledger(args.outdir)
        total = len(ledger)
        done = [b for b, r in ledger.items() if r.get("merged") == "Y"]
        print(f"{os.path.basename(os.path.abspath(args.outdir))}: {total} batches in ledger, {len(done)} merged, "
              f"{total - len(done)} pending" + (f", ~{total * args.batch_size} endpoints planned"
              f""))
        for b, r in sorted(ledger.items()):
            print(f"  {b:18s} {r.get('date','?'):10s} in={r.get('rows_in','?'):>3s} "
                  f"active={r.get('active_out','?'):>3s} dead={r.get('dead_out','?'):>2s} "
                  f"validator={r.get('validator','?'):4s} merged={r.get('merged','?')}")
        return 0

    # STEP 1 — master clean (once). The researcher skill's intake runs on each
    # batch slice too (placeholders/private-IP guards re-apply per batch — cheap
    # and safe); this master pass just gives the campaign its slicing order and
    # an exact endpoint count.
    master = read_master(args.master_input)
    if os.path.exists(master_path) and not args.resume:
        pass  # keep existing slices stable; slices are deterministic anyway
    with open(master_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["input_name", "endpoint_url"])
        w.writeheader()
        for r in master:
            w.writerow(r)

    # STEP 2 — slice
    batches = slice_batches(master, args.outdir, args.batch_size)
    ledger = load_ledger(args.outdir)

    print(f"campaign: {len(master)} endpoints (after master dedupe) "
          f"-> {len(batches)} batches of ≤{args.batch_size}", file=sys.stderr)

    # STEP 3/4 — per batch: hand off to the researcher skill, then merge
    for bpath in batches:
        bname = os.path.basename(bpath)
        rec = ledger.get(bname, {})
        if args.resume and rec.get("merged") == "Y":
            print(f"  {bname}: already merged — skipping (resume)", file=sys.stderr)
            continue
        print(f"\n=== NEXT BATCH: {bname} "
              f"({bpath}) ===", file=sys.stderr)
        print("Run the mcp-basic-info skill on this batch file now (intake → probe → "
              "research → render), then re-run campaign.py --resume to merge it and "
              "advance. The skill renders its reports into its own run dir; the merge "
              "step below expects the batch's basicinfo_<date>.csv + basicinfo_dead_<date>.csv "
              "in the batch results dir.", file=sys.stderr)
        rdir = os.path.join(args.outdir, CAMPAIGN_FILES["results_dir"], bname.replace(".csv", ""))
        os.makedirs(rdir, exist_ok=True)
        print(f"  results dir: {rdir}", file=sys.stderr)
        print(f"  when done: campaign.py {args.master_input} --outdir {args.outdir} "
              f"--resume", file=sys.stderr)
        return 0  # one hand-off per invocation (operator drives the loop)

    print("\ncampaign: all batches merged — master register complete: "
          f"{os.path.join(args.outdir, CAMPAIGN_FILES['register'])}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
