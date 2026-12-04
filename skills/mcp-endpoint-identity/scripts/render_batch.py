#!/usr/bin/env python3
"""
render_batch.py — mcp-endpoint-identity Step 3 batch renderer.

Writes the frozen 5-column batch CSV (plus a leading S.No serial column) from a researched-rows JSON. Splits active
vs inactive, maintains the cumulative masters, and enforces the contract at
render time (error, not warning).

Frozen column contract (endpoint_status ALWAYS first):
  endpoint_status, endpoint_url, name, distribution, category

Rules enforced here:
  - DEAD rows carry NO name/distribution/category (blanked).
  - TEMPORARILY DOWN rows keep their attributes (they are not dead).
  - name is ASCII-folded (accents -> base letter, typographic dash -> hyphen).
    endpoint_url is NEVER folded (byte-match the user's input).
  - Active/inactive split: OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED /
    RATE-LIMITED / UNREACHABLE -> active.csv; DEAD + TEMPORARILY DOWN ->
    inactive.csv. Both preserve input order.
  - NO per-batch folders/files. The report root holds ONLY timestamped
    deliverables, one standalone pair per run:
      Endpoint_identity_YYYY-MM-DD_H-MMAM/PM.csv           (active)
      Endpoint_identity_inactive_YYYY-MM-DD_H-MMAM/PM.csv  (dead + down)
    Each run writes ONLY its own rows to a NEW pair; earlier reports are never
    read, merged, or removed. (Opt-in --cumulative restores the old behaviour:
    merge into the latest pair, dedupe key = endpoint_url, newest wins.)
    No .bak files are written.

Input JSON (rows file): a list of objects, one per server, in INPUT ORDER:
  [{"endpoint_status": "...", "endpoint_url": "...", "name": "...",
    "distribution": "Official|Community", "category": "<4-value>"}, ...]

Usage:
  render_batch.py rows.json --root <report_root>
  # root: the report folder (default $MCP_ENDPOINT_IDENTITY_REPORT_DIR or cwd)
  # (--batch is accepted for backward compatibility and ignored)

Read-only on the input rows file; writes only under --root. No network.
"""

import argparse
import csv
import json
import os
import sys
import unicodedata
import datetime
import glob

BATCH_HEADER = ["endpoint_status", "endpoint_url", "name", "distribution", "category"]
# Written files carry a serial-number column FIRST (renumbered 1..N on every write).
OUTPUT_HEADER = ["S.No"] + BATCH_HEADER

CATEGORY_VALUES = {
    "File and Document Management",
    "Developer and Coding Tools",
    "Data and Information Retrieval",
    "Productivity and Communication",
}
DISTRIBUTION_VALUES = {"Official", "Community"}

# Statuses that go to the ACTIVE file (everything the user can still work with).
ACTIVE_CLASSES = ("OPEN", "OAUTH-GATED", "KEY-GATED", "WAF-BLOCKED",
                  "RATE-LIMITED", "UNREACHABLE")


def fail(msg):
    print("ERROR: %s" % msg, file=sys.stderr)
    sys.exit(2)


# Allowed special characters in a Name (user rule 2026-12-04) — folding must NOT
# strip these: _ # * @ : ! + / ( ) & -
_NAME_ALLOWED_SPECIALS = set("_#*@:!+/()&-")


def ascii_fold(v):
    """Fold a rendered name to ASCII-safe form WITHOUT stripping allowed special
    characters. Accented LETTERS -> base letter (ã→a, ç→c, ó→o); typographic
    dashes -> plain hyphen. The allowed specials (_ # * @ : ! + / ( ) & -) and
    other already-ASCII characters pass through unchanged. Applied to name only;
    endpoint_url is exempt."""
    if not v:
        return v
    v = v.replace("—", "-").replace("–", "-")  # typographic dashes -> hyphen
    out = []
    for ch in v:
        if ord(ch) < 128:
            out.append(ch)  # already ASCII (incl. all allowed specials) — keep
            continue
        # non-ASCII: fold combining marks off letters; drop what won't fold
        decomposed = unicodedata.normalize("NFKD", ch)
        base = "".join(c for c in decomposed if not unicodedata.combining(c))
        out.append(base if all(ord(c) < 128 for c in base) else "")
    return "".join(out)


def strip_disallowed(v):
    """Drop any Name character outside letters/digits, the allowed specials, and
    space . , ' (e.g. $ ; % ^ ~ ` | < > [ ] { } \\). '$199 Domains' -> '199 Domains'."""
    if not v:
        return v
    keep = _NAME_ALLOWED_SPECIALS | set(" .,'")
    out = "".join(ch for ch in v if ch.isalnum() or ch in keep)
    return " ".join(out.split())


def is_dead(status):
    return (status or "").strip().upper().startswith("DEAD")


def is_transient(status):
    s = (status or "").strip().upper()
    return s.startswith("TEMPORARILY DOWN") or s.startswith("TRANSIENT-DOWN")


def is_active(status):
    s = (status or "").strip().upper()
    if is_dead(s) or is_transient(s):
        return False
    return any(s.startswith(c) for c in ACTIVE_CLASSES)


def normalize_row(i, raw):
    """Validate + normalize one researched row. Returns a 5-column dict."""
    for col in BATCH_HEADER:
        if col not in raw:
            fail("row %d: missing key %r" % (i + 1, col))
    status = (raw["endpoint_status"] or "").strip()
    endpoint = (raw["endpoint_url"] or "").strip()  # verbatim, never folded
    name = strip_disallowed(ascii_fold((raw["name"] or "").strip()))
    distribution = (raw["distribution"] or "").strip()
    category = (raw["category"] or "").strip()

    if not endpoint:
        fail("row %d: endpoint_url is empty" % (i + 1))

    if is_dead(status):
        # DEAD rows carry no researched attributes.
        name = distribution = category = ""
    else:
        if not name:
            fail("row %d: live/gated row has an empty name" % (i + 1))
        if distribution not in DISTRIBUTION_VALUES:
            fail("row %d: distribution must be Official or Community, got %r"
                 % (i + 1, distribution))
        if category not in CATEGORY_VALUES:
            fail("row %d: category %r is not one of the 4 allowed values"
                 % (i + 1, category))

    return {"endpoint_status": status, "endpoint_url": endpoint, "name": name,
            "distribution": distribution, "category": category}


def write_csv(path, rows):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(OUTPUT_HEADER)
        for n, r in enumerate(rows, 1):
            w.writerow([n] + [r[c] for c in BATCH_HEADER])


ACTIVE_PREFIX = "Endpoint_identity_"
INACTIVE_PREFIX = "Endpoint_identity_inactive_"


def latest(root, prefix):
    """Newest existing combined file for a prefix (by modification time)."""
    found = sorted(glob.glob(os.path.join(root, prefix + "[0-9]*.csv")), key=os.path.getmtime)
    return found[-1] if found else None


def load_master(path):
    if not os.path.isfile(path):
        return []
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    if not rows or rows[0] not in (BATCH_HEADER, OUTPUT_HEADER):
        return []
    skip = 1 if rows[0] == OUTPUT_HEADER else 0
    out = []
    for r in rows[1:]:
        r = r[skip:]
        r = (r + [""] * len(BATCH_HEADER))[: len(BATCH_HEADER)]
        out.append(dict(zip(BATCH_HEADER, [c.strip() for c in r])))
    return out


def merge_master(existing, new_rows):
    """Dedupe key = endpoint_url, newest batch wins, master order preserved."""
    order = []
    by_ep = {}
    for r in existing:
        ep = r["endpoint_url"]
        if ep not in by_ep:
            order.append(ep)
        by_ep[ep] = r
    for r in new_rows:
        ep = r["endpoint_url"]
        if ep not in by_ep:
            order.append(ep)
        by_ep[ep] = r  # newest wins
    return [by_ep[ep] for ep in order]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("rows", help="researched-rows JSON (list, input order)")
    ap.add_argument("--root", default=None,
                    help="report root (default $MCP_ENDPOINT_IDENTITY_REPORT_DIR or cwd)")
    ap.add_argument("--batch", default=None, help="ignored (kept for backward compatibility)")
    ap.add_argument("--cumulative", action="store_true",
                    help="opt-in: merge into the latest existing report pair (default: "
                         "each run writes its own standalone pair, never merged)")
    args = ap.parse_args()

    if os.path.islink(args.rows):
        fail("rows file is a symlink — refused")
    if os.path.getsize(args.rows) > 10 * 1024 * 1024:
        fail("rows file exceeds 10 MiB guard")
    with open(args.rows) as f:
        raw_rows = json.load(f)
    if not isinstance(raw_rows, list):
        fail("rows JSON must be a list of objects")

    root = args.root or os.environ.get("MCP_ENDPOINT_IDENTITY_REPORT_DIR") or os.getcwd()
    root = os.path.expanduser(root)  # '~' does not expand in os.environ reads

    # Report-hygiene guard (user rule): the report root holds ONLY deliverables
    # (Endpoint_identity_*.csv). Refuse to render INTO a scratch/work dir, and
    # warn if working files are sitting in the report root.
    if os.path.basename(os.path.normpath(root)).lower() == "scratch":
        fail("--root points at a scratch dir (%s) — the report root must hold only "
             "deliverables; pass the report root, not its scratch/work dir" % root)
    def _is_scratch(f):
        return (f in ("sweep_out.json", "rows.json", "intake_report.json",
                      "resolutions.json", "input.csv")
                or f.startswith(("subpass_", "group_")))
    scratch_leaks = []
    if os.path.isdir(root):
        scratch_leaks = [f for f in os.listdir(root)
                         if os.path.isfile(os.path.join(root, f)) and _is_scratch(f)]
    if scratch_leaks:
        print("WARNING: working/scratch files present in report root (should live in a "
              "separate work dir): %s" % ", ".join(sorted(scratch_leaks)), file=sys.stderr)

    rows = [normalize_row(i, r) for i, r in enumerate(raw_rows)]

    # Duplicate (endpoint) guard — same-server duplicates must be resolved before
    # render, never shipped as parallel rows.
    seen = {}
    for i, r in enumerate(rows):
        ep = r["endpoint_url"].lower()
        if ep in seen:
            fail("duplicate endpoint_url at rows %d and %d: %r"
                 % (seen[ep] + 1, i + 1, r["endpoint_url"]))
        seen[ep] = i

    active = [r for r in rows if is_active(r["endpoint_status"])]
    inactive = [r for r in rows if not is_active(r["endpoint_status"])]

    now = datetime.datetime.now()
    stamp = "%s_%d-%02d%s" % (now.strftime("%Y-%m-%d"), (now.hour % 12) or 12,
                              now.minute, "AM" if now.hour < 12 else "PM")
    out_a = os.path.join(root, "%s%s.csv" % (ACTIVE_PREFIX, stamp))
    out_i = os.path.join(root, "%s%s.csv" % (INACTIVE_PREFIX, stamp))

    if args.cumulative:
        # Opt-in only: merge into the latest existing pair, then remove it.
        prev_a = latest(root, ACTIVE_PREFIX)
        prev_i = latest(root, INACTIVE_PREFIX)
        all_active = merge_master(load_master(prev_a) if prev_a else [], active)
        all_inactive = merge_master(load_master(prev_i) if prev_i else [], inactive)
        now_active = {r["endpoint_url"] for r in active}
        now_inactive = {r["endpoint_url"] for r in inactive}
        all_active = [r for r in all_active if r["endpoint_url"] not in now_inactive]
        all_inactive = [r for r in all_inactive if r["endpoint_url"] not in now_active]
        write_csv(out_a, all_active)
        write_csv(out_i, all_inactive)
        for old in (prev_a, prev_i):
            if old and os.path.abspath(old) not in (os.path.abspath(out_a), os.path.abspath(out_i)):
                os.remove(old)
    else:
        # Default: each run is standalone — only this run's rows, previous
        # reports are never read, merged, or removed.
        all_active, all_inactive = active, inactive
        write_csv(out_a, all_active)
        write_csv(out_i, all_inactive)

    mode = "cumulative" if args.cumulative else "this run only"
    print("rendered %d active + %d inactive rows (%s)" % (len(active), len(inactive), mode),
          file=sys.stderr)
    print("  active:   %d rows -> %s" % (len(all_active), out_a), file=sys.stderr)
    print("  inactive: %d rows -> %s" % (len(all_inactive), out_i), file=sys.stderr)


if __name__ == "__main__":
    main()
