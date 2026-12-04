#!/usr/bin/env python3
"""
mcp-endpoint-identity-validator — Phase 2 deterministic checks.

Schema/rule conformance for the frozen 5-column batch CSV produced by
/mcp-endpoint-identity. NO network calls. Same input => same output.

Usage:
  validate.py <batch.csv>        # header + per-row rule checks
  validate.py <report_dir>       # validates every 5-column batch CSV in it
  validate.py --schema           # print the expected schema and exit
  validate.py --version          # print version and exit

Exit code: 0 = no defects, 1 = defects found (details on stdout), 2 = usage error.

Security posture (enterprise grade):
  - Read-only: never writes to or mutates any inspected file.
  - No network, no subprocess, no eval/exec, no GitHub API.
  - CSV formula-injection defense: every untrusted cell value echoed into a
    defect line is sanitized (leading = + - @ and control chars escaped) so a
    report opened in Excel/Sheets cannot execute a payload.
  - Symlink rejection: inspected files that are symlinks are refused (prevents
    exfiltrating arbitrary local file content into the report).
  - Resource bound: input files larger than MAX_BYTES are refused.
"""

__version__ = "1.4.1"

import csv
import os
import re
import sys
import urllib.parse

# Resource bound: refuse pathologically large inputs (DoS guard).
MAX_BYTES = 10 * 1024 * 1024  # 10 MiB is far above any legitimate report

# CSV formula-injection: characters that make a spreadsheet treat a cell as a
# formula when the report is opened. Prefix with a single quote to neutralize.
_FORMULA_LEAD = ("=", "+", "-", "@", "\t", "\r", "\n")

# Frozen 5-column batch contract (endpoint_status first after the optional leading S.No serial column).
BATCH_HEADER = ["endpoint_status", "endpoint_url", "name", "distribution", "category"]

# Closed vocabularies (anti-invention).
DISTRIBUTION_VALUES = {"Official", "Community"}
CATEGORY_VALUES = {
    "File and Document Management",
    "Developer and Coding Tools",
    "Data and Information Retrieval",
    "Productivity and Communication",
}

# endpoint_status classes that carry NO researched attributes (name/distribution/
# category must be EMPTY). Matches the dead-row rule; TEMPORARILY DOWN keeps its
# attributes (it is not dead).
DEAD_STATUS_RE = re.compile(r"^\s*(DEAD|REMOVED)\b", re.IGNORECASE)  # REMOVED = tracked removal, blank attrs

# Frozen endpoint_status vocabulary (consistency contract, 2026-12-04): exactly
# these 8 classes, each optionally followed by ONE short parenthetical reason.
# Blank, out-of-vocabulary, or free-prose statuses are defects.
STATUS_RE = re.compile(
    r"^(OPEN|OAUTH-GATED|KEY-GATED|WAF-BLOCKED|RATE-LIMITED|UNREACHABLE|"
    r"TEMPORARILY DOWN|DEAD|REMOVED)"
    r"(?:\s*\([^()]*(?:\([^()]*\)[^()]*)*\))?\s*$"
)

# A name that must NOT carry the appended " MCP" suffix (documented exceptions,
# mirroring the parent validator): MCP embedded inside a word (a letter
# immediately before MCP in the same token — "MockMCP"), or the name IS the
# protocol ("Model Context Protocol"). MCP anywhere ELSE in the name (e.g.
# "Pro MCP Documentation") is NOT an exception — such a name is a defect.
_SUFFIX_EXCEPTION_RE = re.compile(r"[A-Za-z]MCP|Model Context Protocol")

# Unresolved template token in an endpoint_url (placeholder drop rule).
_TOKEN_RE = re.compile(r"\{[^{}]+\}")


def sanitize(value):
    """Neutralize CSV formula-injection when echoing an untrusted cell."""
    if value is None:
        return ""
    s = str(value)
    if s and s[0] in _FORMULA_LEAD:
        return "'" + s
    return s


def defect(defects, check, detail):
    defects.append("[%s] %s" % (check, detail))


def review(reviews, check, detail):
    """Human Review Queue entry — a SUSPICIOUS pattern that is NOT automatically
    a defect: two endpoints legitimately sharing one name (distinct community
    builds, same-name products from different vendors) is possible, so dup-name
    is never auto-removed and never fails the report. It is surfaced for a human
    to confirm distinct-product evidence or disambiguate the names."""
    reviews.append("[%s] %s" % (check, detail))


def preflight(path):
    """Refuse symlinks, missing files, and oversize inputs. Returns None or error."""
    if os.path.islink(path):
        return "refused: symlink (%s)" % path
    if not os.path.isfile(path):
        return "not a file: %s" % path
    if os.path.getsize(path) > MAX_BYTES:
        return "refused: input larger than %d bytes (%s)" % (MAX_BYTES, path)
    return None


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.reader(fh))


def name_base(name):
    """Strip a trailing ' MCP' (and a trailing 'Server') for base comparisons."""
    n = name.strip()
    if n.endswith(" MCP"):
        n = n[:-4]
    return n.strip()


# Path segments that are transport mounts / api scaffolding / version markers,
# NOT product identity. Stripped when computing the same-server candidate key so
# path variants of ONE server (…/mcp, …/sse, …/api/mcp, …/mcp/v1, bare root)
# cluster. A leftover DISTINCT segment (e.g. "admin" from /mcp-admin) still
# separates genuinely different products on one host.
_NOISE_SEGMENTS = {"mcp", "sse", "api", "v1", "v2", "v3", "mcp-server", "server"}


def same_server_key(url):
    """Normalized (host, meaningful-path, query-product) key — two URLs sharing
    it are PROBABLY one server via a different mount/transport. Candidate, not
    auto-verdict. The `tools` AND `actors` query parameters are product identity
    on multi-tenant gateways (mcp.apify.com?tools=<actor> / ?actors=<actor>
    serves a DIFFERENT product per actor), so they are part of the key: same
    host + different `tools`/`actors` value = distinct rows, NOT a same-server
    candidate. (2026-12-05: `actors` was previously ignored, flagging two
    distinct Apify actor packs as one server.)"""
    try:
        p = urllib.parse.urlsplit((url or "").strip())
    except Exception:
        return None
    host = (p.netloc or "").lower()
    if not host:
        return None
    segs = [s for s in (p.path or "").lower().split("/") if s]
    meaningful = [s for s in segs if s not in _NOISE_SEGMENTS]
    q = urllib.parse.parse_qs(p.query or "", keep_blank_values=True)
    product = tuple(sorted(v.lower() for k in ("tools", "actors")
                           for v in q.get(k, []) if v))
    return (host, tuple(meaningful), product)


# Allowed special characters in a Name (user rule 2026-12-04 — the ONLY specials
# permitted): _ # * @ : ! + / ( ) & -  — plus letters, digits, spaces, periods,
# commas, apostrophes. Anything else is a defect.
_NAME_ALLOWED_SPECIALS = set("_#*@:!+/()&-")
_NAME_ALLOWED_OTHER = set(" .,'")  # space, period, comma, apostrophe


def check_name_chars(name, defects, where):
    """Flag any Name character outside the allowed set (letters, digits, and the
    allowed specials _ # * @ : ! + / ( ) & -  plus space/period/comma/apostrophe)."""
    bad = {}
    for ch in name:
        if ch.isalnum() or ch in _NAME_ALLOWED_SPECIALS or ch in _NAME_ALLOWED_OTHER:
            continue
        bad[ch] = bad.get(ch, 0) + 1
    if bad:
        defect(defects, "name-chars",
               "%s: name contains disallowed special character(s) %s — only "
               "_ # * @ : ! + / ( ) & - are permitted: %r"
               % (where, " ".join(sorted("%r" % c for c in bad)), sanitize(name)))


def check_name(name, defects, where):
    """Name must end with exactly ' MCP' (unless a documented exception) and use
    only allowed special characters."""
    n = name.strip()
    if not n:
        defect(defects, "name-blank", "%s: name is empty" % where)
        return
    check_name_chars(n, defects, where)
    if n.endswith(" MCP"):
        # exactly one space before MCP, uppercase, last token
        if not re.search(r"\sMCP$", n):
            defect(defects, "name-suffix",
                   "%s: name does not end with ' MCP' (one space, uppercase): %r"
                   % (where, sanitize(name)))
        return
    # No ' MCP' suffix — allowed only for documented exceptions (MCP embedded
    # in a word, or the protocol itself). MCP elsewhere in the name is NOT an
    # exception: "Pro MCP Documentation" fails here.
    if _SUFFIX_EXCEPTION_RE.search(n):
        return  # MockMCP / Model Context Protocol
    defect(defects, "name-suffix",
           "%s: name missing mandatory ' MCP' suffix: %r" % (where, sanitize(name)))


def check_distribution(value, defects, where):
    v = value.strip()
    if v not in DISTRIBUTION_VALUES:
        defect(defects, "distribution-value",
               "%s: distribution must be exactly Official or Community, got %r"
               % (where, sanitize(value)))


def check_category(value, defects, where):
    v = value.strip()
    if not v:
        defect(defects, "category-blank",
               "%s: category is blank on a live/gated row (must be classified "
               "into the 4-value taxonomy)" % where)
        return
    if v not in CATEGORY_VALUES:
        defect(defects, "category-invented",
               "%s: category %r is not one of the 4 allowed values (invented "
               "value forbidden)" % (where, sanitize(value)))


def check_endpoint_url(value, defects, where):
    v = value.strip()
    if not v:
        defect(defects, "endpoint-blank", "%s: endpoint_url is empty" % where)
        return
    if _TOKEN_RE.search(v):
        defect(defects, "endpoint-placeholder",
               "%s: endpoint_url contains an unresolved {token} placeholder "
               "(should have been dropped at Step 0): %r" % (where, sanitize(value)))


def validate_batch(path):
    defects = []
    reviews = []
    err = preflight(path)
    if err:
        print("ERROR: %s" % err)
        return 2
    rows = read_csv(path)
    if not rows:
        print("ERROR: empty CSV: %s" % path)
        return 2

    header = [h.strip() for h in rows[0]]
    if header[:1] == ["S.No"]:
        # Leading serial-number column: must run 1..N; the 5 contract columns follow.
        for k, r in enumerate(rows[1:], 1):
            if any(r) and (r[0].strip() != str(k)):
                defect(defects, "s.no", "row %d: S.No %r should be %d" % (k + 1, r[0], k))
        rows = [r[1:] for r in rows]
        header = header[1:]
    if header != BATCH_HEADER:
        defect(defects, "header",
               "batch header mismatch.\n  expected: %s\n  got:      %s"
               % (",".join(BATCH_HEADER), ",".join(sanitize(h) for h in header)))

    seen_pairs = {}
    seen_names = {}
    seen_ssk = {}
    data_rows = rows[1:]

    for i, row in enumerate(data_rows):
        line = i + 2  # 1-indexed + header
        where = "row %d" % line
        # Pad short rows so indexing is safe.
        row = (row + [""] * len(BATCH_HEADER))[: len(BATCH_HEADER)]
        status, endpoint, name, distribution, category = [c.strip() for c in row]

        if not any(row):
            continue  # fully blank line

        is_dead = bool(DEAD_STATUS_RE.match(status))

        # Frozen status vocabulary (consistency contract): every row carries one
        # of the 8 classes, optionally 'CLASS (short reason)'.
        if not STATUS_RE.match(status):
            defect(defects, "status-vocabulary",
                   "%s: endpoint_status %r is not in the frozen vocabulary "
                   "(OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / RATE-LIMITED / "
                   "UNREACHABLE / TEMPORARILY DOWN / DEAD, optionally 'CLASS "
                   "(short reason)')" % (where, sanitize(status[:80])))

        if re.match(r"^\s*REMOVED\b", status, re.IGNORECASE):
            # tracked removal: a placeholder URL is EXPECTED here (that is why it was removed)
            if not endpoint:
                defect(defects, "endpoint-blank", "%s: endpoint_url is empty" % where)
        else:
            check_endpoint_url(endpoint, defects, where)

        # Same-server CANDIDATE (path-variant / host-alias) — runs on every row
        # regardless of status: two rows sharing a normalized (host, meaningful
        # path) key are probably one server and must have been consolidated or
        # justified as distinct products.
        ssk = same_server_key(endpoint)
        if ssk is not None:
            if ssk in seen_ssk:
                prev_line, prev_url = seen_ssk[ssk]
                defect(defects, "same-server-candidate",
                       "%s: endpoint %r shares a same-server key with row %d %r "
                       "(path-variant / mount alias) — should be ONE consolidated "
                       "row per vendor server.json remotes[], or carry explicit "
                       "distinct-product evidence" %
                       (where, sanitize(endpoint), prev_line, sanitize(prev_url)))
            else:
                seen_ssk[ssk] = (line, endpoint)

        if is_dead:
            # DEAD rows carry no researched attributes.
            if name or distribution or category:
                defect(defects, "dead-attrs",
                       "%s: DEAD row must leave name/distribution/category EMPTY "
                       "(got name=%r distribution=%r category=%r)"
                       % (where, sanitize(name), sanitize(distribution),
                          sanitize(category)))
        else:
            check_name(name, defects, where)
            check_distribution(distribution, defects, where)
            check_category(category, defects, where)

            # Duplicate (name, endpoint) pair detection (same-server dups).
            if endpoint:
                key = (name_base(name).lower(), endpoint.lower())
                if key in seen_pairs:
                    defect(defects, "dup-name-endpoint",
                           "%s: duplicate (name, endpoint) pair also seen at row "
                           "%d: %r / %r" % (where, seen_pairs[key],
                                            sanitize(name), sanitize(endpoint)))
                else:
                    seen_pairs[key] = line

            # Same normalized Name on distinct endpoints — ALERT, not a defect.
            # Two endpoints CAN legitimately share one name (distinct community
            # builds, same-name products from different vendors). Never
            # auto-remove a row for this; surface it for human confirmation of
            # distinct-product evidence (or name disambiguation).
            nb = name_base(name).lower()
            if nb:
                if nb in seen_names and seen_names[nb][0] != endpoint.lower():
                    review(reviews, "dup-name",
                           "%s: name %r also used for a different endpoint at row "
                           "%d (%r) — LEGITIMATE same-name products are allowed; "
                           "confirm distinct-product evidence or disambiguate the "
                           "names (never auto-drop a row)"
                           % (where, sanitize(name), seen_names[nb][1],
                              sanitize(seen_names[nb][0])))
                else:
                    seen_names.setdefault(nb, (endpoint.lower(), line))

    return defects, reviews


def print_schema():
    print("Expected batch header (5 columns, endpoint_status first):")
    print("  " + ",".join(BATCH_HEADER))
    print("distribution: one of {%s}" % ", ".join(sorted(DISTRIBUTION_VALUES)))
    print("category: one of:")
    for c in sorted(CATEGORY_VALUES):
        print("  - " + c)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    if argv[0] == "--version":
        print(__version__)
        return 0
    if argv[0] == "--schema":
        print_schema()
        return 0

    path = argv[0]
    # A directory validates every 5-column batch CSV found in it (masters +
    # run-numbered pairs alike). Any FAIL in any file makes the exit code 1.
    if os.path.isdir(path):
        targets = sorted(
            p for p in (os.path.join(path, f) for f in os.listdir(path))
            if os.path.isfile(p) and not os.path.islink(p) and p.endswith(".csv"))
        if not targets:
            print("ERROR: no .csv files found in directory: %s" % path)
            return 2
        all_defects = []
        all_reviews = []
        for t in targets:
            result = validate_batch(t)
            if isinstance(result, int):
                return result  # preflight/usage error already printed
            d, r = result
            if d:
                print("FAIL — %d defect(s) in %s:" % (len(d), t))
                for x in d:
                    print("  " + x)
                all_defects.extend((t, x) for x in d)
            else:
                print("PASS — %s conforms to the 5-column identity contract." % t)
            all_reviews.extend((t, x) for x in r)
        if all_reviews:
            print("\nHUMAN REVIEW QUEUE — %d item(s) across %d file(s) (not "
                  "defects — legitimate same-name endpoints are allowed; "
                  "confirm or disambiguate):"
                  % (len(all_reviews), len({t for t, _ in all_reviews})))
            for t, r in all_reviews:
                print("  %s: %s" % (os.path.basename(t), r))
        if all_defects:
            return 1
        return 0
    result = validate_batch(path)
    if isinstance(result, int):
        return result  # preflight/usage error already printed
    defects, reviews = result

    if defects:
        print("FAIL — %d defect(s) in %s:" % (len(defects), path))
        for d in defects:
            print("  " + d)
        if reviews:
            print("\nHUMAN REVIEW QUEUE — %d item(s) (not defects — legitimate "
                  "same-name endpoints are allowed; confirm or disambiguate):"
                  % len(reviews))
            for r in reviews:
                print("  " + r)
        return 1
    if reviews:
        print("PASS — %s conforms to the 5-column identity contract." % path)
        print("\nHUMAN REVIEW QUEUE — %d item(s) (not defects — legitimate "
              "same-name endpoints are allowed; confirm or disambiguate):"
              % len(reviews))
        for r in reviews:
            print("  " + r)
        return 0
    print("PASS — %s conforms to the 5-column identity contract." % path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
