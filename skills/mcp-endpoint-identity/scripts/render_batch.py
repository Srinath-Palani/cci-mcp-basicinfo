#!/usr/bin/env python3
"""
render_batch.py — mcp-endpoint-identity Step 3 batch renderer.

Writes the frozen 5-column batch CSV (plus a leading S.No serial column) from a researched-rows JSON. Splits active
vs inactive, maintains the cumulative masters, and enforces the contract at
render time (error, not warning).

Frozen column contract (endpoint_status ALWAYS first):
  endpoint_status, endpoint_url, name, distribution, category

Frozen endpoint_status vocabulary (rendered CSV — 8 classes, no others):
  OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / RATE-LIMITED /
  UNREACHABLE / TEMPORARILY DOWN / DEAD
  Each may carry ONE short parenthetical reason: "DEAD (DNS NXDOMAIN)",
  "TEMPORARILY DOWN (Cloudflare 1042)". The probe sweep's internal class
  TRANSIENT-DOWN is canonicalized to TEMPORARILY DOWN here; blank or
  out-of-vocabulary statuses are a hard render ERROR (never silently written).

Rules enforced here:
  - endpoint_status must be non-blank and in the frozen vocabulary above.
  - DEAD rows carry NO name/distribution/category (blanked).
  - TEMPORARILY DOWN rows keep their attributes (they are not dead).
  - name is ASCII-folded (accents -> base letter, typographic dash -> hyphen).
    endpoint_url is NEVER folded (byte-match the user's input).
  - Active/inactive split: OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED /
    RATE-LIMITED / UNREACHABLE -> active.csv; DEAD + TEMPORARILY DOWN ->
    inactive.csv. Both preserve input order.
  - NO per-batch folders/files. The report root holds the deliverables:
    THE report (fixed names, one pair for the whole team, grows with every run):
      Endpoint_identity_master.csv            (active — live/gated)
      Endpoint_identity_master_inactive.csv   (dead + temporarily-down)
    plus ONE run-numbered pair per run (run history, traceable to its input):
      Endpoint_identity_runNN_YYYY-MM-DD_H-MMAM/PM.csv           (active)
      Endpoint_identity_inactive_runNN_YYYY-MM-DD_H-MMAM/PM.csv  (dead + down)
    and the run ledger (append-only, one row per run):
      Endpoint_identity_runs.csv — run_no, rendered_at, run files, row counts,
      new_endpoints_added_to_master (the DB-sync delta), master row counts.
    Every run: (1) writes its own run-numbered pair with ONLY its own rows;
    (2) merges its rows into the two fixed-name masters (dedupe key =
    endpoint_url, newest run wins; earlier timestamped reports are never read,
    merged, or removed); (3) appends its row to the ledger.
    (--no-master skips the master update + ledger; --cumulative is accepted
    for backward compatibility and ignored.)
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
import re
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

# Frozen endpoint_status vocabulary for the RENDERED CSV (user rule 2026-12-04:
# output must be consistent). Exactly these 8 classes; each may carry ONE short
# parenthetical reason — "DEAD (DNS NXDOMAIN)", "TEMPORARILY DOWN (Cloudflare 1042)".
# Blank or out-of-vocabulary statuses fail the render (error, not silent write).
# The probe sweep's internal TRANSIENT-DOWN token is canonicalized to
# TEMPORARILY DOWN; its other internal classes (SKIPPED, PROBE-ERROR,
# BLOCKED-SSRF) are NOT valid output statuses — the research agent must resolve
# them to a vocabulary class before render.
STATUS_CORE_RE = re.compile(
    r"^(OPEN|OAUTH-GATED|KEY-GATED|WAF-BLOCKED|RATE-LIMITED|UNREACHABLE|"
    r"TEMPORARILY DOWN|TEMPORARILY-DOWN|TRANSIENT-DOWN|DEAD)"
    r"(?:\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\))?\s*$",
    re.IGNORECASE,
)
# Canonical class written to the CSV for each accepted input spelling.
STATUS_CANON = {
    "OPEN": "OPEN",
    "OAUTH-GATED": "OAUTH-GATED",
    "KEY-GATED": "KEY-GATED",
    "WAF-BLOCKED": "WAF-BLOCKED",
    "RATE-LIMITED": "RATE-LIMITED",
    "UNREACHABLE": "UNREACHABLE",
    "TEMPORARILY DOWN": "TEMPORARILY DOWN",
    "TEMPORARILY-DOWN": "TEMPORARILY DOWN",
    "TRANSIENT-DOWN": "TEMPORARILY DOWN",
    "DEAD": "DEAD",
}
# Maximum length of the parenthetical reason — keeps statuses one consistent,
# compact shape (no prose paragraphs in a status cell).
MAX_STATUS_REASON = 80


def canonicalize_status(i, raw):
    """Validate + canonicalize one endpoint_status. Returns the canonical
    string (class + optional single parenthetical reason). Fails the render on
    blank, out-of-vocabulary, or malformed statuses — never writes them."""
    s = (raw or "").strip()
    if not s:
        fail("row %d: endpoint_status is empty — every row needs one of the 8 "
             "classes (OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / "
             "RATE-LIMITED / UNREACHABLE / TEMPORARILY DOWN / DEAD)" % (i + 1))
    m = STATUS_CORE_RE.match(s)
    if not m:
        fail("row %d: endpoint_status %r is not in the frozen vocabulary — "
             "expected one of OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / "
             "RATE-LIMITED / UNREACHABLE / TEMPORARILY DOWN / DEAD, optionally "
             "'CLASS (short reason)'" % (i + 1, s[:120]))
    cls, reason = m.group(1).upper(), (m.group(2) or "").strip()
    # Rename the probe sweep's internal token to the documented class name.
    cls = STATUS_CANON[cls]
    if reason:
        if len(reason) > MAX_STATUS_REASON:
            fail("row %d: status reason too long (%d chars, max %d): %r"
                 % (i + 1, len(reason), MAX_STATUS_REASON, reason[:100]))
        # Fold non-ASCII inside the reason, single spaces, no trailing period.
        reason = " ".join(ascii_fold(reason).split()).rstrip(".")
        if not reason:
            reason = ""
        else:
            reason = "(%s)" % reason
    return cls + (" " + reason if reason else "")


# Allowed special characters in a Name (user rule 2026-12-04) — folding must NOT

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
    return s.startswith("TEMPORARILY DOWN") or s.startswith("TRANSIENT-DOWN") \
        or s.startswith("TEMPORARILY-DOWN")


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
    status = canonicalize_status(i, raw["endpoint_status"])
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
# Fixed-name masters — THE team report (one pair, grows with every run).
MASTER_ACTIVE = "Endpoint_identity_master.csv"
MASTER_INACTIVE = "Endpoint_identity_master_inactive.csv"

# Run-numbered deliverables + ledger (2026-12-04 user rule): every run gets a
# sequential number so a 300/400-row input batch is traceable to its own file
# and provably covered by the master. Run files:
#   Endpoint_identity_runNN_YYYY-MM-DD_H-MMAM/PM.csv
#   Endpoint_identity_inactive_runNN_YYYY-MM-DD_H-MMAM/PM.csv
# Ledger (one row per run, appended, never rewritten):
#   Endpoint_identity_runs.csv — run_no, files, row counts, and
#   new_endpoints_added_to_master (what a DB-sync consumer must add this run).
RUN_PREFIX = "Endpoint_identity_run"
LEDGER_NAME = "Endpoint_identity_runs.csv"
LEDGER_HEADER = ["run_no", "rendered_at", "active_file", "inactive_file",
                 "active_rows", "inactive_rows", "new_endpoints_added_to_master",
                 "master_active_rows", "master_inactive_rows"]


def next_run_no(root):
    """Next sequential run number: max of ledger run_no and any existing
    runNN-prefixed files, +1 (starts at 1)."""
    nums = []
    led = os.path.join(root, LEDGER_NAME)
    if os.path.isfile(led):
        with open(led, newline="") as f:
            for r in csv.DictReader(f):
                try:
                    nums.append(int(r["run_no"]))
                except (ValueError, TypeError, KeyError):
                    pass
    for p in glob.glob(os.path.join(root, RUN_PREFIX + "[0-9]*_2*.csv")):
        m = re.match(RUN_PREFIX + r"(\d+)_", os.path.basename(p))
        if m:
            nums.append(int(m.group(1)))
    return (max(nums) + 1) if nums else 1


def append_ledger(root, row):
    """Append one run row to the ledger (create with header on first write).
    The ledger is append-only: earlier rows are never edited or removed."""
    path = os.path.join(root, LEDGER_NAME)
    new = not os.path.isfile(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(LEDGER_HEADER)
        w.writerow([row[c] for c in LEDGER_HEADER])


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
                    help="accepted for backward compatibility and ignored (masters "
                         "always merge now)")
    ap.add_argument("--no-master", action="store_true",
                    help="skip updating the fixed-name master files (write only the "
                         "timestamped run pair)")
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
    run_no = next_run_no(root)
    run_tag = "run%02d_" % run_no
    out_a = os.path.join(root, "%s%s%s.csv" % (ACTIVE_PREFIX, run_tag, stamp))
    out_i = os.path.join(root, "%s%s%s.csv" % (INACTIVE_PREFIX, run_tag, stamp))

    if args.cumulative:
        # Backward compatibility: --cumulative is now the DEFAULT behaviour for
        # the masters; the timestamped pair stays standalone. No-op.
        print("NOTE: --cumulative is now the default (masters always merge); "
              "flag ignored.", file=sys.stderr)

    # (1) Standalone timestamped run record — ONLY this run's rows, previous
    # timestamped reports never read, merged, or removed.
    write_csv(out_a, active)
    write_csv(out_i, inactive)

    # (2) THE team report: fixed-name masters, merged across all runs (dedupe
    # key = endpoint_url, newest run wins). Every team member sees the same
    # two files regardless of how the input was chunked or who ran it.
    if not args.no_master:
        m_a_path = os.path.join(root, MASTER_ACTIVE)
        m_i_path = os.path.join(root, MASTER_INACTIVE)
        prev_eps = {r["endpoint_url"] for r in load_master(m_a_path)} \
                 | {r["endpoint_url"] for r in load_master(m_i_path)}
        all_active = merge_master(load_master(m_a_path), active)
        all_inactive = merge_master(load_master(m_i_path), inactive)
        # A run's inactive verdict outranks a stale active row and vice versa.
        now_active = {r["endpoint_url"] for r in active}
        now_inactive = {r["endpoint_url"] for r in inactive}
        all_active = [r for r in all_active if r["endpoint_url"] not in now_inactive]
        all_inactive = [r for r in all_inactive if r["endpoint_url"] not in now_active]
        write_csv(m_a_path, all_active)
        write_csv(m_i_path, all_inactive)
        # Traceability: how many endpoints THIS run added to the master — the
        # delta a DB-sync consumer must add after an earlier load.
        new_eps = len({r["endpoint_url"] for r in rows} - prev_eps)
        append_ledger(root, {
            "run_no": run_no, "rendered_at": now.strftime("%Y-%m-%d %H:%M"),
            "active_file": os.path.basename(out_a),
            "inactive_file": os.path.basename(out_i),
            "active_rows": len(active), "inactive_rows": len(inactive),
            "new_endpoints_added_to_master": new_eps,
            "master_active_rows": len(all_active),
            "master_inactive_rows": len(all_inactive)})
        print("  master:    %d rows -> %s (+%d NEW endpoints this run)"
              % (len(all_active), m_a_path, new_eps), file=sys.stderr)
        print("             %d rows -> %s" % (len(all_inactive), m_i_path), file=sys.stderr)
    else:
        all_active, all_inactive = active, inactive

    mode = "master+run" if not args.no_master else "run pair only (no master update)"
    print("rendered run #%d: %d active + %d inactive rows (%s)" % (run_no, len(active), len(inactive), mode),
          file=sys.stderr)
    print("  run pair:  %d rows -> %s" % (len(active), out_a), file=sys.stderr)
    print("             %d rows -> %s" % (len(inactive), out_i), file=sys.stderr)
    if not args.no_master:
        print("  master:    %d rows -> %s" % (len(all_active), os.path.join(root, MASTER_ACTIVE)), file=sys.stderr)
        print("             %d rows -> %s" % (len(all_inactive), os.path.join(root, MASTER_INACTIVE)), file=sys.stderr)


if __name__ == "__main__":
    main()
