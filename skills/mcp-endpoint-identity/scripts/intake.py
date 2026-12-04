#!/usr/bin/env python3
"""
intake.py — mcp-endpoint-identity Step 0 input hygiene + sub-pass slicer.

Reads the user's input list (CSV with endpoint_url, or bare .txt of URLs), cleans
it, drops placeholder/{token} URLs, and slices it into RESEARCH SUB-PASSES so no
single research context ever carries more than SUB_PASS servers — this is what
keeps name/category/distribution accuracy flat at a 70-per-batch ceiling.

The batch is still rendered as ONE file (render_batch.py) of up to 70 rows; the
sub-passes only govern how the source research is grouped internally.

Outputs (into --workdir, default cwd):
  subpass_01.json … subpass_NN.json   — one per research sub-pass (≤35 rows each)
  .intake_order.json                  — HIDDEN input-order + input_name source
                                        (never deleted; render order anchor)
  intake_report.json                  — drops + counts (placeholder audit)

Cleaning rules:
  - placeholder/user-input URLs (unresolved {token} segment) -> DROPPED, logged
    with the exact missing input named; never researched.
  - exact duplicate endpoint_url -> deduped (first occurrence wins, order kept).
  - input order is ABSOLUTE and preserved across sub-passes and into render.

Read-only on the input file; writes only under --workdir. No network.
"""

import argparse
import csv
import json
import os
import re
import sys

SUB_PASS = 35  # max servers per research sub-pass (keeps a single context small)

# Unresolved template token in a URL — placeholder drop rule (Step 0).
_TOKEN_RE = re.compile(r"\{[^{}]+\}")


def has_token(url):
    return bool(_TOKEN_RE.search(url or ""))


def read_input(path):
    rows = []
    if path.endswith(".csv"):
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                ep = (r.get("endpoint_url") or "").strip()
                if ep:
                    rows.append({"input_name": (r.get("input_name") or r.get("name") or "").strip(),
                                 "endpoint_url": ep})
    else:
        with open(path) as f:
            for i, line in enumerate(l.strip() for l in f if l.strip()):
                rows.append({"input_name": str(i + 1), "endpoint_url": line})
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("input", help="input CSV (endpoint_url) or .txt of bare URLs")
    ap.add_argument("--workdir", default=None,
                    help="where to write sub-pass JSONs (default $MCP_ENDPOINT_IDENTITY_REPORT_DIR or cwd)")
    ap.add_argument("--sub-pass", type=int, default=SUB_PASS,
                    help="max servers per research sub-pass (default 35)")
    args = ap.parse_args()

    workdir = args.workdir or os.environ.get("MCP_ENDPOINT_IDENTITY_REPORT_DIR") or os.getcwd()
    workdir = os.path.expanduser(workdir)  # '~' does not expand in os.environ reads
    os.makedirs(workdir, exist_ok=True)

    rows = read_input(args.input)

    kept, drops, seen = [], [], set()
    for r in rows:
        ep = r["endpoint_url"]
        if has_token(ep):
            token = _TOKEN_RE.search(ep).group(0)
            drops.append({"endpoint_url": ep, "set_type": "USER-INPUT-REQUIRED",
                          "action_needed": "supply a value for %s" % token})
            continue
        key = ep.lower()
        if key in seen:
            drops.append({"endpoint_url": ep, "set_type": "DUPLICATE",
                          "action_needed": "none — deduped (first occurrence kept)"})
            continue
        seen.add(key)
        kept.append(r)

    # Slice into research sub-passes (input order preserved across them).
    subpasses = [kept[i:i + args.sub_pass] for i in range(0, len(kept), args.sub_pass)]
    for n, chunk in enumerate(subpasses, 1):
        with open(os.path.join(workdir, "subpass_%02d.json" % n), "w") as f:
            json.dump(chunk, f, indent=2)

    # Hidden input-order source (never deleted; render_batch anchors order to it).
    with open(os.path.join(workdir, ".intake_order.json"), "w") as f:
        json.dump([{"input_name": r["input_name"], "endpoint_url": r["endpoint_url"]}
                   for r in kept], f, indent=2)

    with open(os.path.join(workdir, "intake_report.json"), "w") as f:
        json.dump({"input_rows": len(rows), "kept": len(kept),
                   "dropped": len(drops), "sub_passes": len(subpasses),
                   "drops": drops}, f, indent=2)

    print("intake: %d in -> %d kept, %d dropped, %d sub-pass(es) of <=%d"
          % (len(rows), len(kept), len(drops), len(subpasses), args.sub_pass),
          file=sys.stderr)
    for d in drops:
        print("  DROPPED [%s] %s — %s" % (d["set_type"], d["endpoint_url"], d["action_needed"]),
              file=sys.stderr)


if __name__ == "__main__":
    main()
