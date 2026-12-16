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
  - name-quality normalization (2026-12-08): tool-count/pack-size annotations
    and harness clauses (", number discarded") are stripped; a known
    gateway/registry host whose Name lacks its canonical prefix is a hard
    render ERROR.
  - Name-translation gate (2026-12-08): live/gated rows must carry
    name_source_title, name_source_language, name_english_rendering, and
    name_brand_tokens; non-ASCII names and an unchanged non-English source
    title are hard render errors. The gate does not judge translation quality.
  - Community generic-platform deployments require name_creator or
    name_deployment_prefix, and the final Name must carry that creator/prefix.
  - Duplicate names are a hard render ERROR within the batch and against the
    run master / fixed-name master. Disambiguate or consolidate.
  - Repeated endpoint sets are rejected BEFORE any write. Corrections replace
    their original batch only with --run-dir runN --batch-no K --overwrite;
    intentional re-probes use a NEW run with --allow-rerun. Batch pairs are the
    repeat-detection history; derived run/fixed masters are never scanned.
  - Active/inactive split (user rule 2026-12-06): OPEN / OAUTH-GATED / KEY-GATED
    -> active.csv; WAF-BLOCKED / RATE-LIMITED / UNREACHABLE (unconfirmed, attributes
    kept) + DEAD + TEMPORARILY DOWN + REMOVED -> inactive.csv. Both preserve
    input order.
  - RUN-FOLDER MODE is the ONLY layout (user rule 2026-12-06): all batches of
    one input set live flat in <root>/runN/ as batchK_active.csv /
    batchK_inactive.csv, plus the combined runN_master.csv /
    runN_master_inactive.csv (all batches, regenerated after every batch).
    No per-batch subfolders, no per-run master copies, no loose root CSVs.
    With no --run-dir the renderer starts the NEXT run folder itself.
    The fixed-name team masters Endpoint_identity_master.csv /
    Endpoint_identity_master_inactive.csv (dedupe key = endpoint_url, newest
    run wins) are written ONLY ON REQUEST via --update-master /
    --rebuild-master. (--no-master / --cumulative are accepted for backward
    compatibility and ignored.)
    After rendering, scripts/check_layout.py --root <root> must print
    LAYOUT: PASS before the report is delivered.
    No .bak files are written.

Input JSON (rows file): a list of objects, one per server, in INPUT ORDER.
Live/gated rows also require the Name-translation evidence fields:
  [{"endpoint_status": "...", "endpoint_url": "...", "name": "...",
    "distribution": "Official|Community", "category": "<4-value>",
    "name_source_title": "<vendor title, original language>",
    "name_source_language": "<English|Portuguese|Spanish|...>",
    "name_english_rendering": "<final English name after normalization>",
    "name_brand_tokens": ["<brand/acronym kept verbatim>", ...],
    "name_creator": "<required for a Community platform deployment when known>",
    "name_deployment_prefix": "<provider prefix when creator is unknown>"}, ...]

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
import glob
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from name_rules import (  # noqa: E402
    NAME_ALLOWED_OTHER,
    NAME_ALLOWED_SPECIALS,
    community_deployment_problem,
    gateway_prefix_problem,
    name_evidence_problem,
    strip_description_clause,
    strip_toolcount,
)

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
    r"TEMPORARILY DOWN|TEMPORARILY-DOWN|TRANSIENT-DOWN|DEAD|REMOVED)"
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
    # REMOVED = endpoint taken out of research (placeholder, deprecated/legacy
    # alias, consolidated transport sibling...). Inactive files only; the
    # parenthetical reason is mandatory so no removal is ever silent.
    "REMOVED": "REMOVED",
}
# Maximum length of the parenthetical reason — keeps statuses one consistent,
# compact shape (no prose paragraphs in a status cell).
MAX_STATUS_REASON = 80
MAX_REMOVED_REASON = 160  # removal reasons may name the kept/replacement URL


# Plain-English status reasons (user rule 2026-12-04: the team must be able to read
# WHY a row is inactive without knowing HTTP/Cloudflare codes). Known technical
# reasons are rewritten to readable text; already-readable reasons pass through.
_PLAIN_REASONS = [
    (r"\b1042\b", "Cloudflare could not reach the server behind it - usually temporary"),
    (r"\b(502|bad gateway)\b", "Server gateway error, 502 - usually temporary"),
    (r"\b(503|service unavailable)\b", "Service temporarily unavailable, 503"),
    (r"\b(504|gateway timeout)\b", "Server did not respond in time, 504 - usually temporary"),
    (r"\b(522|523|530)\b", "Server unreachable behind Cloudflare - usually temporary"),
    (r"nxdomain|dns", "Domain no longer exists, DNS lookup failed"),
    (r"deployment_not_found|platform", "Deployment was deleted from the hosting platform"),
    (r"\b410\b|gone", "Vendor permanently removed this endpoint, 410 Gone"),
    (r"\b404\b", "Endpoint not found, 404, on every path tried"),
    (r"timeout|timed out", "No response - connection timed out"),
]


KIND_TEXT = {
    "USER-INPUT-REQUIRED": "Placeholder URL, cannot be researched",
    "TRANSPORT-CONSOLIDATED": "Duplicate legacy transport",
    "DEPRECATED": "Deprecated endpoint",
    "ALIAS": "Alias of another endpoint",
    "NON-PRODUCTION": "Non-production endpoint (sandbox/preprod/staging/demo/uat)",
}


def plain_reason(reason):
    low = reason.lower()
    for pat, text in _PLAIN_REASONS:
        if re.search(pat, low) and len(reason) <= 40:  # short code-style reasons only
            return text
    return reason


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
    if cls == "REMOVED" and not reason:
        fail("row %d: REMOVED needs a parenthetical reason, e.g. "
             "'REMOVED (deprecated: superseded by <url>)'" % (i + 1))
    if reason:
        limit = MAX_REMOVED_REASON if cls == "REMOVED" else MAX_STATUS_REASON
        if len(reason) > limit:
            fail("row %d: status reason too long (%d chars, max %d): %r"
                 % (i + 1, len(reason), MAX_STATUS_REASON, reason[:100]))
        # Fold non-ASCII inside the reason, single spaces, no trailing period.
        reason = plain_reason(" ".join(ascii_fold(reason).split()).rstrip("."))
        if not reason:
            reason = ""
        else:
            reason = "(%s)" % reason
    return cls + (" " + reason if reason else "")


# Statuses that go to the ACTIVE file: only endpoints CONFIRMED live (answered an
# unauthenticated initialize, or gave an auth challenge). User rule 2026-12-06:
# WAF-BLOCKED, RATE-LIMITED and UNREACHABLE are NOT confirmed live — they go to the
# INACTIVE files (with the class + reason in the status cell, attributes kept)
# until a later re-probe confirms OPEN / OAUTH-GATED / KEY-GATED.
ACTIVE_CLASSES = ("OPEN", "OAUTH-GATED", "KEY-GATED")
INACTIVE_UNCONFIRMED = ("WAF-BLOCKED", "RATE-LIMITED", "UNREACHABLE")


def fail(msg):
    print("ERROR: %s" % msg, file=sys.stderr)
    sys.exit(2)


# Allowed special characters in a Name (user rule 2026-12-04) — folding must NOT
# strip these: _ # * @ : ! + / ( ) & -
# Single source of truth: name_rules.NAME_ALLOWED_SPECIALS (the validator keeps
# an independent copy by design; test_allowlist_tables_match pins them equal).
_NAME_ALLOWED_SPECIALS = set(NAME_ALLOWED_SPECIALS)
_NAME_ALLOWED_OTHER = set(NAME_ALLOWED_OTHER)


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
    """[RETIRED 2026-12-13 — the renderer NEVER normalizes a Name.]

    The Name is the resolved source title (vendor page verbatim; registry as
    fallback). The renderer must not rewrite it: any character outside
    letters/digits, the allowed specials (_ # * @ : ! + / ( ) & -), and
    space/period/comma is a RESOLUTION defect and HARD-FAILS the render
    (check_name_charset). The agent resolves the name correctly up front —
    '$199 Domains' -> '199 Domains' and "Martyn's Law" -> 'Martyns Law' happen
    at RESOLUTION time, never silently at render time."""
    raise NotImplementedError("strip_disallowed was retired 2026-12-13 — "
                              "use check_name_charset (hard fail, no rewrite)")


def disallowed_name_chars(v):
    """Characters in a (already ASCII-folded) Name outside the allowed set."""
    if not v:
        return []
    keep = _NAME_ALLOWED_SPECIALS | _NAME_ALLOWED_OTHER
    return sorted({ch for ch in v
                   if not ((ch.isascii() and ch.isalnum()) or ch in keep)})


def check_name_charset(i, folded_name, resolved_name):
    """RENDER-TIME Name charset gate (user rule 2026-12-13): the renderer never
    normalizes — a name carrying out-of-allowlist characters fails the render
    so the agent re-resolves it from the source title."""
    bad = disallowed_name_chars(folded_name)
    if bad:
        fail("row %d: name %r carries disallowed character(s) %s — the renderer "
             "does NOT rewrite names; re-resolve the source title so it uses "
             "only allowed characters (_ # * @ : ! + / ( ) & - plus "
             "letters/digits and source-carried space/period/comma). Worked "
             "fixes: \"$199 Domains\" -> \"199 Domains\"; \"Martyn's Law\" -> "
             "\"Martyns Law\"; \"Drivers' Hours\" -> \"Drivers Hours\""
             % (i + 1, (resolved_name or "")[:100],
                " ".join(repr(c) for c in bad)))


# Documented name-suffix exceptions (mirrors the parent renderer): MCP embedded
# inside a word ("MockMCP" — a letter immediately before MCP in the same token),
# or the name IS the protocol ("Model Context Protocol"). These take NO appended
# " MCP"; anything else that does not END in " MCP" fails the render.
# 2026-12-07: a DIGIT before MCP in the same token also counts ("Action2MCP").
_SUFFIX_EXCEPTION_RE = re.compile(r"[A-Za-z0-9]MCP|Model Context Protocol", re.IGNORECASE)


def check_name_suffix(i, name):
    """Name contract enforced at RENDER time (Name is a BLOCKER attribute —
    consistency is script-enforced, matching the validator's check): ends with
    exactly ' MCP' (one space, uppercase, last token), or a documented
    exception. Hard error otherwise — never written silently."""
    if not name:
        return  # blank allowed only where normalize_row already decides
    if name.endswith(" MCP"):
        return
    if _SUFFIX_EXCEPTION_RE.search(name):
        return
    fail("row %d: name %r does not end with ' MCP' (one space, uppercase, "
         "last token) and is not a documented exception (MCP embedded in a "
         "word, or 'Model Context Protocol')" % (i + 1, name[:100]))


def is_dead(status):
    return (status or "").strip().upper().startswith("DEAD")


def is_removed(status):
    return (status or "").strip().upper().startswith("REMOVED")


def is_transient(status):
    s = (status or "").strip().upper()
    return s.startswith("TEMPORARILY DOWN") or s.startswith("TRANSIENT-DOWN") \
        or s.startswith("TEMPORARILY-DOWN")


def is_active(status):
    s = (status or "").strip().upper()
    if is_dead(s) or is_transient(s) or is_removed(s):
        return False
    return any(s.startswith(c) for c in ACTIVE_CLASSES)


def normalize_name_value(value):
    """The single Name normalization pipeline used for both the final Name and
    the recorded English rendering, so the two are compared like-for-like.

    Folds ONLY letters/dashes (ã->a, — -> -) and applies the documented
    identity strips (tool counts, harness clauses, MCP suffix). It does NOT
    touch special characters — out-of-allowlist characters are a resolution
    defect caught by check_name_charset (hard fail), never a rewrite."""
    return ascii_fold(strip_description_clause(strip_toolcount((value or "").strip())))


def normalize_row(i, raw):
    """Validate + normalize one researched row. Returns a 5-column dict."""
    for col in BATCH_HEADER:
        if col not in raw:
            fail("row %d: missing key %r" % (i + 1, col))
    status = canonicalize_status(i, raw["endpoint_status"])
    endpoint = (raw["endpoint_url"] or "").strip()  # verbatim, never folded
    # Name-quality normalization (user rules 2026-12-08): tool counts and
    # harness/description clauses are not product identity — strip them
    # mechanically before the ASCII/allowed-character pass.
    name = normalize_name_value(raw["name"])
    distribution = (raw["distribution"] or "").strip()
    category = (raw["category"] or "").strip()

    if not endpoint:
        fail("row %d: endpoint_url is empty" % (i + 1))

    # Input-URL fidelity HARD GATE (user rule 2026-12-16): the renderer NEVER
    # modifies the user's endpoint URL, and it REFUSES TO RENDER a non-canonical
    # spelling — an empty path before a query string (RFC 3986 empty-path form)
    # must go back to the user, not into a production report. The canonical
    # form carries the root slash; both spellings reach the same handler.
    _ep = urllib.parse.urlsplit(endpoint)
    if _ep.scheme and _ep.netloc and _ep.path == "" and _ep.query:
        fail("row %d: NON-CANONICAL INPUT URL %r — empty path before the query "
             "string; the canonical spelling is %r. The URL is the user's input "
             "and is never silently rewritten: notify the user to confirm/correct "
             "it (both forms reach the same endpoint) and re-render."
             % (i + 1, endpoint,
                urllib.parse.urlunsplit((_ep.scheme, _ep.netloc, "/", _ep.query,
                                         _ep.fragment))))

    if is_dead(status) or is_removed(status):
        # DEAD / REMOVED rows carry no researched attributes.
        name = distribution = category = ""
    else:
        if not name:
            fail("row %d: live/gated row has an empty name" % (i + 1))
        # Charset gate BEFORE anything else: the renderer never rewrites a
        # name — out-of-allowlist characters are a resolution defect (2026-12-13).
        check_name_charset(i, name, raw["name"])
        check_name_suffix(i, name)
        gp = gateway_prefix_problem(endpoint, name)
        if gp:
            fail("row %d: %s" % (i + 1, gp))

        # Deterministic part of the translation contract. It does NOT judge
        # translation quality; it requires the LLM's translation evidence and
        # rejects non-ASCII / unchanged non-English source titles.
        source_title = (raw.get("name_source_title") or "").strip()
        source_language = (raw.get("name_source_language") or "").strip()
        english_rendering = (raw.get("name_english_rendering") or "").strip()
        for p in name_evidence_problem(
                name, source_title, source_language, english_rendering,
                raw.get("name_brand_tokens")):
            fail("row %d: %s" % (i + 1, p))
        for p in community_deployment_problem(
                endpoint, distribution, name,
                raw.get("name_creator"), raw.get("name_deployment_prefix")):
            fail("row %d: %s" % (i + 1, p))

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


# Fixed-name masters — THE team report (one pair, grows with every run).
MASTER_ACTIVE = "Endpoint_identity_master.csv"
MASTER_INACTIVE = "Endpoint_identity_master_inactive.csv"

# Run-numbered deliverables (2026-12-04 user rule): every run gets a
# sequential number so a 300/400-row input batch is traceable to its own file;
# the master merge (not a ledger) is the guarantee that every run is covered.
# Run files:
#   Endpoint_identity_runNN_YYYY-MM-DD_H-MMAM/PM.csv
#   Endpoint_identity_inactive_runNN_YYYY-MM-DD_H-MMAM/PM.csv
RUN_PREFIX = "Endpoint_identity_run"


def next_run_no(root):
    """Next sequential run number: max of any existing runNN-prefixed files, +1
    (starts at 1)."""
    nums = []
    for p in glob.glob(os.path.join(root, RUN_PREFIX + "[0-9]*_2*.csv")):
        m = re.match(RUN_PREFIX + r"(\d+)_", os.path.basename(p))
        if m:
            nums.append(int(m.group(1)))
    return (max(nums) + 1) if nums else 1


def next_run_folder(root):
    """Continuous run-folder numbering (user rule 2026-12-06): scan <root> for
    existing `runN` folders, return `run<max+1>`; empty root / none -> `run1`."""
    nums = []
    if os.path.isdir(root):
        for d in os.listdir(root):
            m = re.match(r"run(\d+)$", d)
            if m and os.path.isdir(os.path.join(root, d)):
                nums.append(int(m.group(1)))
    return "run%d" % ((max(nums) + 1) if nums else 1)


def load_master(path):
    """Load a fixed-name master. NEVER silently discards rows (user rule): a
    missing file returns [] (first render), but an UNRECOGNIZED header is a
    HARD ERROR — the master may hold the team's full history and must be fixed
    by a human, never blanked by a render."""
    if not os.path.isfile(path):
        return []
    with open(path, newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return []
    if rows[0] not in (BATCH_HEADER, OUTPUT_HEADER):
        fail("master %s has an unrecognized header %r — expected %s. The "
             "master is the team report and is NEVER silently overwritten; "
             "fix or rename it by hand, then re-render." %
             (path, rows[0][:6], "/".join(OUTPUT_HEADER)))
    skip = 1 if rows[0] == OUTPUT_HEADER else 0
    out = []
    for r in rows[1:]:
        r = r[skip:]
        r = (r + [""] * len(BATCH_HEADER))[: len(BATCH_HEADER)]
        out.append(dict(zip(BATCH_HEADER, [c.strip() for c in r])))
    return out


def batch_pair_paths(root, run_dir, batch_no):
    """Return the active/inactive paths for one source batch."""
    rd = os.path.join(root, run_dir)
    return (os.path.join(rd, "batch%d_active.csv" % batch_no),
            os.path.join(rd, "batch%d_inactive.csv" % batch_no))


def endpoint_signature(rows):
    """Order-independent endpoint identity used by the repeat guard."""
    return tuple(sorted({(r.get("endpoint_url") or "").strip().lower() for r in rows}))


def payload_signature(rows):
    """Order-independent rendered values; S.No and research evidence excluded."""
    return sorted(tuple(r.get(c, "") for c in BATCH_HEADER) for r in rows)


def scan_batch_pairs(root):
    """Load every runN/batchK pair, never derived masters, before any write."""
    if not os.path.isdir(root):
        return []
    batches = []
    run_names = [d for d in os.listdir(root)
                 if re.fullmatch(r"run\d+", d)
                 and os.path.isdir(os.path.join(root, d))]
    for run_dir in sorted(run_names, key=lambda d: int(d[3:])):
        rd = os.path.join(root, run_dir)
        numbers = set()
        for fname in os.listdir(rd):
            m = re.fullmatch(r"batch(\d+)_(?:active|inactive)\.csv", fname)
            if m:
                numbers.add(int(m.group(1)))
        for batch_no in sorted(numbers):
            pa, pi = batch_pair_paths(root, run_dir, batch_no)
            has_a, has_i = os.path.isfile(pa), os.path.isfile(pi)
            if has_a != has_i:
                fail("incomplete batch pair at %s/batch%d (active=%s, inactive=%s). "
                     "No files were written; restore the missing CSV before rendering."
                     % (run_dir, batch_no, has_a, has_i))
            active, inactive = load_master(pa), load_master(pi)
            rows = active + inactive
            batches.append({
                "run": run_dir, "batch": batch_no,
                "active": active, "inactive": inactive, "rows": rows,
                "endpoints": endpoint_signature(rows),
                "payload": payload_signature(rows),
            })
    return batches


def find_repeat(batches, rows, run_dir, same_run):
    """Find a matching batch first, then a whole run assembled from its batches."""
    endpoints = endpoint_signature(rows)
    if not endpoints:
        return None
    candidates = [b for b in batches if (b["run"] == run_dir) == same_run]
    for b in candidates:
        if b["endpoints"] == endpoints:
            return b
    runs = {}
    for b in candidates:
        runs.setdefault(b["run"], []).extend(b["rows"])
    for existing_run in sorted(runs, key=lambda d: int(d[3:])):
        existing_rows = runs[existing_run]
        if endpoint_signature(existing_rows) == endpoints:
            return {"run": existing_run, "batch": None, "rows": existing_rows,
                    "payload": payload_signature(existing_rows)}
    return None


def repeat_label(match):
    return ("%s/batch%d" % (match["run"], match["batch"])
            if match["batch"] is not None else "%s (all batches)" % match["run"])


def find_stray_masters(root):
    """Return [(path, kind)] for master files sitting OUTSIDE the canonical
    report-root pair — one directory level down (e.g. an archived run folder),
    plus any explicitly supplied --import-master paths. kind is 'active' or
    'inactive'. A stray master means the team history is split: the canonical
    master may be missing rows another master already has, and silently
    shipping the incomplete one is exactly the failure this guard prevents."""
    canonical = {os.path.normpath(os.path.join(root, MASTER_ACTIVE)): "active",
                 os.path.normpath(os.path.join(root, MASTER_INACTIVE)): "inactive"}
    found = []
    if not os.path.isdir(root):
        return found
    for name in sorted(os.listdir(root)):
        sub = os.path.join(root, name)
        if not os.path.isdir(sub):
            continue
        for fname, kind in ((MASTER_ACTIVE, "active"), (MASTER_INACTIVE, "inactive")):
            p = os.path.normpath(os.path.join(sub, fname))
            if os.path.isfile(p) and p not in canonical:
                found.append((p, kind))
    return found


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


def rebuild_masters(root):
    """Build the fixed-name masters from every run-numbered file in root, oldest
    run first (newest wins on endpoint_url; a later run's verdict outranks an
    earlier one in the other file). Run files are only read, never changed."""
    import re
    runs = {}
    for f in os.listdir(root):
        m = re.match(r"Endpoint_identity_(inactive_)?run(\d+)_.*\.csv$", f)
        if m:
            runs.setdefault(int(m.group(2)), {})["inactive" if m.group(1) else "active"] = \
                os.path.join(root, f)
    if not runs:
        fail("no run-numbered files found in %s" % root)
    all_a, all_i = [], []
    for n in sorted(runs):
        a = load_master(runs[n]["active"]) if "active" in runs[n] else []
        i = load_master(runs[n]["inactive"]) if "inactive" in runs[n] else []
        all_a, all_i = merge_master(all_a, a), merge_master(all_i, i)
        ina, iii = {r["endpoint_url"] for r in a}, {r["endpoint_url"] for r in i}
        all_a = [r for r in all_a if r["endpoint_url"] not in iii]
        all_i = [r for r in all_i if r["endpoint_url"] not in ina]
    write_csv(os.path.join(root, MASTER_ACTIVE), all_a)
    write_csv(os.path.join(root, MASTER_INACTIVE), all_i)
    print("rebuilt masters from %d run(s): %d active + %d inactive rows"
          % (len(runs), len(all_a), len(all_i)), file=sys.stderr)


def check_duplicate_names(rows):
    """Names are unique per report (user rule 2026-12-08). A same-name pair is
    never silently shipped: the researcher resolves it per the consolidated
    duplicate procedure (2026-12-13) before render."""
    seen = {}
    for i, r in enumerate(rows):
        n = (r.get("name") or "").strip().lower()
        if not n:
            continue
        if n in seen:
            fail("duplicate name %r at rows %d and %d — names must be unique per "
                 "report; keep only the updated, vendor-documented endpoint as "
                 "one row (region/capability/utility mounts retain qualified names)"
                 % (r["name"], seen[n] + 1, i + 1))
        seen[n] = i


def check_name_collisions(rows, existing, context):
    """Fail when a new row reuses a name already in an existing master for a
    DIFFERENT endpoint. This is the cross-run duplicate guard."""
    by_name = {}
    for r in existing:
        n = (r.get("name") or "").strip().lower()
        ep = (r.get("endpoint_url") or "").strip().lower()
        if n:
            by_name.setdefault(n, ep)
    for r in rows:
        n = (r.get("name") or "").strip().lower()
        ep = (r.get("endpoint_url") or "").strip().lower()
        if n and n in by_name and by_name[n] != ep:
            fail("name %r already exists in %s for endpoint %r (new endpoint %r) — "
                 "resolve per the consolidated duplicate procedure: keep only the "
                 "updated, vendor-documented endpoint as one row before rendering" % (r["name"], context, by_name[n], r["endpoint_url"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("rows", nargs="?", default=None,
                    help="researched-rows JSON (list, input order); omit only with "
                         "--rebuild-master")
    ap.add_argument("--root", default=None,
                    help="report root (default $MCP_ENDPOINT_IDENTITY_REPORT_DIR or cwd)")
    ap.add_argument("--batch", default=None, help="ignored (kept for backward compatibility)")
    ap.add_argument("--cumulative", action="store_true",
                    help="accepted for backward compatibility and ignored (masters "
                         "always merge now)")
    ap.add_argument("--removed", default=None,
                    help="removed.json from intake.py (or the agent): endpoints taken "
                         "out of research (placeholder, deprecated, legacy alias...). "
                         "Each is written to the INACTIVE files as 'REMOVED (reason)' "
                         "so no endpoint disappears silently.")
    ap.add_argument("--input-count", type=int, default=None,
                    help="number of input rows (intake 'input_rows'). Enables the "
                         "reconciliation check: input = researched rows + removed.json "
                         "entries (incl. exact duplicates); a mismatch FAILS the render "
                         "so no endpoint can vanish silently.")
    ap.add_argument("--next-run", action="store_true",
                    help="print the next run-folder name for --root (scans existing runN "
                         "folders; empty -> run1) and exit. Call ONCE per input set, then "
                         "pass that name as --run-dir to EVERY chunk of the set")
    ap.add_argument("--run-dir", default=None, metavar="NAME",
                    help="group this input's batches in <root>/NAME/ (e.g. run1): writes "
                         "batchK_active.csv + batchK_inactive.csv flat in that folder "
                         "(no per-batch subfolders) and regenerates NAME_master.csv + "
                         "NAME_master_inactive.csv = the combined master of ALL batches "
                         "in the folder")
    ap.add_argument("--batch-no", type=int, default=None,
                    help="batch number inside --run-dir (default: next free)")
    ap.add_argument("--overwrite", action="store_true",
                    help="replace an existing batch for a correction; requires explicit "
                         "--run-dir and --batch-no, the same endpoint set, and changed values")
    ap.add_argument("--allow-rerun", action="store_true",
                    help="permit an intentional re-probe of an existing endpoint set in a "
                         "NEW run folder; never permits a duplicate batch in an existing run")
    ap.add_argument("--no-master", action="store_true",
                    help="accepted for backward compatibility; per-run only is now the "
                         "DEFAULT (masters are never touched unless asked)")
    ap.add_argument("--update-master", action="store_true",
                    help="ALSO merge THIS run's rows into the fixed-name masters "
                         "(dedupe key = endpoint_url, newest wins). Off by default.")
    ap.add_argument("--rebuild-master", action="store_true",
                    help="build/refresh the fixed-name masters from ALL existing "
                         "run-numbered files in the report root (oldest run first, "
                         "newest wins). Needs no rows file; writes no run pair.")
    ap.add_argument("--import-master", action="append", default=[], metavar="PATH",
                    help="merge an additional master file (e.g. one found outside the "
                         "report root) into the canonical masters; repeatable. The "
                         "canonical master wins on any endpoint_url collision.")
    ap.add_argument("--merge-stray-masters", action="store_true",
                    help="merge master files found in subdirectories of the report root "
                         "into the canonical masters instead of failing")
    args = ap.parse_args()

    if args.next_run:
        print(next_run_folder(os.path.expanduser(
            args.root or os.environ.get("MCP_ENDPOINT_IDENTITY_REPORT_DIR") or os.getcwd())))
        return
    if args.rebuild_master:
        rebuild_masters(os.path.expanduser(
            args.root or os.environ.get("MCP_ENDPOINT_IDENTITY_REPORT_DIR") or os.getcwd()))
        return
    if not args.rows:
        fail("rows file required (or pass --rebuild-master)")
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
    # Run-folder mode is the ONLY layout. Before writing, read the current run order:
    # no --run-dir => start the NEXT run (max existing runN + 1; empty root => run1).
    # Chunks of one input set must all pass the SAME --run-dir (see --next-run).
    explicit_run_dir = args.run_dir is not None
    if not args.run_dir:
        args.run_dir = next_run_folder(root)
        print("NOTE: no --run-dir given -> starting new run folder %s" % args.run_dir,
              file=sys.stderr)
    if not re.match(r"run\d+$", args.run_dir):
        fail("--run-dir must look like run1, run2, ... (got %r)" % args.run_dir)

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
    check_duplicate_names(rows)

    active = [r for r in rows if is_active(r["endpoint_status"])]
    inactive = [r for r in rows if not is_active(r["endpoint_status"])]

    # Removed-endpoint tracking: every URL taken out of research is listed in the
    # inactive files with its reason (never silent). A removed URL that is also a
    # researched row (exact duplicate / same URL kept) is skipped — it is not a
    # distinct endpoint and must not displace the live row in the masters.
    if args.input_count is not None and not args.removed:
        removed_raw = []
        if args.input_count != len(raw_rows):
            fail("reconciliation failed: input has %d row(s) but only %d researched and no "
                 "--removed list was given." % (args.input_count, len(raw_rows)))
    if args.removed:
        with open(args.removed) as f:
            removed_raw = json.load(f)
        have = {r["endpoint_url"].lower() for r in rows}
        n_rm = 0
        for d in removed_raw:
            ep = (d.get("endpoint_url") or "").strip()
            if not ep or ep.lower() in have:
                continue
            have.add(ep.lower())
            reason = (d.get("reason") or d.get("action_needed") or "").strip()
            kind = (d.get("set_type") or d.get("kind") or "removed").strip().upper()
            if kind not in KIND_TEXT:
                fail("removed.json: unknown removal kind %r for %s — use one of %s"
                     % (kind, ep, " / ".join(sorted(KIND_TEXT))))
            label = KIND_TEXT[kind]
            text = "%s - %s" % (label, reason) if reason else label
            inactive.append(normalize_row(len(rows) + n_rm, {
                "endpoint_status": "REMOVED (%s)" % text.replace("(", "").replace(")", ""),
                "endpoint_url": ep, "name": "", "distribution": "", "category": ""}))
            n_rm += 1
        if args.input_count is not None and args.input_count != len(raw_rows) + len(removed_raw):
            fail("reconciliation failed: input has %d row(s) but %d researched + %d removed "
                 "= %d. An endpoint is missing from rows.json or removed.json - add it "
                 "(with a reason) before rendering."
                 % (args.input_count, len(raw_rows), len(removed_raw),
                    len(raw_rows) + len(removed_raw)))
        print("  removed:   %d endpoint(s) tracked in the inactive files" % n_rm, file=sys.stderr)

    # Repeat/correction preflight. This MUST stay before the first mkdir/write:
    # rejected reruns leave the report byte-for-byte untouched. Masters are not
    # scanned here; batch pairs are the source history and masters are derived.
    if args.overwrite and args.allow_rerun:
        fail("--allow-rerun cannot be combined with --overwrite. No files were written.")
    if args.overwrite and (not explicit_run_dir or args.batch_no is None):
        fail("--overwrite requires explicit --run-dir runN and --batch-no K. "
             "No files were written.")
    rd = os.path.join(root, args.run_dir)
    if args.allow_rerun and os.path.exists(rd):
        fail("--allow-rerun requires a NEW run folder; %s already exists. No files "
             "were written. Correct an existing batch with --run-dir %s --batch-no K "
             "--overwrite instead." % (args.run_dir, args.run_dir))

    batches = scan_batch_pairs(root)
    incoming_rows = active + inactive
    incoming_endpoints = endpoint_signature(incoming_rows)
    incoming_payload = payload_signature(incoming_rows)
    target = next((b for b in batches if b["run"] == args.run_dir
                   and b["batch"] == args.batch_no), None)

    if args.overwrite:
        if target is None:
            fail("--overwrite requires an existing target; %s/batch%s does not exist. "
                 "No files were written." % (args.run_dir, args.batch_no))
        if target["endpoints"] != incoming_endpoints:
            fail("--overwrite target %s/batch%d contains a different endpoint set. "
                 "No files were written. Omit --batch-no to append a distinct batch."
                 % (args.run_dir, args.batch_no))
        if target["payload"] == incoming_payload:
            fail("payload is unchanged from %s; there is no correction to apply. "
                 "No files were written." % repeat_label(target))
    else:
        same_run = find_repeat(batches, incoming_rows, args.run_dir, same_run=True)
        if same_run:
            detail = (" The payload is unchanged." if same_run["payload"] == incoming_payload
                      else " The researched values have changed.")
            if same_run["batch"] is not None:
                action = (" For a correction, use --run-dir %s --batch-no %d --overwrite."
                          % (same_run["run"], same_run["batch"]))
            else:
                action = " Correct the original batch(es) with --overwrite."
            fail("endpoint set already rendered in %s.%s No files were written.%s"
                 % (repeat_label(same_run), detail, action))
        other_run = find_repeat(batches, incoming_rows, args.run_dir, same_run=False)
        if other_run and not args.allow_rerun:
            detail = (" The payload is unchanged." if other_run["payload"] == incoming_payload
                      else " The researched values have changed.")
            if other_run["batch"] is not None:
                action = (" Correct the original with --run-dir %s --batch-no %d --overwrite, "
                          "or use --allow-rerun for an intentional new-run re-probe."
                          % (other_run["run"], other_run["batch"]))
            else:
                action = (" Correct the original batch(es) with --overwrite, or use "
                          "--allow-rerun for an intentional new-run re-probe.")
            fail("endpoint set already rendered in %s.%s No files were written.%s"
                 % (repeat_label(other_run), detail, action))
        if target is not None:
            fail("%s already exists; refusing to overwrite without --overwrite. No files "
                 "were written. Omit --batch-no to append a distinct batch, or use "
                 "--overwrite for an intentional correction." % repeat_label(target))

    run_no = next_run_no(root)

    if args.cumulative:
        # Backward compatibility: team masters are written ONLY with
        # --update-master / --rebuild-master; --cumulative is a no-op.
        print("NOTE: --cumulative is ignored (team masters are written only "
              "with --update-master / --rebuild-master).", file=sys.stderr)

    # (1) RUN FOLDER (user rule 2026-12-06): the batch files go
    # flat into <root>/runN/ as batchK_active.csv / batchK_inactive.csv (NO per-batch
    # subfolders), and runN_master.csv / runN_master_inactive.csv are regenerated as
    # the COMBINED master of every batch in that folder. No per-run master copies.
    if args.run_dir:
        # Check against source batches, excluding the batch being corrected so
        # its old rows cannot collide with their own replacements.
        existing_run_rows = []
        for b in batches:
            if b["run"] != args.run_dir:
                continue
            if args.overwrite and b["batch"] == args.batch_no:
                continue
            existing_run_rows.extend(b["rows"])
        if existing_run_rows:
            check_name_collisions(rows, existing_run_rows,
                                  "run batches in %s" % args.run_dir)
        ks = [b["batch"] for b in batches if b["run"] == args.run_dir]
        bk = args.batch_no or ((max(ks) + 1) if ks else 1)
        by_batch = {b["batch"]: b for b in batches if b["run"] == args.run_dir}

        # Build the combined masters fully in memory before replacing anything.
        # Newer active/inactive classifications supersede the opposite file too.
        comb_a, comb_i = [], []
        for k in sorted(set(ks + [bk])):
            if k == bk:
                batch_a, batch_i = active, inactive
            else:
                batch_a = by_batch[k]["active"]
                batch_i = by_batch[k]["inactive"]
            comb_a = merge_master(comb_a, batch_a)
            comb_i = merge_master(comb_i, batch_i)
            now_a = {r["endpoint_url"] for r in batch_a}
            now_i = {r["endpoint_url"] for r in batch_i}
            comb_a = [r for r in comb_a if r["endpoint_url"] not in now_i]
            comb_i = [r for r in comb_i if r["endpoint_url"] not in now_a]

        os.makedirs(rd, exist_ok=True)
        write_csv(os.path.join(rd, "batch%d_active.csv" % bk), active)
        write_csv(os.path.join(rd, "batch%d_inactive.csv" % bk), inactive)
        write_csv(os.path.join(rd, "%s_master.csv" % args.run_dir), comb_a)
        write_csv(os.path.join(rd, "%s_master_inactive.csv" % args.run_dir), comb_i)
        print("  run folder %s: batch%d %s; combined master %d active / %d inactive"
              % (rd, bk, "corrected" if args.overwrite else "added",
                 len(comb_a), len(comb_i)), file=sys.stderr)

    # (2) THE team report: fixed-name masters, merged across all runs (dedupe
    # key = endpoint_url, newest run wins). Every team member sees the same
    # two files regardless of how the input was chunked or who ran it.
    if args.update_master and not args.no_master:
        m_a_path = os.path.join(root, MASTER_ACTIVE)
        m_i_path = os.path.join(root, MASTER_INACTIVE)
        existing_fixed_master = (load_master(m_a_path) + load_master(m_i_path))
        if existing_fixed_master:
            check_name_collisions(rows, existing_fixed_master,
                                  "fixed masters %s / %s"
                                  % (MASTER_ACTIVE, MASTER_INACTIVE))

        # Master-coverage guard (2026-12-05): a master found outside the
        # canonical pair means team history is split. Never silently ship the
        # incomplete canonical master — fail with instructions, or merge when
        # the caller explicitly asks for it.
        strays = find_stray_masters(root)
        imports = []
        for p in args.import_master:
            p = os.path.normpath(os.path.expanduser(p))
            if not os.path.isfile(p):
                fail("--import-master path does not exist: %s" % p)
            kind = "inactive" if os.path.basename(p).endswith("_inactive.csv") else "active"
            imports.append((p, kind))
        if strays and not args.merge_stray_masters:
            fail("master(s) found outside the canonical report root: %s. The team "
                 "history is split and the canonical master may be missing rows. "
                 "Re-run with --merge-stray-masters to merge them, or archive/move "
                 "them first." % ", ".join(p for p, _ in strays))
        extra = (strays + imports) if args.merge_stray_masters else imports

        base_active = []
        base_inactive = []
        for p, kind in extra:
            if kind == "inactive":
                base_inactive = merge_master(base_inactive, load_master(p))
            else:
                base_active = merge_master(base_active, load_master(p))
            print("  merged master: %s -> %s" % (p, kind), file=sys.stderr)
        # Canonical master is loaded AFTER the strays, so it wins on collisions.
        all_active = merge_master(merge_master(base_active, load_master(m_a_path)), active)
        all_inactive = merge_master(merge_master(base_inactive, load_master(m_i_path)), inactive)
        # A run's inactive verdict outranks a stale active row and vice versa.
        now_active = {r["endpoint_url"] for r in active}
        now_inactive = {r["endpoint_url"] for r in inactive}
        all_active = [r for r in all_active if r["endpoint_url"] not in now_inactive]
        all_inactive = [r for r in all_inactive if r["endpoint_url"] not in now_active]
        write_csv(m_a_path, all_active)
        write_csv(m_i_path, all_inactive)
        print("  master:    %d rows -> %s" % (len(all_active), m_a_path), file=sys.stderr)
        print("             %d rows -> %s" % (len(all_inactive), m_i_path), file=sys.stderr)
    else:
        all_active, all_inactive = active, inactive

    do_master = args.update_master and not args.no_master
    mode = "master+run" if do_master else "run pair only (masters untouched)"
    print("rendered run #%d: %d active + %d inactive rows (%s)" % (run_no, len(active), len(inactive), mode),
          file=sys.stderr)
    if do_master:
        print("  master:    %d rows -> %s" % (len(all_active), os.path.join(root, MASTER_ACTIVE)), file=sys.stderr)
        print("             %d rows -> %s" % (len(all_inactive), os.path.join(root, MASTER_INACTIVE)), file=sys.stderr)

    # Automatic layout audit after every render (hard output contract): the
    # report root must hold ONLY runN/ folders (+ team masters on request).
    # Catches agent-improvised batch_*/ folders, loose root CSVs and scratch
    # leaks even when the agent skips the manual check_layout.py step.
    try:
        import check_layout
        violations, warnings = check_layout.audit(root, team_masters_requested=do_master)
        for w in warnings:
            print("LAYOUT WARNING: " + w, file=sys.stderr)
        if violations:
            for v in violations:
                print("LAYOUT VIOLATION: " + v, file=sys.stderr)
            print("LAYOUT: FAIL — fix every violation before delivering (merge "
                  "stray rows into runN/, never drop them), then re-run "
                  "scripts/check_layout.py --root %s" % root, file=sys.stderr)
            raise SystemExit(1)
        else:
            print("LAYOUT: PASS", file=sys.stderr)
    except Exception as e:  # the audit must never break a successful render
        print("LAYOUT: audit could not run (%s) — run scripts/check_layout.py "
              "--root %s manually before delivering" % (e, root), file=sys.stderr)


if __name__ == "__main__":
    main()
