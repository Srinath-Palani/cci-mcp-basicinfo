#!/usr/bin/env python3
"""Deterministic Apify source-title extraction helpers.

This module does NOT translate and does NOT fetch pages. The researcher fetches
the public actor page and supplies candidates from H1, JSON-LD, breadcrumb,
HTML title, og:title, and twitter:title. These helpers remove Apify SEO/pricing
noise and select a repeatable canonical candidate. Semantic translation remains
an LLM task governed by references/name-translation.md.
"""

import html
import re
import unicodedata
import urllib.parse

# Apify MCP control tools are not the product identity of a pack.
CONTROL_ACTORS = {
    "actors",
    "docs",
    "fetch-actor-details",
    "apify/web-fetch",
    "apify/web-search",
}

SOURCE_WEIGHT = {
    "h1": 6,
    "jsonld": 6,
    "breadcrumb": 5,
    "title": 3,
    "og:title": 3,
    "twitter:title": 3,
    "registry": 1,
}


def product_actors(endpoint_url):
    """Return product actor IDs from an Apify MCP URL, excluding control tools."""
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(endpoint_url or "").query)
    values = []
    for key in ("tools", "actors"):
        for value in q.get(key, []):
            values.extend(value.split(","))
    out = []
    for value in values:
        actor = value.strip()
        if actor and actor not in CONTROL_ACTORS and actor not in out:
            out.append(actor)
    return out


def _fold_ascii(value):
    value = (value or "").replace("—", "-").replace("–", "-")
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(c for c in decomposed
                   if not unicodedata.combining(c) and ord(c) < 128)


# Character note (user rule 2026-12-12): this module resolves the SOURCE title
# verbatim; the Name character allowlist (_ # * @ : ! + / ( ) & -) is applied
# downstream as a filter (render_batch/self_audit via name_rules.py) — never
# here, and it never contributes characters.


def clean_title(value):
    """Remove HTML, Apify site suffixes, prices, emoji, and SEO-only decoration.

    Functional qualifiers such as "(No Login Required)", "API", region, and
    meaningful descriptors are preserved. A trailing SEO suffix after a pipe is
    removed only when it is a price; other descriptors are not silently dropped.
    """
    s = html.unescape(re.sub(r"<[^>]+>", "", value or ""))
    s = re.sub(r"\s*[·|]\s*Apify\s*$", "", s, flags=re.I)
    s = re.sub(r"\s+MCP\s+server\b.*$", "", s, flags=re.I)
    s = re.sub(r"\s*\|\s*\$\s*\d+(?:\.\d+)?\s*/\s*1\s*[kK].*$", "", s)
    s = re.sub(r"\s*[\[(]\s*\$\s*\d+(?:\.\d+)?\s*/\s*1\s*[kK][^\])]*[\])]", "", s)
    s = re.sub(r"\s*\[\$[^\]]*\]", "", s)
    s = _fold_ascii(s)
    # Pipes are not allowed in the final Name contract; use a plain separator.
    s = re.sub(r"\s*\|\s*", " - ", s)
    s = re.sub(r"\s+", " ", s).strip(" .-|")
    return s


IDENTITY_SUFFIX_NOUNS = {
    "api", "scraper", "checker", "finder", "extractor", "monitor",
    "generator", "audit", "lookup", "search", "analyzer", "parser",
    "crawler", "reader", "converter", "validator", "tracker",
}


def _split_suffix(value):
    m = re.search(r"\s+-\s+|\s*:\s+|\s+\|\s+", value or "")
    if not m:
        return value, ""
    return value[:m.start()].strip(), value[m.end():].strip()


def has_identity_suffix(value):
    """True for a short functional descriptor such as 'Job Listings API'.

    Feature lists, freshness ('Last 24 Hours'), output formats, pricing, and
    marketing context are not identity. This deterministic heuristic is followed
    by the registry check whenever a special character remains.
    """
    _base, suffix = _split_suffix(clean_title(value))
    if not suffix:
        return False
    words = re.findall(r"[A-Za-z0-9]+", suffix.lower())
    return bool(words) and len(words) <= 5 and (
        "api" in words or words[-1] in IDENTITY_SUFFIX_NOUNS)


def product_title(value):
    """Remove non-identity suffix context while preserving functional identity."""
    s = clean_title(value)
    base, suffix = _split_suffix(s)
    if suffix and not has_identity_suffix(s):
        return base
    return s


def _norm(value):
    return re.sub(r"\s+", " ", (value or "").strip()).lower()


def select_title(candidates, given_title=None, visible_text=None):
    """Select the canonical title from [(source, value), ...].

    Priority:
    1. A user/input title confirmed by an exact vendor-page candidate, or by a
       candidate whose only extra text is an SEO suffix after - or :.
    2. The candidate with the highest support across independent page fields.
       H1/JSON-LD outrank HTML/OG/Twitter titles; breadcrumb is supporting
       evidence; registry titles are last resort.
    3. Exact candidate repetition in visible page text is supporting evidence,
       capped so a repeated marketing/SEO phrase cannot overwhelm H1/JSON-LD.
       Short generic substrings are NOT counted as support for a full name.
    4. Ties prefer H1, then JSON-LD, then breadcrumb, then title.

    Returns (selected_title, reason). Empty candidates return ("", reason).
    """
    cleaned = [(source, product_title(value)) for source, value in candidates]
    cleaned = [(source, value) for source, value in cleaned if value]
    if not cleaned:
        return "", "no usable vendor-page title candidate"

    given = clean_title(given_title)
    if given:
        for source, value in cleaned:
            if (_norm(value) == _norm(given)
                    or _norm(value).startswith(_norm(given) + " -")
                    or _norm(value).startswith(_norm(given) + ":")):
                return given, "input title confirmed on vendor page (%s)" % source

    # If H1/JSON-LD carried a removable feature suffix but another vendor-page
    # candidate carries the SAME base plus a real identity descriptor, prefer
    # the more specific candidate. Example: H1 'Lever Job Scraper: Company Job
    # Listings to JSON' vs title 'Lever Job Scraper - Job Listings API'.
    for source, value in cleaned:
        if not has_identity_suffix(value):
            continue
        base, _suffix = _split_suffix(value)
        if any(_norm(other) == _norm(base) for _s, other in cleaned):
            reason = ("vendor-page candidate retains functional identity "
                      "descriptor (%s)" % source)
            if visible_text:
                reason += "; visible exact count=%d" % (
                    (visible_text or "").lower().count(_norm(value)))
            return value, reason

    scores = {}
    sources = {}
    visible_counts = {}
    visible = (visible_text or "").lower()
    for source, value in cleaned:
        key = _norm(value)
        scores[key] = scores.get(key, 0) + SOURCE_WEIGHT.get(source, 1)
        sources.setdefault(key, []).append(source)
        # Keep the first cleaned spelling for the selected candidate.
        sources.setdefault("_value_" + key, value)
        if visible:
            # Exact full-candidate occurrences only. Do not count a short base
            # such as "LinkedIn Jobs Scraper" as support for every longer title.
            visible_counts[key] = visible.count(key)
    for key, count in visible_counts.items():
        scores[key] += min(count, 3)

    rank = {"h1": 0, "jsonld": 1, "breadcrumb": 2, "title": 3,
            "og:title": 4, "twitter:title": 5, "registry": 6}
    best = max(scores, key=lambda k: (
        scores[k],
        -min(rank.get(s, 9) for s in sources[k]),
        len(k),
    ))
    reason = "highest-supported vendor-page candidate (%s)" % ", ".join(sources[best])
    if best in visible_counts:
        reason += "; visible exact count=%d" % visible_counts[best]
    return sources["_value_" + best], reason


def needs_registry_recheck(title):
    """Any special character in a candidate triggers cross-registry review.

    This is deliberately broad. A colon/comma/dash often introduces an SEO or
    feature descriptor, while parentheses may carry a real qualifier. The
    registry check decides; the character itself is not automatically wrong.
    """
    return bool(re.search(r"[^A-Za-z0-9 ]", title or ""))


def concise_base(title):
    """Base used only for comparison with registry titles."""
    s = clean_title(title)
    return re.split(r"\s+-\s+|\s*:\s+|\s+\|\s+|,\s*", s, maxsplit=1)[0].strip()


def confirm_with_registries(selected, registry_candidates):
    """Cross-check a special-character title against endpoint-mapped registries.

    registry_candidates = [(source, title), ...], where the caller has already
    confirmed that the registry entry maps to THIS actor/endpoint. A concise
    registry title wins when it equals the selected title's descriptive base.
    No registry evidence or a conflicting identity returns an empty title and
    sends the row to Human Review instead of guessing.
    """
    if not needs_registry_recheck(selected):
        return selected, "no special character; registry recheck not triggered"
    cleaned = [(source, product_title(value)) for source, value in registry_candidates]
    cleaned = [(source, value) for source, value in cleaned if value]
    if not cleaned:
        return "", ("special character in candidate requires an endpoint-mapped "
                    "AgentAtlas/Glama/other-registry recheck; none was supplied")

    selected_n = _norm(selected)
    base = concise_base(selected)
    base_n = _norm(base)
    exact = [(s, v) for s, v in cleaned if _norm(v) == selected_n]
    if exact:
        return selected, "registry confirms full title (%s)" % exact[0][0]
    concise = [(s, v) for s, v in cleaned if _norm(v) == base_n]
    if concise:
        return base, ("registry confirms concise product name (%s); long H1 "
                      "descriptor treated as feature/SEO text"
                      % ", ".join(s for s, _ in concise))
    return "", ("registry title(s) %s do not confirm the selected title %r or "
                "its concise base %r — Human Review"
                % (", ".join(repr(v) for _, v in cleaned), selected, base))


def final_name(title, creator=None):
    """Apply suffix cleanup, Apify prefix, optional creator, and MCP suffix.

    When two actors share a product base, the documented creator is the
    disambiguator. Never restore a removed marketing suffix for uniqueness.
    """
    t = product_title(title)
    if not t:
        return ""
    t = re.sub(r"\s+MCP(?:\s+Server)?$", "", t, flags=re.I)
    t = re.sub(r"\s+Server$", "", t, flags=re.I)
    creator = (creator or "").strip()
    if creator and not re.search(r"\bby\s+" + re.escape(creator) + r"$", t, re.I):
        t += " by " + creator
    return "Apify %s MCP" % t
