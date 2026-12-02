#!/usr/bin/env python3
"""basicinfo_run.py — mcp-basic-info batch runner (output contract enforcement).

Takes a batch input CSV (input_name,endpoint_url) and an output directory,
writes the team report contract:
    <outdir>/active.csv      — live/gated endpoints (13-column batch report)
    <outdir>/inactive.csv    — dead + temporarily-down endpoints
and merges rows into the cumulative masters:
    <report_root>/master_active.csv
    <report_root>/master_inactive.csv

Report root resolution (the folder your team opens):
    1. --root PATH argument
    2. MCP_BASICINFO_REPORT_DIR environment variable
    3. interactive prompt — the script ASKS, showing the default:
       ~/Documents/mcp-basicinfo-report  (Enter accepts it)

Per-batch folder: <root>/batch_NNN/ (derived from the input filename
batch_NNN.csv, or --batch-id NNN).

Working files (probe/status/tools JSONs, vendor research) are written to a
scratch dir beside the batch folder, NEVER into the report folder.

Usage:
    python3 basicinfo_run.py --input batches/batch_013.csv
    python3 basicinfo_run.py --input list.csv --batch-id 013 --root /path/to/root
"""
import argparse
import csv
import os
import re
import sys

DEFAULT_ROOT = os.path.expanduser("~/Documents/mcp-basicinfo-report")

BATCH_COLS = ["endpoint_status", "input_name", "endpoint_url", "name",
              "distribution", "pricing_free", "pricing_paid", "hosting",
              "category", "tls", "transport", "deployment", "description"]


def resolve_root(args_root):
    """Report root: --root > env var > interactive prompt with default."""
    if args_root:
        return os.path.abspath(os.path.expanduser(args_root))
    env = os.environ.get("MCP_BASICINFO_REPORT_DIR", "").strip()
    if env:
        return os.path.abspath(os.path.expanduser(env))
    print("\nWhere should the report folder live?")
    print(f"  Default: {DEFAULT_ROOT}")
    print("  Press Enter to accept the default, or type another path.")
    try:
        answer = input("Report folder [default]: ").strip()
    except (EOFError, KeyboardInterrupt):
        answer = ""
    chosen = answer if answer else DEFAULT_ROOT
    chosen = os.path.abspath(os.path.expanduser(chosen))
    print(f"  Using: {chosen}")
    print("  (Set MCP_BASICINFO_REPORT_DIR to skip this question next time.)\n")
    return chosen


def batch_id_from(path, explicit):
    if explicit:
        return explicit.zfill(3)
    m = re.search(r"batch_(\d+)", os.path.basename(path))
    return m.group(1).zfill(3) if m else "000"


def read_input(path):
    rows, drops = [], []
    seen = set()
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            name = (row.get("input_name") or "").strip()
            url = (row.get("endpoint_url") or "").strip()
            if not url or not url.startswith("http"):
                drops.append((name, url, "MALFORMED-NO-URL",
                              "supply a full endpoint URL (https://…)"))
                continue
            toks = re.findall(r"\{[^}]+\}", url)
            if toks:
                drops.append((name, url, "USER-INPUT-REQUIRED",
                              "resolve template token(s): " + ", ".join(toks)))
                continue
            key = (name.lower(), url.rstrip("/").lower())
            if key in seen:
                drops.append((name, url, "DUPLICATE-INPUT", "none"))
                continue
            seen.add(key)
            rows.append({"input_name": name, "endpoint_url": url})
    return rows, drops


def write_csv(path, cols, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def read_rows(path):
    """Read a 13-col report CSV; drop rows whose column count exceeds the
    header (None-key rows from embedded newlines — a malformed render)."""
    out = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if None in r:
                sys.exit(f"{path}: malformed row (column overflow) — fix the render")
            out.append(r)
    return out


def merge_master(master_path, new_rows):
    """Append new_rows into master CSV, dedup by (input_name, endpoint)."""
    existing = []
    if os.path.exists(master_path):
        with open(master_path, newline="") as f:
            existing = list(csv.DictReader(f))
    seen = {(r.get("input_name", "").lower(),
             r.get("endpoint_url", "").rstrip("/").lower()) for r in existing}
    added = 0
    for r in new_rows:
        key = (r.get("input_name", "").lower(),
               r.get("endpoint_url", "").rstrip("/").lower())
        if key[1] and key not in seen:
            seen.add(key)
            existing.append(r)
            added += 1
    write_csv(master_path, BATCH_COLS, existing)
    return len(existing), added


def main():
    ap = argparse.ArgumentParser(description="mcp-basic-info batch runner")
    ap.add_argument("--input", required=True, help="batch input CSV")
    ap.add_argument("--root", help="report root folder (asks if omitted)")
    ap.add_argument("--batch-id", help="NNN batch id (default: from filename)")
    ap.add_argument("--active", help="pre-rendered active rows CSV (13 cols)")
    ap.add_argument("--inactive", help="pre-rendered inactive rows CSV (13 cols)")
    args = ap.parse_args()

    root = resolve_root(args.root)
    bid = batch_id_from(args.input, args.batch_id)
    batch_dir = os.path.join(root, f"batch_{bid}")
    os.makedirs(batch_dir, exist_ok=True)

    rows, drops = read_input(args.input)
    print(f"Input: {len(rows)} rows kept, {len(drops)} dropped")
    for d in drops:
        print(f"  DROP [{d[2]}] {d[0]} — {d[3]}")

    # Research/rendering (probes, tools sweep, vendor research, descriptions)
    # is performed by the agent per the mcp-basic-info skill; this script
    # enforces the output contract. When pre-rendered CSVs are supplied it
    # validates + writes them; otherwise it reports what is still needed.
    if args.active and args.inactive:
        active = read_rows(args.active)
        inactive = read_rows(args.inactive)
        for r in active + inactive:
            missing = [c for c in BATCH_COLS if c not in r]
            if missing:
                sys.exit(f"rendered CSV missing columns: {missing}")
        write_csv(os.path.join(batch_dir, "active.csv"), BATCH_COLS, active)
        write_csv(os.path.join(batch_dir, "inactive.csv"), BATCH_COLS, inactive)
        ta, aa = merge_master(os.path.join(root, "master_active.csv"), active)
        ti, ai = merge_master(os.path.join(root, "master_inactive.csv"), inactive)
        print(f"\nWrote {batch_dir}/active.csv ({len(active)} rows)")
        print(f"Wrote {batch_dir}/inactive.csv ({len(inactive)} rows)")
        print(f"master_active.csv: {ta} total (+{aa})")
        print(f"master_inactive.csv: {ti} total (+{ai})")
    else:
        print(f"\nContract ready: {batch_dir}/")
        print("  -> active.csv + inactive.csv will be written here after research.")
        print(f"  -> masters: {root}/master_active.csv, master_inactive.csv")


if __name__ == "__main__":
    main()
