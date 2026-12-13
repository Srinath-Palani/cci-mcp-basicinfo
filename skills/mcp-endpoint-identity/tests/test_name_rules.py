#!/usr/bin/env python3
"""Tests for the 2026-12-08 identity Name rules (researcher + validator)."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
IDENTITY_SCRIPTS = REPO / "skills" / "mcp-endpoint-identity" / "scripts"
VALIDATOR_SCRIPTS = REPO / "skills" / "mcp-endpoint-identity-validator" / "scripts"
sys.path.insert(0, str(IDENTITY_SCRIPTS))
sys.path.insert(0, str(VALIDATOR_SCRIPTS))

import name_rules  # noqa: E402
import validate  # noqa: E402


def test_toolcount_strip():
    assert name_rules.strip_toolcount(
        "Apify News & Trends 2-Tool Pack MCP") == "Apify News & Trends MCP"
    assert name_rules.strip_toolcount(
        "Apify Job Boards Data (part 2, 12 Tools incl. NoFluffJobs) MCP"
    ) == "Apify Job Boards Data MCP"
    assert name_rules.strip_toolcount("Apify Job Boards Data (7 Tools) MCP") \
        == "Apify Job Boards Data MCP"


def test_description_clause_strip():
    assert name_rules.strip_description_clause(
        "Nautical miles to kilometers, number discarded MCP"
    ) == "Nautical miles to kilometers MCP"
    assert name_rules.strip_description_clause(
        "MSSQL IDENTITY integer band, value discarded MCP"
    ) == "MSSQL IDENTITY integer band MCP"
    assert name_rules.strip_description_clause(
        "n modulo m, numbers discarded MCP") == "n modulo m MCP"
    assert name_rules.strip_description_clause(
        "Open Agent Utility Index IPv4 shape, address discarded MCP"
    ) == "Open Agent Utility Index IPv4 shape MCP"
    assert name_rules.strip_description_clause(
        "Open Agent Utility Index JWT header shape, payload discarded MCP"
    ) == "Open Agent Utility Index JWT header shape MCP"


def test_foreign_detection():
    assert name_rules.foreign_hits("MCP.ai MPT AC e RO: Certidao Negativa de Feitos MCP")
    assert name_rules.foreign_hits("Apify Monitor de Precos Mercado Libre MCP")
    assert name_rules.foreign_parentheticals(
        "MCP.ai MPT (Ministerio Publico do Trabalho) MCP")
    # Brands / acronyms / English qualifiers are not foreign hits.
    assert not name_rules.foreign_hits("Apify (ANAC) Italian Public Contracts MCP")
    assert not name_rules.foreign_hits("Apify Italy Fuel Prices (Official MIMIT Data) MCP")
    assert not name_rules.foreign_hits("Apify Mercado Livre Price Monitor MCP")


def test_gateway_prefixes():
    assert name_rules.gateway_prefix_problem(
        "https://gateway.pipeworx.io/x/mcp", "Pipeworx Cloudflare Observability MCP") is None
    assert name_rules.gateway_prefix_problem(
        "https://gateway.pipeworx.io/x/mcp", "Cloudflare Observability MCP")
    assert name_rules.gateway_prefix_problem(
        "https://api.mcp.ai/p_mpt", "MCP.ai MPT MCP") is None
    assert name_rules.gateway_prefix_problem(
        "https://mcp.apify.com?tools=a,b", "Apify News & Trends MCP") is None
    assert name_rules.gateway_prefix_problem(
        "https://cotlet.dev/mcp/v1/myfitnesspal", "Cotlet MyFitnessPal MCP") is None
    assert name_rules.gateway_prefix_problem(
        "https://mygymdesk.usefulapi.io/mcp", "UsefulAPI MyGymDesk MCP") is None
    assert name_rules.gateway_prefix_problem(
        "https://server.smithery.ai/@blockscout/mcp-server/mcp",
        "Smithery Blockscout MCP") is None
    # Brand-joined prefix with a real product descriptor passes; bare
    # PipeworxMCP is rejected by the registry-only-name rule.
    assert name_rules.gateway_prefix_problem(
        "https://gateway.pipeworx.io/x/mcp", "PipeworxMCP Audit MCP") is None


def test_registry_prefix_alone_is_not_a_product_name():
    assert name_rules.gateway_prefix_problem(
        "https://mcp.apify.com?tools=locaihost/careers-jobs", "Apify MCP")
    assert name_rules.gateway_prefix_problem(
        "https://mcp.apify.com?tools=locaihost/careers-jobs", "Apify Tools MCP")
    assert not name_rules.gateway_prefix_problem(
        "https://mcp.apify.com?tools=locaihost/careers-jobs",
        "Apify Locaihost Data Tools MCP")


def test_prefix_consistency():
    rows = [
        ("https://agent-observatory-sensor.nolimit-observatory.workers.dev/s/a/mcp",
         "Open Agent Utility Index Nano ID Length MCP"),
        ("https://agent-observatory-sensor.nolimit-observatory.workers.dev/s/b/mcp",
         "Mongo ObjectId Hex Length MCP"),
    ]
    problems = name_rules.prefix_consistency_problems(rows)
    assert problems


def test_known_good_names_are_clean():
    good = [
        "E-Data Now! MCP",
        "EasyTrack: Oil & Gas MCP",
        "Pipeworx Cloudflare Observability MCP",
        "MCP.ai MPT MCP",
        "Apify News & Trends MCP",
        "Cotlet MyFitnessPal MCP",
        "UsefulAPI MyGymDesk MCP",
        "Open Agent Utility Index NDJSON Lines MCP",
    ]
    for name in good:
        assert name_rules.toolcount_hit(name) is None
        assert name_rules.description_leak(name) is None
        assert not name_rules.foreign_hits(name)


def test_gateway_tables_match():
    assert name_rules.GATEWAY_PREFIXES == validate.GATEWAY_PREFIXES
    assert name_rules.GATEWAY_EXCEPTIONS == validate.GATEWAY_EXCEPTIONS


def test_translation_evidence_gate():
    # A non-English source title may not ship unchanged.
    problems = name_rules.name_evidence_problem(
        "Consulta de Veiculos MCP",
        source_title="Consulta de Veículos",
        source_language="Portuguese",
        english_rendering="Consulta de Veiculos MCP",
        brand_tokens=[])
    assert any("equals the non-English source title" in p for p in problems)

    # The final name must be the recorded English rendering.
    problems = name_rules.name_evidence_problem(
        "Vehicle Lookup MCP",
        source_title="Consulta de Veículos",
        source_language="Portuguese",
        english_rendering="Vehicle Search MCP",
        brand_tokens=[])
    assert any("does not match the recorded English rendering" in p for p in problems)

    # Missing evidence is a hard problem for a rows.json row.
    problems = name_rules.name_evidence_problem("Vehicle Lookup MCP")
    assert any("missing Name-translation evidence" in p for p in problems)

    # A clean English row passes.
    assert not name_rules.name_evidence_problem(
        "Vehicle Lookup MCP",
        source_title="Consulta de Veículos",
        source_language="Portuguese",
        english_rendering="Vehicle Lookup MCP",
        brand_tokens=[])

    # A brand-only title may stay verbatim when the brand token is recorded.
    assert not name_rules.name_evidence_problem(
        "Mercado Livre MCP",
        source_title="Mercado Livre",
        source_language="Portuguese",
        english_rendering="Mercado Livre MCP",
        brand_tokens=["Mercado Livre"])

    # Non-ASCII output never passes.
    assert name_rules.name_evidence_problem(
        "Консультация MCP",
        source_title="Консультация",
        source_language="Russian",
        english_rendering="Консультация MCP",
        brand_tokens=[])


def test_community_deployment_name_gate():
    # Official vendor endpoint keeps the plain product name.
    assert not name_rules.community_deployment_problem(
        "https://jiggicons.com/mcp", "Official", "Jiggicons MCP")
    # Community copy with a documented creator.
    assert not name_rules.community_deployment_problem(
        "https://jiggicons.vercel.app/mcp", "Community",
        "Jiggicons by John MCP", creator="John")
    # Provider fallback when no creator is known.
    assert not name_rules.community_deployment_problem(
        "https://jiggicons.vercel.app/mcp", "Community",
        "Vercel Jiggicons MCP", deployment_prefix="Vercel")
    # Reusing the official plain name without creator/provider evidence fails.
    assert name_rules.community_deployment_problem(
        "https://jiggicons.vercel.app/mcp", "Community", "Jiggicons MCP")
    # Recording a creator but omitting it from the final name also fails.
    assert name_rules.community_deployment_problem(
        "https://jiggicons.vercel.app/mcp", "Community", "Jiggicons MCP",
        creator="John")


def test_validator_flags_each_trap():
    cases = [
        ("MCP.ai MPT (Ministerio Publico do Trabalho) MCP", "name-language"),
        ("MCP.ai MPT AC e RO: Certidao Negativa de Feitos MCP", "name-language"),
        ("Apify News & Trends 2-Tool Pack MCP", "name-toolcount"),
        ("Apify Job Boards Data (part 2, 12 Tools incl. NoFluffJobs) MCP",
         "name-toolcount"),
        ("Nautical miles to kilometers, number discarded MCP",
         "name-description-leak"),
        ("Cloudflare Observability MCP", "name-prefix"),
    ]
    for name, expected in cases:
        defects, reviews = [], []
        validate.check_name_quality(
            name, "https://gateway.pipeworx.io/x/mcp", defects, reviews, "row 2")
        assert any(d.startswith("[%s]" % expected) for d in defects), (name, defects)


def test_validator_accepts_good_rows():
    good = [
        ("Pipeworx Cloudflare Observability MCP", "https://gateway.pipeworx.io/x/mcp"),
        ("MCP.ai MPT MCP", "https://api.mcp.ai/p_mpt"),
        ("Apify News & Trends MCP", "https://mcp.apify.com?tools=a,b"),
        ("Cotlet MyFitnessPal MCP", "https://cotlet.dev/mcp/v1/myfitnesspal"),
        ("Apify (ANAC) Italian Public Contracts MCP", "https://mcp.apify.com?tools=x"),
    ]
    for name, endpoint in good:
        defects, reviews = [], []
        validate.check_name_quality(name, endpoint, defects, reviews, "row 2")
        assert not defects, (name, defects)


def test_validator_rejects_duplicate_names_and_non_ascii():
    import csv
    import tempfile
    from pathlib import Path

    tmp = Path(tempfile.mkdtemp(prefix="identity_validate_"))
    src = tmp / "batch_active.csv"
    with src.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(validate.BATCH_HEADER)
        w.writerow(["OPEN", "https://a.example/mcp", "Vehicle Lookup MCP",
                    "Community", "Data and Information Retrieval"])
        w.writerow(["OPEN", "https://b.example/mcp", "Vehicle Lookup MCP",
                    "Community", "Data and Information Retrieval"])
        w.writerow(["OPEN", "https://c.example/mcp", "Консультация MCP",
                    "Community", "Data and Information Retrieval"])
    defects, reviews = validate.validate_batch(str(src))
    assert any(d.startswith("[dup-name]") for d in defects), defects
    assert any(d.startswith("[name-language]") for d in defects), defects
    # A duplicate name is a defect, not a review-only item.
    assert not any("dup-name" in r for r in reviews), reviews


def test_validator_enforces_structured_name_verdicts():
    import json
    import tempfile
    from pathlib import Path

    tmp = Path(tempfile.mkdtemp(prefix="identity_verdict_"))
    src = tmp / "batch_active.csv"
    src.write_text(
        "S.No,endpoint_status,endpoint_url,name,distribution,category\n"
        "1,OPEN,https://a.example/mcp,Vehicle Lookup MCP,Community,"
        "Data and Information Retrieval\n"
    )
    verdicts = tmp / "verdicts.json"
    verdicts.write_text(json.dumps([{
        "endpoint_url": "https://a.example/mcp",
        "name_language": "Portuguese",
        "name_translation_verdict": "Wrong",
        "name_english_rendering": "Vehicle Lookup MCP",
        "name_brand_tokens": [],
        "name_evidence_url": "https://vendor.example/docs",
    }]))
    # Load the global verdict map, then validate the row.
    assert validate.load_name_verdicts(str(verdicts)) == 1
    defects, reviews = validate.validate_batch(str(src))
    assert any(d.startswith("[name-language]") for d in defects), defects
    assert any(d.startswith("[name-verdict]") for d in defects), defects
    # The evidence URL is present, so it is not flagged.
    assert not any(d.startswith("[name-evidence-url]") for d in defects), defects
    validate._name_verdicts.clear()


def test_validator_requires_registry_evidence_for_special_character_names():
    import json
    import tempfile
    from pathlib import Path

    tmp = Path(tempfile.mkdtemp(prefix="identity_registry_verdict_"))
    src = tmp / "batch_active.csv"
    src.write_text(
        "S.No,endpoint_status,endpoint_url,name,distribution,category\n"
        "1,OPEN,https://mcp.apify.com?tools=pagecraft/lead-contact-enricher,"
        "Apify Lead List Contact Enricher: Verified Emails MCP,Community,"
        "Data and Information Retrieval\n"
    )
    verdicts = tmp / "verdicts.json"
    verdicts.write_text(json.dumps([{
        "endpoint_url": "https://mcp.apify.com?tools=pagecraft/lead-contact-enricher",
        "name_language": "English",
        "name_translation_verdict": "Verified",
        "name_english_rendering": "Apify Lead List Contact Enricher: Verified Emails MCP",
        "name_brand_tokens": [],
        "name_evidence_url": "https://apify.com/pagecraft/lead-contact-enricher",
    }]))
    validate.load_name_verdicts(str(verdicts))
    defects, reviews = validate.validate_batch(str(src))
    assert any(d.startswith("[name-registry-recheck]") for d in defects), defects
    assert any(d.startswith("[name-registry-verdict]") for d in defects), defects
    validate._name_verdicts.clear()


def test_review_sheet_pairs_both_endpoints(tmp_path=None):
    """A duplicate pair must appear in the review sheet with BOTH endpoints,
    and the final file must keep only the canonical row."""
    import csv
    import tempfile
    import build_deliverables

    tmp = Path(tempfile.mkdtemp(prefix="dup_test_"))
    src = tmp / "report.csv"
    src.write_text(
        "S.No,endpoint_status,endpoint_url,name,distribution,category\n"
        "1,OPEN,https://kt.tnyforge.com/mcp,Kitchen Timer MCP,Official,"
        "Data and Information Retrieval\n"
        "2,OPEN,https://kt.tnyforge.com/mcp/open,Kitchen Timer MCP,Official,"
        "Data and Information Retrieval\n"
    )
    assert build_deliverables.main([str(src), "--out-dir", str(tmp)]) == 0
    review = list(csv.reader((tmp / "report_review_needed.csv").open()))
    urls = {r[review[0].index("endpoint_url")] for r in review[1:]}
    assert "https://kt.tnyforge.com/mcp" in urls
    assert "https://kt.tnyforge.com/mcp/open" in urls
    final = list(csv.reader((tmp / "report_final_validated.csv").open()))
    assert len(final) == 2  # header + one canonical row


# ---------------------------------------------------------------------------
# Name character allowlist (user rule 2026-12-04, amended 2026-12-10).
# The allowlist must be IDENTICAL in every layer: name_rules (source of truth),
# render_batch, self_audit (researcher skill), validate (validator skill, which
# keeps an independent copy by design), and qa_check (QA skill).
# ---------------------------------------------------------------------------

QA_SCRIPTS = REPO / "skills" / "mcp-endpoint-identity-qa" / "scripts"


def _load_module(path, name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_allowlist_tables_match():
    """The four skill layers must expose the IDENTICAL allowed-special set.

    name_rules.py's docstring claims this test exists — now it does. Any future
    amendment (like 2026-12-10's apostrophe removal) that is applied to one
    layer but not the others fails here."""
    render_batch = _load_module(IDENTITY_SCRIPTS / "render_batch.py", "render_batch")
    self_audit = _load_module(IDENTITY_SCRIPTS / "self_audit.py", "self_audit_selftest")
    qa_check = _load_module(QA_SCRIPTS / "qa_check.py", "qa_check_selftest")

    allowed = frozenset("_#*@:!+/()&-")
    other = frozenset(" .,")  # space, period, comma — source-carried only

    assert frozenset(name_rules.NAME_ALLOWED_SPECIALS) == allowed
    assert frozenset(name_rules.NAME_ALLOWED_OTHER) == other
    assert frozenset(render_batch._NAME_ALLOWED_SPECIALS) == allowed
    assert frozenset(render_batch._NAME_ALLOWED_OTHER) == other
    assert frozenset(self_audit.ALLOWED_SPECIALS) == allowed
    # Validator keeps an independent copy (no-trust checker) — pinned equal.
    assert frozenset(validate._NAME_ALLOWED_SPECIALS) == allowed
    assert frozenset(validate._NAME_ALLOWED_OTHER) == other
    # QA regex must accept exactly letters/digits + allowed + other.
    for ch in "ABCxyz019" + "".join(allowed) + "".join(other):
        assert qa_check.NAME_ALLOWED_RE.match("A%sB MCP" % ch), ch
    for ch in "'`;$%^~|<>[]{}\\" + "’‘“”–—":
        assert not qa_check.NAME_ALLOWED_RE.match("A%sB MCP" % ch), ch


def test_name_charset_problem_flags_apostrophe():
    """Regression (2026-12-12): self_audit's old local table allowed the
    apostrophe, so 'Martyn's Law Cost MCP' passed the pre-render audit and the
    renderer silently stripped it. The shared check must flag it."""
    assert name_rules.name_charset_problem("Martyn's Law Cost MCP") == ["'"]
    assert name_rules.name_charset_problem("Drivers' Hours Calculator MCP") == ["'"]


def test_name_charset_problem_flags_non_ascii_letters():
    """Regression: str.isalnum() accepts Cyrillic/CJK; the check must be
    isascii()-guarded like the validator's."""
    bad = name_rules.name_charset_problem("Клод Кот MCP")
    assert bad and all(ord(c) > 127 for c in bad)
    assert name_rules.name_charset_problem("St. Louis Transit MCP") == []
    assert name_rules.name_charset_problem("E-Data Now! MCP") == []
    assert name_rules.name_charset_problem("EasyTrack: Oil & Gas MCP") == []
    assert name_rules.name_charset_problem("N.GAGER* MCP") == []
    assert name_rules.name_charset_problem("TAS_MAP MCP") == []
    assert name_rules.name_charset_problem("focus@will MCP") == []


def test_self_audit_name_problems_flags_apostrophe():
    self_audit = _load_module(IDENTITY_SCRIPTS / "self_audit.py", "self_audit_apos")
    problems = self_audit.name_problems("Martyn's Law Cost MCP")
    assert any("disallowed character" in p for p in problems), problems
    # non-ASCII letters must be flagged by the character check too (defense in
    # depth — name_evidence_problem covers them, this layer must not disagree)
    problems = self_audit.name_problems("Клод Кот MCP")
    assert any("disallowed character" in p for p in problems), problems


def test_render_never_rewrites_name():
    """RENDERER-NOTMALIZES FIX (user rule 2026-12-13): the renderer must keep
    every allowed special verbatim and HARD-FAIL on out-of-allowlist
    characters — it never silently rewrites a name (previously 'Martyn's Law
    $199' shipped as 'Martyns Law 199')."""
    render_batch = _load_module(IDENTITY_SCRIPTS / "render_batch.py", "render_batch_nofix")
    # Allowed specials pass through untouched (no strip, no fold).
    kept = render_batch.normalize_name_value("E*TRADE C++ (NYSE) focus@will MCP")
    assert kept == "E*TRADE C++ (NYSE) focus@will MCP"
    # Out-of-allowlist characters hard-fail the render with guidance.
    import pytest
    with pytest.raises(SystemExit) as exc:
        render_batch.check_name_charset(0, "Martyn's Law $199 MCP",
                                        "Martyn's Law $199 MCP")
    assert exc.value.code == 2
    # The retired strip must not silently succeed if ever called.
    with pytest.raises(NotImplementedError):
        render_batch.strip_disallowed("Martyn's Law $199 MCP")


def test_qa_comma_name_passes():
    """Regression: QA omitted comma from NAME_ALLOWED_RE, flagging a
    source-carried comma that renderer + validator accept."""
    qa_check = _load_module(QA_SCRIPTS / "qa_check.py", "qa_check_comma")
    assert qa_check.NAME_ALLOWED_RE.match("Smith, Jones Analytics MCP")


def test_shared_tables_match():
    """The QA skill re-declares several name-rule tables locally (deliberate
    independence) — this test pins them SEMANTICALLY equal to name_rules so
    they cannot drift apart silently (the allowlist already drifted once,
    2026-12-12; GATEWAY prefix casing and GATEWAY_EXCEPTIONS parity were added
    2026-12-13)."""
    qa = _load_module(QA_SCRIPTS / "qa_check.py", "qa_check_tables")

    assert qa.FOREIGN_TOKENS == name_rules.FOREIGN_TOKENS
    # TOOLCOUNT/DESCRIPTION_LEAK: same behavior on the worked examples.
    for n, stripped in [("Apify News & Trends 2-Tool Pack MCP",
                         "Apify News & Trends MCP"),
                        ("Apify Job Boards Data (7 Tools) MCP",
                         "Apify Job Boards Data MCP")]:
        assert " ".join(qa.TOOLCOUNT_RE.sub("", n).split()) == \
            name_rules.strip_toolcount(n), n
    for n in ("Nautical miles to kilometers, number discarded MCP",
              "Wire Sink MCP, number discarded"):
        assert bool(qa.DESCRIPTION_LEAK_RE.search(n))
    # Gateway prefixes: same hosts, same brand names (case-insensitive).
    nr_gw = {h: p.lower() for h, p in name_rules.GATEWAY_PREFIXES}
    qa_gw = {h: p.lower() for h, p in qa.GATEWAY_PREFIXES}
    assert nr_gw == qa_gw
    # Exceptions parity: an exception host never requires a prefix in QA.
    for host in name_rules.GATEWAY_EXCEPTIONS:
        assert host in getattr(qa, "GATEWAY_EXCEPTIONS", ()), host
        assert qa.gateway_prefix_for("https://%s/mcp" % host) is None
    # Suffix exception parity.
    for n in ("MockMCP", "Action2MCP", "Model Context Protocol"):
        assert qa.SUFFIX_EXCEPTION_RE.search(n)
    assert not qa.SUFFIX_EXCEPTION_RE.search("Asana")
