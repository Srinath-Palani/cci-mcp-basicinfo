#!/usr/bin/env python3
"""
render_batch.py — mcp-endpoint-identity Step 3 batch renderer.

Writes the frozen 5-column batch CSV from a researched-rows JSON. Splits active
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
  - Master merge: master_active.csv / master_inactive.csv at the report root,
    dedupe key = endpoint_url, newest batch wins, master order.

Input JSON (rows file): a list of objects, one per server, in INPUT ORDER:
  [{"endpoint_status": "...", "endpoint_url": "...", "name": "...",
    "distribution": "Official|Community", "category": "<4-value>"}, ...]

Usage:
  render_batch.py rows.json --root <report_root> --batch 001
  # root: the report folder (default $MCP_ENDPOINT_IDENTITY_REPORT_DIR or cwd)
  # batch: the batch number -> <root>/batch_NNN/{active,inactive}.csv

Read-only on the input rows file; writes only under --root. No network.
"""

import argparse
import csv
import json
import os
import sys
import unicodedata

BATCH_HEADER = ["endpoint_status", "endpoint_url", "name", "distribution", "category"]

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
    name = ascii_fold((raw["name"] or "").strip())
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
    backup(path)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(BATCH_HEADER)
        for r in rows:
            w.writerow([r[c] for c in BATCH_HEADER])


def backup(path):
    """Back up an existing file before overwriting (fixed contract names update
    in place)."""
    if os.path.isfile(path):
        bak = path + ".bak"
        try:
            with open(path, "rb") as src, open(bak, "wb") as dst:
                dst.write(src.read())
        except OSError:
            pass


def load_master(path):
    if not os.path.isfile(path):
        return []
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    if not rows or rows[0] != BATCH_HEADER:
        return []
    out = []
    for r in rows[1:]:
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
    ap.add_argument("--batch", required=True, help="batch number, e.g. 001 -> batch_001/")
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
    # (batch_NNN/, master_*.csv). Refuse to render INTO a scratch/work dir, and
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

    batch_dir = os.path.join(root, "batch_%s" % args.batch)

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

    active_path = os.path.join(batch_dir, "active.csv")
    inactive_path = os.path.join(batch_dir, "inactive.csv")
    write_csv(active_path, active)
    write_csv(inactive_path, inactive)

    # Cumulative masters at the report root.
    master_active = merge_master(load_master(os.path.join(root, "master_active.csv")), active)
    master_inactive = merge_master(load_master(os.path.join(root, "master_inactive.csv")), inactive)
    write_csv(os.path.join(root, "master_active.csv"), master_active)
    write_csv(os.path.join(root, "master_inactive.csv"), master_inactive)

    print("rendered batch_%s -> %s" % (args.batch, batch_dir), file=sys.stderr)
    print("  active:   %d rows -> %s" % (len(active), active_path), file=sys.stderr)
    print("  inactive: %d rows -> %s" % (len(inactive), inactive_path), file=sys.stderr)
    print("  master_active:   %d rows" % len(master_active), file=sys.stderr)
    print("  master_inactive: %d rows" % len(master_inactive), file=sys.stderr)


if __name__ == "__main__":
    main()
