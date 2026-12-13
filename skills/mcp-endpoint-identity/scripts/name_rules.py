#!/usr/bin/env python3
"""
name_rules.py — shared Name-lint rules for mcp-endpoint-identity.

Used by self_audit.py (Step 3.5) and render_batch.py (Step 3) so the researcher
applies ONE set of name rules before a row is written. The validator skill keeps
its own copy deliberately (it is an independent no-trust checker); a test asserts
the two tables match.

Rules implemented (user rules 2026-12-08):
  - Names are English. Translate generic descriptors; keep brands/acronyms.
  - Translation evidence is required (source title/language, English rendering,
    brand tokens); non-ASCII output and an unchanged foreign title fail.
  - Foreign-language expansion parentheticals are dropped.
  - Tool counts / pack-size annotations are not product identity: strip them.
  - Harness/description clauses (", number discarded") are not name tokens.
  - Known gateway/registry hosts carry their canonical brand prefix:
    <Registry> <Underlying Product> MCP.

Name character contract (user rule 2026-12-04, amended 2026-12-10):
  - NOTHING is default in a Name. The Name is the vendor page title verbatim
    (registry title only when no vendor page exists); the allowlist below is a
    FILTER on the source title's characters — it never contributes any.
  - The ONLY permitted specials are _ # * @ : ! + / ( ) & -.
  - Space, period, comma are permitted only when the SOURCE title carries
    them (St. Louis, N.GAGER*); they are never injected as defaults.
  - Any character outside the allowlist (' ; $ % ^ ~ ` | < > [ ] { } \\,
    apostrophes included) is resolved out by the agent BEFORE render; the
    renderer HARD-FAILS on such characters (2026-12-13) — it never rewrites.
"""

import re
import unicodedata

# --- tool counts / pack size -------------------------------------------------

TOOLCOUNT_RE = re.compile(
    r"""
    \b\d+\s*-\s*Tool\s+Pack\b            # "2-Tool Pack"
    | \(\s*\d+\s+Tools?\b[^)]*\)         # "(7 Tools)", "(12 Tools incl. X)"
    | \(\s*part\s+\d+\s*,[^)]*\)         # "(part 2, 12 Tools incl. X)"
    | \(\s*\d+\s+Tools?\s+incl\.[^)]*\)  # "(12 Tools incl. HelloWork)"
    """,
    re.IGNORECASE | re.VERBOSE,
)

# --- description / harness leakage ------------------------------------------

DESCRIPTION_LEAK_RE = re.compile(
    r",\s*[A-Za-z][A-Za-z0-9-]*\s+discarded\b",
    re.IGNORECASE,
)

# --- foreign-language detection ---------------------------------------------
# Distinctive non-English words seen in real reports. Deliberately narrow: a
# brand or an English word that happens to exist in another language is NOT in
# this list (e.g. "Mercado Livre", "Amazonia Protege", "met", "pour").
FOREIGN_TOKENS = {
    # Portuguese / Spanish
    "certidao", "certidoes", "negativa", "feitos", "debitos", "processos",
    "processo", "empregador", "precos", "preco", "marcas", "alertas", "baja",
    "nuevos", "negocios", "sancoes", "punidas", "procedimentos", "pesquisa",
    "trabalho", "publico", "ministerio", "autonomos", "empresas", "cataluna",
    "iglesia", "catolica", "agentes",
    # German
    "trau", "dich", "raus",
    # Dutch
    "muziek", "maken",
    # Norwegian
    "mors", "dag",
    # French
    "avec",
}
FOREIGN_TOKEN_RE = re.compile(
    r"\b(" + "|".join(sorted(map(re.escape, FOREIGN_TOKENS))) + r")\b",
    re.IGNORECASE,
)
FOREIGN_PAREN_RE = re.compile(r"\(([^()]*)\)")

# --- structured name-translation evidence -----------------------------------
# The deterministic layer CANNOT decide whether a translation is semantically
# correct. It can only require that the translation happened and that the final
# Name is the recorded English rendering, not the source-language title. The
# actual translation is an LLM task; these fields make it auditable.
NAME_EVIDENCE_FIELDS = (
    "name_source_title",
    "name_source_language",
    "name_english_rendering",
    "name_brand_tokens",
)
ENGLISH_LANGUAGE_VALUES = {"english", "en", "eng"}


# --- Name character allowlist (user rule 2026-12-04; amended 2026-12-10) ------
# The ONLY permitted special characters. Space, period, comma are permitted
# only when the resolved source title carries them — never defaults. The
# validator skill keeps a deliberately independent copy (no-trust checker);
# tests/test_name_rules.py::test_allowlist_tables_match pins the two (plus
# self_audit, render_batch and qa_check) to this exact set.
NAME_ALLOWED_SPECIALS = frozenset("_#*@:!+/()&-")
NAME_ALLOWED_OTHER = frozenset(" .,")  # space, period, comma — source-carried only


def name_charset_problem(name):
    """Return the disallowed characters in a rendered Name, or [].

    isascii()-guarded: Python's str.isalnum() accepts Cyrillic/CJK/etc., so the
    ASCII-only Name contract must gate on isascii() first (mirrors the
    validator's name-chars check).
    """
    n = (name or "").strip()
    return sorted({ch for ch in n
                   if not ((ch.isascii() and ch.isalnum())
                           or ch in NAME_ALLOWED_SPECIALS
                           or ch in NAME_ALLOWED_OTHER)})


def non_ascii_chars(name):
    """Characters outside ASCII. The rendered Name contract is ASCII-only."""
    return sorted({ch for ch in (name or "") if ord(ch) > 127})


def _norm_text(value):
    return re.sub(r"\s+", " ", (value or "").strip()).lower()


def _ascii_fold_text(value):
    """Fold accents for comparison only (not for output). This lets the gate
    recognize an accented source title shipped unchanged as its ASCII form."""
    decomposed = unicodedata.normalize("NFKD", value or "")
    return "".join(c for c in decomposed
                   if not unicodedata.combining(c) and ord(c) < 128)


def _brand_tokens(value):
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        return [v.strip() for v in re.split(r"[,;]", value) if v.strip()]
    return None


def name_evidence_problem(name, source_title=None, source_language=None,
                          english_rendering=None, brand_tokens=None,
                          require_evidence=True):
    """Deterministic Name-translation gate.

    This deliberately does NOT translate and does NOT try to detect every
    language with a word list. It enforces the parts that are mechanically
    checkable:

      - the final Name is ASCII (non-Latin scripts must be romanized/translated);
      - the English rendering is also ASCII;
      - every live row records source title, source language, English rendering,
        and the brand tokens kept verbatim;
      - a non-English source title is not shipped unchanged as the final Name;
      - the final Name matches the recorded English rendering.

    The semantic quality of the rendering is verified by the independent
    reviewer (see references/name-translation.md).
    """
    problems = []
    bad = non_ascii_chars(name)
    if bad:
        problems.append(
            "name contains non-ASCII character(s) %s — non-Latin scripts must be "
            "translated/romanized and accented Latin letters folded to ASCII"
            % " ".join(repr(c) for c in bad[:12]))

    rendering = (english_rendering or "").strip()
    bad_render = non_ascii_chars(rendering)
    if bad_render:
        problems.append(
            "name_english_rendering contains non-ASCII character(s) %s — the "
            "English rendering must be ASCII"
            % " ".join(repr(c) for c in bad_render[:12]))

    if not require_evidence:
        return problems

    missing = []
    if not (source_title or "").strip():
        missing.append("name_source_title")
    if not (source_language or "").strip():
        missing.append("name_source_language")
    if not rendering:
        missing.append("name_english_rendering")
    if missing:
        problems.append(
            "missing Name-translation evidence field(s): %s — record the source "
            "title/language, the English rendering, and the brand tokens kept "
            "verbatim (see references/name-translation.md)" % ", ".join(missing))

    lang = _norm_text(source_language)
    if lang and lang not in ENGLISH_LANGUAGE_VALUES:
        if not rendering:
            problems.append(
                "source language is %r but name_english_rendering is empty — "
                "translate the descriptor(s) and keep only the brand/acronym "
                "tokens verbatim" % source_language)
        name_base = re.sub(r"\s+MCP$", "", name or "", flags=re.I).strip()
        source_fold = _norm_text(_ascii_fold_text(source_title))
        name_fold = _norm_text(_ascii_fold_text(name_base))
        raw_bt = _brand_tokens(brand_tokens)
        bt = raw_bt or []
        brand_texts = {_norm_text(_ascii_fold_text(t)) for t in bt}
        brand_only = bool(source_fold) and (
            source_fold in brand_texts
            or all(word in brand_texts for word in source_fold.split()))
        if name_fold == source_fold and not brand_only:
            problems.append(
                "final name equals the non-English source title %r — the source "
                "title is evidence, not the output; ship the English rendering"
                % (source_title or ""))
        if rendering and (_norm_text(_ascii_fold_text(name))
                          != _norm_text(_ascii_fold_text(rendering))):
            problems.append(
                "final name %r does not match the recorded English rendering %r — "
                "make the row carry the English rendering (after suffix/tool-count "
                "normalization)" % (name, rendering))
        if raw_bt is None or (isinstance(brand_tokens, str) and not brand_tokens.strip()):
            problems.append(
                "name_brand_tokens is missing — list the brand/acronym tokens kept "
                "verbatim (use [] when none) so the reviewer can distinguish a "
                "brand from an untranslated descriptor")

    return problems


# --- official vs community deployment naming --------------------------------
# Generic hosting platforms do not prove vendor ownership. A community copy must
# carry its creator/maintainer or a documented hosting-provider prefix so it does
# not steal the official product's plain name.
PLATFORM_HOST_PREFIXES = (
    ("vercel.app", "Vercel"),
    ("netlify.app", "Netlify"),
    ("workers.dev", "Cloudflare Workers"),
    ("pages.dev", "Cloudflare Pages"),
    ("onrender.com", "Render"),
    ("fly.dev", "Fly.io"),
    ("up.railway.app", "Railway"),
    ("run.app", "Google Cloud Run"),
    ("supabase.co", "Supabase"),
)


def platform_prefix_for(url):
    h = host_of(url)
    for needle, prefix in PLATFORM_HOST_PREFIXES:
        if h == needle or h.endswith("." + needle):
            return prefix
    return None


def community_deployment_problem(url, distribution, name, creator=None,
                                 deployment_prefix=None):
    """Return evidence/naming problems for a Community generic-platform row.

    The official vendor endpoint keeps the plain `<Product> MCP` name. A
    third-party hosted copy must be `<Product> by <Creator> MCP` (or the
    documented creator parenthetical), or `<Provider> <Product> MCP` when no
    creator is identifiable. This check requires the evidence field; it does
    not invent a creator from a hostname.
    """
    if (distribution or "").strip() != "Community":
        return []
    platform = platform_prefix_for(url)
    if not platform or not (name or "").strip():
        return []
    creator = (creator or "").strip()
    deployment_prefix = (deployment_prefix or "").strip()
    if creator:
        by_form = re.search(r"\bby\s+" + re.escape(creator) + r"\b", name or "", re.I)
        paren_form = re.search(r"\(\s*" + re.escape(creator) + r"\s*\)", name or "", re.I)
        if by_form or paren_form:
            return []
        return ["community deployment records creator %r but name %r does not "
                "carry 'by %s' or the creator parenthetical"
                % (creator, name, creator)]
    if deployment_prefix:
        if (name or "").lower().startswith(deployment_prefix.lower()):
            return []
        return ["community deployment prefix %r is not present at the start of "
                "name %r" % (deployment_prefix, name)]
    return ["community generic-platform deployment (%s) requires name_creator "
            "or name_deployment_prefix; use '<Product> by <Creator> MCP', or "
            "'%s <Product> MCP' when no creator is identifiable"
            % (platform, platform)]


def toolcount_hit(name):
    """Return the matched tool-count/pack-size annotation, or None."""
    m = TOOLCOUNT_RE.search(name or "")
    return m.group(0) if m else None


def description_leak(name):
    """Return the matched harness/description clause, or None."""
    m = DESCRIPTION_LEAK_RE.search(name or "")
    return m.group(0) if m else None


def foreign_hits(name):
    """Return the distinctive foreign-language tokens found in the name."""
    return sorted({m.group(1).lower() for m in FOREIGN_TOKEN_RE.finditer(name or "")})


def foreign_parentheticals(name):
    """Return parentheticals that contain a distinctive foreign-language token."""
    out = []
    for m in FOREIGN_PAREN_RE.finditer(name or ""):
        inner = m.group(1)
        if FOREIGN_TOKEN_RE.search(inner):
            out.append(m.group(0))
    return out


def strip_toolcount(name):
    """Remove tool-count / pack-size annotations from a Name."""
    if not name:
        return name
    v = TOOLCOUNT_RE.sub("", name)
    v = re.sub(r"\s+", " ", v).strip(" ,;:-")
    return re.sub(r"\s+MCP$", " MCP", v)


def strip_description_clause(name):
    """Remove a trailing harness clause such as ', number discarded'."""
    if not name:
        return name
    v = DESCRIPTION_LEAK_RE.sub("", name)
    v = re.sub(r"\s+", " ", v).strip(" ,;:-")
    return re.sub(r"\s+MCP$", " MCP", v)


# --- registry / gateway prefixes --------------------------------------------
# Host substring -> canonical brand prefix. Longest/most specific first.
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

# Hosts explicitly exempt from the prefix rule (pure registries / personal
# proxies). Keep in sync with agent-rules.md R2.
GATEWAY_EXCEPTIONS = (
    "nexgendata-mcp-proxy.steve-corbeil.workers.dev",
)


def host_of(url):
    try:
        return (url.split("//", 1)[1].split("/", 1)[0].split("?")[0].split(":")[0]).lower()
    except IndexError:
        return ""


def gateway_prefix_for(url):
    """Return the canonical prefix for this endpoint host, or None."""
    h = host_of(url)
    if not h:
        return None
    if any(x in h for x in GATEWAY_EXCEPTIONS):
        return None
    for needle, prefix in GATEWAY_PREFIXES:
        if needle in h:
            return prefix
    return None


def gateway_prefix_problem(url, name):
    """Return a human-readable problem when a known gateway row lacks its
    canonical prefix, else None. Brand-joined prefixes pass only with a real
    product descriptor ("PipeworxMCP Audit MCP"), never bare "PipeworxMCP"."""
    prefix = gateway_prefix_for(url)
    if not prefix or not (name or "").strip():
        return None
    n = name.strip()
    prefix_base = re.sub(r"\s+MCP$", "", prefix, flags=re.I).strip()
    # A registry brand alone is not a product name: "Apify MCP" /
    # "Universal MCP" must fail even though they technically carry the prefix.
    if n.lower() in {prefix.lower(), prefix.lower() + " mcp",
                     prefix_base.lower() + " mcp"}:
        return ("name %r is only the registry prefix %r for host %r — add the "
                "underlying publisher/product/capability" % (n[:80], prefix, host_of(url)))
    if n.lower().startswith(prefix.lower()):
        remainder = n[len(prefix):].strip()
        remainder = re.sub(r"\s+MCP$", "", remainder, flags=re.I).strip()
        if remainder.lower() in {"", "mcp", "server", "tools", "data", "api"}:
            return ("name %r has registry prefix %r but no specific product/"
                    "publisher/capability descriptor" % (n[:80], prefix))
        return None
    return ("name %r must start with the registry prefix %r for host %r"
            % (n[:80], prefix, host_of(url)))


def _leading_brand(name):
    m = re.match(r"\s*([A-Za-z][A-Za-z0-9.&_-]*)", name or "")
    return m.group(1).lower() if m else ""


def prefix_consistency_problems(rows):
    """Group rows by gateway host and report hosts whose names do not all carry
    one consistent leading brand. `rows` is an iterable of (endpoint, name)."""
    by_host = {}
    for endpoint, name in rows:
        if not gateway_prefix_for(endpoint) or not (name or "").strip():
            continue
        by_host.setdefault(host_of(endpoint), set()).add(_leading_brand(name))
    out = []
    for host, brands in by_host.items():
        if len(brands) > 1:
            out.append("host %r rows use inconsistent registry prefixes: %s"
                       % (host, ", ".join(sorted(brands))))
    return out
