#!/usr/bin/env python3
"""
mcp-endpoint-identity-validator — Phase 2 deterministic checks.

Schema/rule conformance for the frozen 5-column batch CSV produced by
/mcp-endpoint-identity. NO network calls. Same input => same output.

Name checks are deterministic only: ASCII/script, suffix, allowed characters,
tool-count/harness strips, gateway prefix, and duplicate names. Semantic
translation quality is the independent reviewer's structured verdict.

Usage:
  validate.py <batch.csv>        # header + per-row rule checks
  validate.py <report_dir>       # validates every 5-column batch CSV in it
  validate.py <batch.csv> --name-verdicts reviewer.json
                                 # also enforce structured language verdicts
  validate.py <report_dir> --handoff
                                 # handoff gate: structured verdicts are required
                                 # and unresolved same-server candidates fail
  validate.py --schema           # print the expected schema and exit
  validate.py --version          # print version and exit

Offline/review mode is the default: Human Review items are visible but do not
change the exit code. --handoff is the release gate. Exit code: 0 = no defects
(and, in handoff mode, no unresolved same-server candidates), 1 = defects found,
2 = usage error.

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

__version__ = "1.15.0"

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

# Title surfaces a Name's LETTER CASE may be read from (casing authority,
# 2026-12-15). Running prose is deliberately absent: a name lifted mid-sentence
# carries sentence casing, not vendor intent.
NAME_CASING_SURFACES = frozenset({
    "h1", "jsonld", "json-ld", "breadcrumb", "title", "html-title",
    "og:title", "ogtitle", "twitter:title", "nav", "card", "nav-card",
})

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
    r"(?:\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\))?\s*$"
)
MAX_STATUS_REASON = 80
MAX_REMOVED_REASON = 160
INACTIVE_CLASSES = {
    "WAF-BLOCKED", "RATE-LIMITED", "UNREACHABLE", "TEMPORARILY DOWN",
    "DEAD", "REMOVED",
}

# A name that must NOT carry the appended " MCP" suffix (documented exceptions,
# mirroring the parent validator): MCP embedded inside a word (a letter
# immediately before MCP in the same token — "MockMCP"), or the name IS the
# protocol ("Model Context Protocol"). MCP anywhere ELSE in the name (e.g.
# "Pro MCP Documentation") is NOT an exception — such a name is a defect.
# 2026-12-07: a DIGIT before MCP in the same token also counts ("Action2MCP").
_SUFFIX_EXCEPTION_RE = re.compile(r"[A-Za-z0-9]MCP|^Model Context Protocol$")
TECHNICAL_TERMS = ("dag-pb", "dag-cbor", "cidv1", "cidv0", "unixfs")
# Vendor-verified brand phrases (2026-12-14): when the full brand phrase is
# present in the name, its tokens are brand, not foreign descriptors.
# "Preco Justo" — logo/footer brand "Preço Justo AI" at https://precojusto.ai
# (ASCII-folded per the naming rules). A bare "preco" outside this phrase
# still fires the backstop.
BRAND_PHRASES = ("preco justo",)

# --- Name-quality traps (2026-12-08 user rules) ------------------------------
# Tool counts / pack-size annotations are endpoint configuration, not product
# identity. Harness clauses ("number discarded") are not name tokens. Names are
# English (brands/acronyms excepted). Known gateway hosts carry a canonical
# registry prefix: <Registry> <Underlying Product> MCP.
TOOLCOUNT_RE = re.compile(
    r"""
    \b\d+\s*-\s*Tool\s+Pack\b
    | \(\s*\d+\s+Tools?\b[^)]*\)
    | \(\s*part\s+\d+\s*,[^)]*\)
    | \(\s*\d+\s+Tools?\s+incl\.[^)]*\)
    """,
    re.IGNORECASE | re.VERBOSE,
)
DESCRIPTION_LEAK_RE = re.compile(
    r",\s*[A-Za-z][A-Za-z0-9-]*\s+discarded\b",
    re.IGNORECASE,
)
FOREIGN_TOKENS = {
    "certidao", "certidoes", "negativa", "feitos", "debitos", "processos",
    "processo", "empregador", "precos", "preco", "marcas", "alertas", "baja",
    "nuevos", "negocios", "sancoes", "punidas", "procedimentos", "pesquisa",
    "trabalho", "publico", "ministerio", "autonomos", "empresas", "cataluna",
    "iglesia", "catolica", "agentes",
    "trau", "dich", "raus",
    "muziek", "maken",
    "mors", "dag",
    "avec",
}
FOREIGN_TOKEN_RE = re.compile(
    r"\b(" + "|".join(sorted(map(re.escape, FOREIGN_TOKENS))) + r")\b",
    re.IGNORECASE,
)
FOREIGN_PAREN_RE = re.compile(r"\(([^()]*)\)")

# Host substring -> canonical registry prefix. Deliberately duplicated from the
# researcher's name_rules.py (this validator is an independent no-trust checker);
# a test asserts the two tables match.
GATEWAY_PREFIXES = (
    ("agent-observatory-sensor.nolimit-observatory.workers.dev", "Open Agent Utility Index"),
    ("gateway.pipeworx.io", "Pipeworx"),
    ("api.mcp.ai", "MCP.ai"),
    ("mcp.apify.com", "Apify"),
    ("apify.actor", "Apify"),
    ("cotlet.dev", "Cotlet"),
    ("usefulapi.io", "UsefulAPI"),
    ("api.universalmcp.app", "Universal MCP"),
    ("api.superglue.cloud", "superglue"),
    ("smithery.ai", "Smithery"),
    ("waystation", "Waystation"),
    ("agishub", "Agishub"),
    ("olyport", "Olyport"),
    ("doc2mcp", "Doc2MCP"),
)
GATEWAY_EXCEPTIONS = (
    "nexgendata-mcp-proxy.steve-corbeil.workers.dev",
)


def gateway_prefix_for(url):
    host = (urllib.parse.urlsplit((url or "").strip()).hostname or "").lower()
    if not host or any(x in host for x in GATEWAY_EXCEPTIONS):
        return None
    for needle, prefix in GATEWAY_PREFIXES:
        if needle in host:
            return prefix
    return None


def foreign_hits(name):
    """Foreign-token backstop, excluding components of known technical terms."""
    hits = sorted({m.group(1).lower() for m in FOREIGN_TOKEN_RE.finditer(name or "")})
    low = (name or "").lower()
    for term in TECHNICAL_TERMS:
        if term in low:
            hits = [h for h in hits if h not in term.split("-")]
    for phrase in BRAND_PHRASES:
        if phrase in low:
            hits = [h for h in hits if h not in phrase.split()]
    return hits


def check_name_quality(name, endpoint, defects, reviews, where):
    """Traps 47–50: language, tool counts, description clauses, gateway prefix.

    Deterministic checks are deliberately limited: non-ASCII script and a small
    foreign-token backstop are hard defects; semantic translation correctness is
    the independent reviewer's structured `name_language` verdict.
    """
    non_ascii = sorted({c for c in name if ord(c) > 127})
    if non_ascii:
        defect(defects, "name-language",
               "%s: name contains non-ASCII character(s) %s — translate/romanize "
               "non-Latin scripts and fold accented Latin letters to ASCII: %r"
               % (where, " ".join(repr(c) for c in non_ascii[:12]), sanitize(name)))
    tc = TOOLCOUNT_RE.search(name)
    if tc:
        defect(defects, "name-toolcount",
               "%s: name carries a tool-count/pack-size annotation %r — strip it "
               "(counts describe the endpoint's tool selection, not the product): %r"
               % (where, tc.group(0), sanitize(name)))
    dl = DESCRIPTION_LEAK_RE.search(name)
    if dl:
        defect(defects, "name-description-leak",
               "%s: name carries a harness/description clause %r — remove it: %r"
               % (where, dl.group(0), sanitize(name)))
    fh = foreign_hits(name)
    fp = [m.group(0) for m in FOREIGN_PAREN_RE.finditer(name)
          if FOREIGN_TOKEN_RE.search(m.group(1))]
    if fh or fp:
        defect(defects, "name-language",
               "%s: name is not English (%s%s) — translate descriptors, keep "
               "brands/acronyms, drop foreign-language expansion parentheticals: %r"
               % (where,
                  "tokens: " + ", ".join(fh) if fh else "",
                  "; parentheticals: " + ", ".join(fp) if fp else "",
                  sanitize(name)))
    # Without structured reviewer verdicts, still surface the mandatory
    # cross-registry decision instead of silently accepting a long/decorated
    # vendor title. With --name-verdicts, check_name_verdict makes missing or
    # unconfirmed registry evidence a hard defect.
    if not _name_verdicts and re.search(r"[^A-Za-z0-9 ]", name_base(name)):
        review(reviews, "name-registry-recheck",
               "%s: special-character name %r requires an endpoint-mapped "
               "AgentAtlas/Glama/Docker recheck; confirm the full title or its "
               "concise product base" % (where, sanitize(name)))
    prefix = gateway_prefix_for(endpoint)
    if prefix and name:
        prefix_base = re.sub(r"\s+MCP$", "", prefix, flags=re.I).strip()
        base = name_base(name)
        bare = name.strip().lower() in {
            prefix.lower(), prefix.lower() + " mcp", prefix_base.lower() + " mcp"}
        remainder = ""
        if name.lower().startswith(prefix.lower()):
            remainder = re.sub(r"\s+MCP$", "", name[len(prefix):].strip(), flags=re.I).strip()
        if bare or (name.lower().startswith(prefix.lower())
                    and remainder.lower() in {"", "mcp", "server", "tools", "data", "api"}):
            defect(defects, "name-prefix",
                   "%s: name %r is only the registry prefix/generic descriptor for "
                   "host %r — add the underlying publisher/product/capability"
                   % (where, sanitize(name),
                      (urllib.parse.urlsplit(endpoint).hostname or "")))
        elif not name.lower().startswith(prefix.lower()):
            defect(defects, "name-prefix",
                   "%s: gateway host %r requires the registry prefix %r "
                   "(<Registry> <Product> MCP): %r"
                   % (where, (urllib.parse.urlsplit(endpoint).hostname or ""),
                      prefix, sanitize(name)))


# Active/inactive placement (user rule 2026-12-06). The ACTIVE file holds only
# endpoints confirmed live; everything else lives in the INACTIVE file.
ACTIVE_FILE_CLASSES = {"OPEN", "OAUTH-GATED", "KEY-GATED"}

# Host-label tokens that mark a non-production deployment (Human Review alert).
NONPROD_TOKENS = {"sandbox", "preprod", "staging", "stage", "uat", "demo", "qa"}

# A host with at least this many rows and ONE distribution value is flagged.
GATEWAY_MIN_ROWS = 5

# Hand-off files produced by build_deliverables.py (outputs, not input reports).
HANDOFF_SUFFIXES = ("_final_validated.csv", "_review_needed.csv")

# Path segments that mark an access ROLE of a product rather than a product of
# its own: an OAuth handshake (/connect, /account, mcp-auth), a free/public/lite
# tier, an in-app mount. A row whose path differs from a sibling row on the SAME
# host only by such a segment is an alias candidate (Human Review, never a
# defect, never auto-dropped).
ROLE_SEGMENTS = {"connect", "account", "public", "free", "lite", "app"}

# Resolver verdicts (resolve_duplicates.py resolutions.json), keyed by an ordered
# URL pair: {(url_a, url_b): "distinct" | "alias" | "review"}. Empty unless
# --resolutions is passed.
_resolved = {}

# Optional structured name-language verdicts from the independent reviewer,
# keyed by normalized endpoint URL. Empty unless --name-verdicts is passed.
_name_verdicts = {}
_handoff = False


def load_name_verdicts(path):
    """Load the reviewer's structured per-row name verdicts.

    Expected JSON list:
      [{"endpoint_url": "...", "name_language": "English",
        "name_translation_verdict": "Verified",
        "name_english_rendering": "...", "name_brand_tokens": [],
        "name_evidence_url": "..."}]
    """
    import json
    with open(path) as f:
        data = json.load(f)
    n = 0
    for r in data:
        ep = _norm_url(r.get("endpoint_url"))
        if ep:
            _name_verdicts[ep] = r
            n += 1
    return n


def check_name_casing(endpoint, name, defects, reviews, where):
    """Casing authority for the Name (2026-12-15).

    The letter case of a Name may be read ONLY from a title surface: visible H1,
    JSON-LD SoftwareApplication.name, breadcrumb product label, HTML <title>,
    og:title/twitter:title, or the vendor's nav/product-card label. Running prose
    is wording evidence, never casing evidence, and sentence-initial or
    title-initial position proves nothing in either direction.

    Three outcomes:
      name-case-unsourced    DEFECT  lowercase-first with no title-surface
                                     casing evidence cited (Name is BLOCKER)
      name-case              REVIEW  lowercase-first WITH evidence cited
      name-case-initial-only REVIEW  capitalized, but the only casing support
                                     recorded is initial position
    """
    first = name[:1]
    v = _name_verdicts.get(_norm_url(endpoint)) or {}
    casing_source = str(v.get("name_casing_source") or "").strip()
    noninitial = v.get("name_casing_noninitial")
    # A source may name several surfaces ("h1+jsonld"): split before matching, so
    # a multi-surface citation is recognized and can satisfy the 2-surface path.
    surfaces = {s.strip() for s in re.split(r"[+,;/]", casing_source.lower())
                if s.strip() in NAME_CASING_SURFACES}
    sourced = bool(surfaces)

    if first.islower():
        # Positive proof = non-initial observation on a title surface, OR the
        # token lowercase across 2+ independent title surfaces.
        proven = sourced and (bool(noninitial) or len(surfaces) >= 2)
        if not proven:
            defect(defects, "name-case-unsourced",
                   "%s: name %r starts lowercase without title-surface casing "
                   "proof — record name_casing_source (one of %s) plus "
                   "name_casing_noninitial, or 2+ independent title surfaces. "
                   "Prose casing is never casing evidence (got source=%r "
                   "noninitial=%r)"
                   % (where, sanitize(name),
                      "/".join(sorted(NAME_CASING_SURFACES)),
                      sanitize(casing_source), noninitial))
        else:
            review(reviews, "name-case",
                   "%s: name %r ships lowercase-first on %s evidence "
                   "(noninitial=%r) — confirm the vendor spells it that way"
                   % (where, sanitize(name), sanitize(casing_source), noninitial))
    elif first.isupper() and _name_verdicts and sourced and noninitial is False:
        # Inverse direction: a capital that is only supported by initial
        # position may be a positional artifact over a lowercase brand.
        review(reviews, "name-case-initial-only",
               "%s: name %r is capitalized but the only casing support recorded "
               "is initial position on %r — a sentence/title opening capitalizes "
               "a lowercase brand too; confirm from a non-initial title surface"
               % (where, sanitize(name), sanitize(casing_source)))


def check_name_verdict(endpoint, name, defects, where):
    """Enforce the reviewer's structured language verdict when supplied."""
    if not _name_verdicts:
        if _handoff:
            defect(defects, "name-verdict-missing",
                   "%s: handoff requires --name-verdicts with a structured "
                   "name-language verdict for every researched row: %r"
                   % (where, sanitize(endpoint)))
        return
    v = _name_verdicts.get(_norm_url(endpoint))
    if not v:
        defect(defects, "name-verdict-missing",
               "%s: no structured name-language verdict for %r — the reviewer "
               "must return name_language, name_translation_verdict, "
               "name_english_rendering, name_brand_tokens, and name_evidence_url"
               % (where, sanitize(endpoint)))
        return
    lang = str(v.get("name_language") or "").strip().lower()
    verdict = str(v.get("name_translation_verdict") or "").strip()
    if lang not in {"english", "en", "eng"}:
        defect(defects, "name-language",
               "%s: reviewer says the final name language is %r, not English — "
               "translate the descriptor(s) and keep only recorded brand/acronym "
               "tokens: %r"
               % (where, sanitize(str(v.get("name_language") or "")), sanitize(name)))
    if verdict != "Verified":
        defect(defects, "name-verdict",
               "%s: reviewer verdict is %r, not Verified — the name cannot be "
               "handed off: %r"
               % (where, sanitize(verdict or "missing"), sanitize(name)))
    if not str(v.get("name_evidence_url") or "").strip():
        defect(defects, "name-evidence-url",
               "%s: reviewer did not record the source URL actually fetched — "
               "a name without a cited source is not Verified: %r"
               % (where, sanitize(name)))
    rendering = str(v.get("name_english_rendering") or "").strip()
    if rendering and name_base(rendering) != name_base(name):
        defect(defects, "name-verdict-rendering",
               "%s: final name %r does not match the reviewer's English rendering "
               "%r" % (where, sanitize(name), sanitize(rendering)))
    # A special character is a mandatory cross-registry decision point. The
    # reviewer must confirm that the registry entries map to THIS endpoint and
    # whether they support the full title or its concise product base.
    if re.search(r"[^A-Za-z0-9 ]", name_base(name)):
        sources = v.get("name_registry_sources")
        registry_verdict = str(v.get("name_registry_verdict") or "").strip()
        if not sources:
            defect(defects, "name-registry-recheck",
                   "%s: special-character name %r requires endpoint-mapped "
                   "AgentAtlas/Glama/Docker evidence in name_registry_sources"
                   % (where, sanitize(name)))
        if registry_verdict != "Confirmed":
            defect(defects, "name-registry-verdict",
                   "%s: special-character name %r needs "
                   "name_registry_verdict=Confirmed (full title or concise base)"
                   % (where, sanitize(name)))


def _norm_url(u):
    """Normalize only scheme and host; path, query, and trailing slash stay exact."""
    s = (u or "").strip()
    try:
        p = urllib.parse.urlsplit(s)
        host = p.hostname
        if not p.scheme or not p.netloc or not host:
            return s
        auth = ""
        if p.username is not None:
            auth = p.username
            if p.password is not None:
                auth += ":" + p.password
            auth += "@"
        host = host.lower()
        if ":" in host:
            host = "[" + host + "]"
        port = p.port
        netloc = auth + host + ((":" + str(port)) if port is not None else "")
        return urllib.parse.urlunsplit(
            (p.scheme.lower(), netloc, p.path, p.query, p.fragment))
    except (ValueError, UnicodeError):
        return s


def _host_path(u):
    """(lowercase host, exact path) of a URL; query is handled separately.
    The query is deliberately NOT part of the path: gateways that select a pack
    with ?tools=… are compared on the full URL elsewhere, never here."""
    sp = urllib.parse.urlsplit((u or "").strip())
    return (sp.hostname or "").lower(), sp.path


def _role_base_path(path):
    """The path with its access-role segment removed, or None when the path
    carries no role segment (/x/connect -> /x, /public/mcp -> /mcp,
    /api/mcp-auth/mcp -> /api/mcp/mcp is NOT guessed: only exact segments)."""
    segs = [s for s in path.split("/") if s]
    kept = [s for s in segs if s not in ROLE_SEGMENTS]
    if len(kept) == len(segs):
        return None
    return "/" + "/".join(kept) if kept else ""


def load_resolutions(path):
    """Populate _resolved from a resolve_duplicates.py resolutions.json.
    'distinct' => keep both rows; 'alias' => the non-canonical row must be merged;
    anything else => human call."""
    import json
    with open(path) as f:
        data = json.load(f)
    n = 0
    for r in data:
        canonical = r.get("canonical")
        group = [_norm_url(u) for u in r.get("group", [])]
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if r.get("confidence") == "distinct":
                    verdict = "distinct"
                elif canonical:
                    verdict = "alias"  # canonical kept, other is the alias
                else:
                    verdict = "review"
                _resolved[(a, b)] = _resolved[(b, a)] = verdict
                n += 1
    return n


def _file_kind(path):
    """Classify batch files and the active fixed/run masters explicitly."""
    b = os.path.basename(path).lower()
    if "inactive" in b:
        return "inactive"
    if "active" in b:
        return "active"
    if "master" in b and b.endswith(".csv"):
        return "active"
    if re.match(r"endpoint_identity_run\d+_.*\.csv$", b):
        return "active"
    return None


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
    a defect. Same-name pairs are NOT in this category: `dup-name` is a defect
    because the final report must not contain duplicate names. Review is for
    path/role candidates that need live evidence to adjudicate."""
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
    host = (p.hostname or "").lower()
    if not host:
        return None
    segs = [s for s in (p.path or "").split("/") if s]
    meaningful = [s for s in segs if s.lower() not in _NOISE_SEGMENTS]
    q = urllib.parse.parse_qs(p.query or "", keep_blank_values=True)
    product = tuple(sorted((k, v) for k in ("tools", "actors")
                           for v in q.get(k, []) if v))
    return (host, tuple(meaningful), product)


# Allowed special characters in a Name (user rule 2026-12-04; amended
# 2026-12-10): _ # * @ : ! + / ( ) & - — plus letters, digits, spaces, periods,
# commas. Apostrophes and everything else are defects.
_NAME_ALLOWED_SPECIALS = set("_#*@:!+/()&-")
_NAME_ALLOWED_OTHER = set(" .,")  # space, period, comma


def check_name_chars(name, defects, where):
    """Flag any Name character outside the allowed set (letters, digits, and the
    allowed specials _ # * @ : ! + / ( ) & - plus space/period/comma)."""
    bad = {}
    for ch in name:
        # ASCII-only Name contract. Python isalnum() accepts Cyrillic/CJK/etc.;
        # those must be translated/romanized, not passed as valid letters.
        if (ch.isascii() and ch.isalnum()) or ch in _NAME_ALLOWED_SPECIALS or ch in _NAME_ALLOWED_OTHER:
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
    if name != name.strip():
        defect(defects, "name-whitespace",
               "%s: name has leading/trailing whitespace; preserve the exact "
               "vendor-derived value: %r" % (where, sanitize(name)))
    n = name.strip()
    if not n:
        defect(defects, "name-blank", "%s: name is empty" % where)
        return
    check_name_chars(n, defects, where)
    if n.endswith(" MCP"):
        # Exactly one ASCII space, with a nonempty product base.
        if not re.search(r"(?<!\s) MCP$", n) or not name_base(n):
            defect(defects, "name-suffix",
                   "%s: name does not end with exactly ' MCP' after a nonempty "
                   "product name: %r" % (where, sanitize(name)))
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
    if v.lower() in {"n/a", "na", "none", "null", "unknown", "tbd"}:
        defect(defects, "endpoint-invalid",
               "%s: endpoint_url is a placeholder, not an absolute hosted MCP URL: %r"
               % (where, sanitize(value)))
        return
    try:
        p = urllib.parse.urlsplit(v)
        valid = (p.scheme.lower() in {"http", "https"} and bool(p.hostname)
                 and p.username is None and p.password is None
                 and not any(c.isspace() for c in v))
        if p.port is not None and not (1 <= p.port <= 65535):
            valid = False
    except (ValueError, UnicodeError):
        valid = False
    if not valid:
        defect(defects, "endpoint-invalid",
               "%s: endpoint_url must be an absolute HTTP(S) hosted MCP URL "
               "(stdio and placeholder values are out of scope): %r"
               % (where, sanitize(value)))
        return
    if _TOKEN_RE.search(v):
        defect(defects, "endpoint-placeholder",
               "%s: endpoint_url contains an unresolved {token} placeholder "
               "(should have been dropped at Step 0): %r" % (where, sanitize(value)))
        return
    # Input-URL fidelity (user rule 2026-12-16): the endpoint URL must ship in
    # its canonical spelling. An empty path before a query string is the RFC
    # 3986 empty-path variant; the canonical form carries the root slash. The
    # researcher never rewrites the user's URL — this defect notifies the user
    # so THEY correct the input; both spellings reach the same handler.
    if p.path == "" and p.query:
        canon = urllib.parse.urlunsplit((p.scheme, p.netloc, "/", p.query, p.fragment))
        defect(defects, "endpoint-empty-path",
               "%s: endpoint_url has an empty path before its query string — the "
               "canonical spelling is %r (root slash before '?'). Both forms reach "
               "the same endpoint; the URL is the user's input and is not silently "
               "rewritten — notify the user to confirm/correct the input"
               % (where, sanitize(canon)))


def status_reason_problem(value, cls, require_reason=False):
    """Return a status-reason defect message, mirroring render_batch limits."""
    m = STATUS_RE.match(value)
    if not m:
        return "not in the frozen status vocabulary"
    reason = m.group(2)
    if reason is not None:
        if not reason.strip() or not re.search(r"[A-Za-z0-9]", reason):
            return "parenthetical reason is empty or unreadable"
        if "\r" in reason or "\n" in reason:
            return "status reason must be one line"
        limit = MAX_REMOVED_REASON if cls == "REMOVED" else MAX_STATUS_REASON
        if len(reason) > limit:
            return "status reason is %d characters (max %d)" % (len(reason), limit)
    if require_reason and (reason is None or not reason.strip()):
        return "%s requires a short readable parenthetical reason" % cls
    return None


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
    has_sno = header[:1] == ["S.No"]
    if has_sno:
        # Canonical serials count real data rows, not blank CSV lines.
        expected_serial = 0
        for line, r in enumerate(rows[1:], 2):
            if any(r):
                expected_serial += 1
                if r[0].strip() != str(expected_serial):
                    defect(defects, "s.no", "row %d: S.No %r should be %d"
                           % (line, r[0], expected_serial))
        rows = [r[1:] for r in rows]
        header = header[1:]
    else:
        message = "legacy five-column input has no leading S.No; audit only, not canonical handoff"
        if _handoff:
            defect(defects, "header-serial-required", message)
        else:
            review(reviews, "legacy-no-serial", message)
    if header != BATCH_HEADER:
        defect(defects, "header",
               "batch header mismatch.\n  expected: %s\n  got:      %s"
               % (",".join(BATCH_HEADER), ",".join(sanitize(h) for h in header)))

    seen_pairs = {}
    seen_names = {}
    seen_ssk = {}
    seen_urls = {}   # full normalized URL (query kept) -> first line
    url_rows = []    # (line, endpoint) for the post-loop role-path pass
    host_dist = {}  # host -> {distribution: count} (gateway-blanket alert)
    file_kind = _file_kind(path)
    data_rows = rows[1:]

    for i, row in enumerate(data_rows):
        line = i + 2  # 1-indexed + header
        where = "row %d" % line
        if not any(row):
            continue  # fully blank line
        if len(row) != len(BATCH_HEADER):
            defect(defects, "row-width",
                   "%s: expected %d identity fields after optional S.No, got %d"
                   % (where, len(BATCH_HEADER), len(row)))
        # Pad only after reporting the malformed width so no cell is silently lost.
        row = (row + [""] * len(BATCH_HEADER))[: len(BATCH_HEADER)]
        status, endpoint, distribution, category = [row[j].strip() for j in (0, 1, 3, 4)]
        name = row[2]

        is_dead = bool(DEAD_STATUS_RE.match(status))

        # Frozen status vocabulary (consistency contract): every row carries one
        # of the 8 classes, optionally 'CLASS (short reason)'.
        if not STATUS_RE.match(status):
            defect(defects, "status-vocabulary",
                   "%s: endpoint_status %r is not in the frozen vocabulary "
                   "(OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / RATE-LIMITED / "
                   "UNREACHABLE / TEMPORARILY DOWN / DEAD, optionally 'CLASS "
                   "(short reason)')" % (where, sanitize(status[:80])))

        _sm = STATUS_RE.match(status)
        if _sm:
            _cls = _sm.group(1).upper()
            reason_problem = status_reason_problem(
                status, _cls,
                require_reason=(_cls in {"DEAD", "REMOVED"} or file_kind == "inactive"))
            if reason_problem:
                defect(defects, "status-reason", "%s: %s" % (where, reason_problem))

        # Active/inactive placement (user rule 2026-12-06): the ACTIVE file holds
        # only OPEN / OAUTH-GATED / KEY-GATED; WAF-BLOCKED / RATE-LIMITED /
        # UNREACHABLE / TEMPORARILY DOWN / DEAD / REMOVED belong in the INACTIVE
        # file. Only enforced when the file name says which kind it is.
        if _sm and file_kind:
            _cls = _sm.group(1).upper()
            if file_kind == "active" and _cls not in ACTIVE_FILE_CLASSES:
                defect(defects, "status-file-placement",
                       "%s: status %s belongs in the INACTIVE file, not the active "
                       "one (active = OPEN / OAUTH-GATED / KEY-GATED only)"
                       % (where, _cls))
            elif file_kind == "inactive" and _cls in ACTIVE_FILE_CLASSES:
                defect(defects, "status-file-placement",
                       "%s: status %s belongs in the ACTIVE file, not the inactive "
                       "one" % (where, _cls))

        if re.match(r"^\s*REMOVED\b", status, re.IGNORECASE):
            # tracked removal: a placeholder URL is EXPECTED here (that is why it was removed)
            if not endpoint:
                defect(defects, "endpoint-blank", "%s: endpoint_url is empty" % where)
        else:
            check_endpoint_url(endpoint, defects, where)
            url_rows.append((line, endpoint))

        # Exact duplicate endpoint_url (v1.7.0). The (name, endpoint) pair check
        # below only fires when the NAMES also match; the same URL under two
        # different names is still one endpoint listed twice. The query string is
        # part of the key, so ?tools=a vs ?tools=b gateway packs stay distinct.
        if endpoint:
            _uk = _norm_url(endpoint)
            if _uk in seen_urls:
                defect(defects, "dup-endpoint-url",
                       "%s: endpoint_url %r is already listed at row %d — one "
                       "endpoint must be ONE row"
                       % (where, sanitize(endpoint), seen_urls[_uk]))
            else:
                seen_urls[_uk] = line

        # Same-server CANDIDATE (path-variant / host-alias) — runs on every row
        # regardless of status: two rows sharing a normalized (host, meaningful
        # path) key are probably one server and must have been consolidated or
        # justified as distinct products.
        ssk = same_server_key(endpoint)
        if ssk is not None:
            if ssk in seen_ssk:
                prev_line, prev_url = seen_ssk[ssk]
                # A resolver verdict (resolve_duplicates.py --resolutions) settles
                # the pair: distinct products keep both rows; same server with a
                # canonical means the alias should have been merged.
                verdict = _resolved.get((_norm_url(endpoint), _norm_url(prev_url))) \
                    or _resolved.get((_norm_url(prev_url), _norm_url(endpoint)))
                if verdict == "distinct":
                    review(reviews, "same-server-resolved",
                           "%s: rows %d/%d share a same-server key but the resolver "
                           "found DIFFERENT tools/list fingerprints — distinct products, "
                           "keep both" % (where, prev_line, line))
                elif verdict == "alias":
                    defect(defects, "same-server-candidate",
                           "%s: endpoint %r is a resolved alias of row %d %r — the "
                           "alias row must be merged/removed (canonical kept)"
                           % (where, sanitize(endpoint), prev_line, sanitize(prev_url)))
                elif verdict:
                    review(reviews, "same-server-resolved",
                           "%s: rows %d/%d share a same-server key; resolver verdict "
                           "'%s' (not auto-resolved — human call)"
                           % (where, prev_line, line, verdict))
                else:
                    # Path-variant pairs CANNOT be settled offline: two distinct
                    # products may share one host (/mcp = Hub, /v1/mcp = Board).
                    # The online resolver (resolve_duplicates.py, tools/list
                    # fingerprint) makes the call; the validator raises it for a
                    # human instead of failing a file it cannot adjudicate.
                    message = ("%s: endpoint %r shares a same-server key with row %d %r "
                               "(path-variant / mount alias) — confirm with "
                               "resolve_duplicates.py (tools/list fingerprint) or explicit "
                               "distinct-product evidence" %
                               (where, sanitize(endpoint), prev_line, sanitize(prev_url)))
                    if _handoff:
                        defect(defects, "same-server-candidate", message)
                    else:
                        review(reviews, "same-server-candidate", message)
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
            check_name_quality(name, endpoint, defects, reviews, where)
            check_name_verdict(endpoint, name, defects, where)
            check_distribution(distribution, defects, where)
            check_category(category, defects, where)

            # Casing authority (2026-12-15): the letter case of a Name may be
            # read ONLY from a title surface (H1 / JSON-LD name / breadcrumb /
            # HTML title / og:title / nav-card label). Running prose carries
            # sentence casing, not vendor intent, and sentence-initial or
            # title-initial position proves nothing in EITHER direction.
            # Lowercase-first therefore ships only on positive proof: the token
            # lowercase in a NON-INITIAL position of a title surface, or
            # lowercase across 2+ INDEPENDENT title surfaces.
            check_name_casing(endpoint, name, defects, reviews, where)

            # Non-production host (sandbox / preprod / uat / staging / demo).
            _host = (urllib.parse.urlsplit(endpoint).hostname or "").lower()
            _np = sorted(set(re.split(r"[.\-_]", _host)) & NONPROD_TOKENS)
            if _np:
                review(reviews, "non-prod-host",
                       "%s: host %r looks non-production (%s) — exclude as "
                       "REMOVED (non-production) unless the vendor lists it as a "
                       "production endpoint" % (where, sanitize(_host), ", ".join(_np)))

            if _host and distribution:
                hd = host_dist.setdefault(_host, {})
                hd[distribution] = hd.get(distribution, 0) + 1

            # Duplicate (name, endpoint) pair detection (same-server dups).
            if endpoint:
                key = (name_base(name).lower(), _norm_url(endpoint))
                if key in seen_pairs:
                    defect(defects, "dup-name-endpoint",
                           "%s: duplicate (name, endpoint) pair also seen at row "
                           "%d: %r / %r" % (where, seen_pairs[key],
                                            sanitize(name), sanitize(endpoint)))
                else:
                    seen_pairs[key] = line

            # Same normalized Name on distinct endpoints — DEFECT in the final
            # report (2026-12-13 consolidated rule): same product -> keep only
            # the updated, vendor-documented endpoint as one row; region/
            # capability/utility mounts retain qualified names. A same-name
            # pair is never silently shipped and never auto-removed.
            nb = name_base(name).lower()
            if nb:
                if nb in seen_names and seen_names[nb][0] != _norm_url(endpoint):
                    defect(defects, "dup-name",
                           "%s: name %r also used for a different endpoint at row "
                           "%d (%r) — names must be unique per report; "
                           "keep only the updated, vendor-documented endpoint "
                           "as one row (no disambiguation); region/capability/"
                           "utility mounts retain qualified names"
                           % (where, sanitize(name), seen_names[nb][1],
                              sanitize(seen_names[nb][0])))
                else:
                    seen_names.setdefault(nb, (_norm_url(endpoint), line))

    # Role-path alias candidates (v1.7.0): /x/connect, /x/account, /x/public,
    # /x/free, /x/lite, /public/x … next to a sibling /x on the SAME host. These
    # are access roles of one product (OAuth handshake, free tier), usually not a
    # second product — a human keeps the canonical row. ALERT, never a defect.
    by_hp = {}
    for ln, ep in url_rows:
        by_hp.setdefault(_host_path(ep), ln)
    for ln, ep in url_rows:
        h, p = _host_path(ep)
        base = _role_base_path(p)
        if base is None:
            continue
        sib = by_hp.get((h, base))
        if sib is not None and sib != ln:
            review(reviews, "role-path-alias",
                   "row %d: endpoint %r differs from row %d only by an access-role "
                   "path segment (%s) — likely one product; keep the canonical row "
                   "(the direct /mcp path) and treat this as an alias unless "
                   "distinct-product evidence exists"
                   % (ln, sanitize(ep), sib, "/".join(sorted(ROLE_SEGMENTS))))

    # Gateway-blanket distribution alert: a host serving many rows with ONE
    # distribution value must be decided per pack against the underlying vendor.
    for h, counts in sorted(host_dist.items()):
        total = sum(counts.values())
        if total >= GATEWAY_MIN_ROWS and len(counts) == 1:
            review(reviews, "host-uniform-distribution",
                   "host %r has %d rows all marked %s — confirm per pack that the "
                   "underlying vendor (not the gateway operator) justifies it"
                   % (sanitize(h), total, next(iter(counts))))

    return defects, reviews


def check_cross_file(targets):
    """Directory mode only: duplicates ACROSS files. Skips *master* files (a master
    legitimately repeats its batches). Returns a list of defect lines."""
    import hashlib
    out = []
    # Compare one canonical inventory, not derived batches or historical runs.
    nonempty = []
    for t in targets:
        try:
            if len(read_csv(t)) > 1:
                nonempty.append(t)
        except Exception:
            nonempty.append(t)  # schema/parse errors are handled by validate_batch
    fixed = [t for t in nonempty if os.path.basename(t).lower().startswith(
        "endpoint_identity_master")]
    if fixed:
        cand = fixed
    else:
        run_masters = []
        for t in nonempty:
            b = os.path.basename(t).lower()
            m = re.match(r"run(\d+)_master(?:_inactive)?\.csv$", b)
            if m:
                run_masters.append((int(m.group(1)), t))
        if run_masters:
            latest = max(n for n, _ in run_masters)
            cand = [t for n, t in run_masters if n == latest]
        else:
            cand = [t for t in nonempty if "master" not in os.path.basename(t).lower()]
    hashes = {}
    for t in cand:
        with open(t, "rb") as fh:
            hashes.setdefault(hashlib.md5(fh.read()).hexdigest(), []).append(t)
    for ts in hashes.values():
        if len(ts) > 1:
            out.append("[duplicate-file] byte-identical files: %s"
                       % ", ".join(sanitize(os.path.basename(x)) for x in ts))
    dup_files = {x for ts in hashes.values() if len(ts) > 1 for x in ts[1:]}
    seen = {}
    seen_names = {}
    for t in cand:
        if t in dup_files:
            continue  # already reported as a whole-file duplicate
        for r in read_csv(t)[1:]:
            r = [c.strip() for c in r]
            if r and r[0].isdigit() and len(r) > 5:
                r = r[1:]  # drop leading S.No
            if len(r) < 2 or not r[1]:
                continue
            u = _norm_url(r[1])
            if u in seen and seen[u] != t:
                out.append("[cross-file-duplicate-url] %s appears in both %s and %s"
                           % (sanitize(r[1]), sanitize(os.path.basename(seen[u])),
                              sanitize(os.path.basename(t))))
            else:
                seen.setdefault(u, t)
            # Cross-file Name collision. Masters are skipped here because they
            # legitimately repeat their batches; each master is still validated
            # internally by validate_batch(), which now fails on dup-name.
            if len(r) > 2 and r[2]:
                n = name_base(r[2]).lower()
                if n in seen_names and seen_names[n][0] != t:
                    out.append("[cross-file-duplicate-name] %s appears in both %s "
                               "(%s) and %s (%s) — keep only the updated, vendor-"
                               "documented endpoint as one row"
                               % (sanitize(r[2]), sanitize(os.path.basename(seen_names[n][0])),
                                  sanitize(seen_names[n][1]), sanitize(os.path.basename(t)),
                                  sanitize(r[1])))
                else:
                    seen_names.setdefault(n, (t, r[1]))
    return out


def print_schema():
    print("Expected batch header (5 columns, endpoint_status first):")
    print("  " + ",".join(BATCH_HEADER))
    print("distribution: one of {%s}" % ", ".join(sorted(DISTRIBUTION_VALUES)))
    print("category: one of:")
    for c in sorted(CATEGORY_VALUES):
        print("  - " + c)


def discover_reports(root):
    """Recursively discover researcher runN folders without following symlinks."""
    targets = []
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(base, d)))
        for name in sorted(files):
            lower = name.lower()
            p = os.path.join(base, name)
            if (lower.startswith(("status_", "name_", "probe_", "all_rows"))
                    or lower.endswith(("_fixes.csv", "_probe.csv")) or "_qa_" in name):
                continue
            if re.match(r"batch\d+_(?:active|inactive)\.csv$", lower) and any(
                    re.match(r"run\d+_master(?:_inactive)?\.csv$", f.lower()) for f in files):
                continue
            if (name.endswith(".csv") and not name.endswith(HANDOFF_SUFFIXES)
                    and not os.path.islink(p)):
                targets.append(p)
    return sorted(targets)


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    if argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--version":
        print(__version__)
        return 0
    if argv[0] == "--schema":
        print_schema()
        return 0

    # Optional resolver verdicts: --resolutions <resolutions.json> (any position).
    args = list(argv)
    global _handoff
    _handoff = "--handoff" in args
    if _handoff:
        args.remove("--handoff")
    if "--resolutions" in args:
        k = args.index("--resolutions")
        try:
            rpath = args[k + 1]
        except IndexError:
            print("ERROR: --resolutions needs a path")
            return 2
        del args[k:k + 2]
        if not os.path.isfile(rpath):
            print("ERROR: resolutions file not found: %s" % rpath)
            return 2
        print("loaded %d resolver verdict pair(s) from %s" % (load_resolutions(rpath), rpath))
    if "--name-verdicts" in args:
        k = args.index("--name-verdicts")
        try:
            vpath = args[k + 1]
        except IndexError:
            print("ERROR: --name-verdicts needs a path")
            return 2
        del args[k:k + 2]
        if not os.path.isfile(vpath):
            print("ERROR: name-verdicts file not found: %s" % vpath)
            return 2
        print("loaded %d structured name verdict(s) from %s"
              % (load_name_verdicts(vpath), vpath))
    if not args:
        print(__doc__)
        return 2

    path = args[0]
    if len(args) != 1:
        print("ERROR: expected exactly one report path")
        return 2
    # A directory validates every 5-column batch CSV found in it (masters +
    # run-numbered pairs alike). Any FAIL in any file makes the exit code 1.
    if os.path.isdir(path):
        # The two hand-off files written by build_deliverables.py sit beside the
        # input they were derived from. They are OUTPUTS, not reports to audit:
        # the review file has a different schema, and the final file repeats the
        # input's rows (it would trip the cross-file duplicate checks). Skip them
        # here; pass a final file directly to validate it.
        targets = discover_reports(path)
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
                print("%s — %s conforms to the 5-column identity contract."
                      % ("PASS-WITH-WARNINGS" if r else "PASS", t))
            all_reviews.extend((t, x) for x in r)
        xf = check_cross_file(targets)
        if xf:
            print("FAIL — %d cross-file defect(s) in %s:" % (len(xf), path))
            for x in xf:
                print("  " + x)
            all_defects.extend((path, x) for x in xf)
        if all_reviews:
            print("\nHUMAN REVIEW QUEUE — %d item(s) across %d file(s) "
                  "(offline/review mode: not exit-code defects; --handoff "
                  "enforces unresolved same-server candidates and name verdicts):"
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
            print("\nHUMAN REVIEW QUEUE — %d item(s) (not defects — path/role "
                  "candidates need live evidence):" % len(reviews))
            for r in reviews:
                print("  " + r)
        return 1
    if reviews:
        print("PASS-WITH-WARNINGS — %s conforms to the offline identity contract; "
              "not handoff-ready until review items are resolved." % path)
        print("\nHUMAN REVIEW QUEUE — %d item(s) (offline/review mode: exit 0; "
              "use --handoff for the release gate):" % len(reviews))
        for r in reviews:
            print("  " + r)
        return 0
    print("PASS — %s conforms to the 5-column identity contract." % path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
