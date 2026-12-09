#!/usr/bin/env python3
"""Tests for deterministic Apify source-title selection."""

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import apify_name  # noqa: E402


def test_product_actor_extraction():
    assert apify_name.product_actors(
        "https://mcp.apify.com?tools=deepaksheoran172/linkedin-jobs-scraper-no-login"
    ) == ["deepaksheoran172/linkedin-jobs-scraper-no-login"]
    assert apify_name.product_actors(
        "https://mcp.apify.com/?tools=actors,docs,jobdata/lever-jobs-scraper,"
        "apify/web-fetch,apify/web-search"
    ) == ["jobdata/lever-jobs-scraper"]
    assert apify_name.product_actors(
        "https://mcp.apify.com?tools=fetch-actor-details,magnova/lighthouse-audit"
    ) == ["magnova/lighthouse-audit"]


def test_pricing_and_site_suffix_are_not_identity():
    assert apify_name.clean_title(
        "Bulk Email Sender: SMTP, Resend, SendGrid [$1.5/1K 💰]"
    ) == "Bulk Email Sender: SMTP, Resend, SendGrid"
    assert apify_name.clean_title(
        "Likee Scraper | Videos, Comments & Hashtags | $0.99/1k"
    ) == "Likee Scraper - Videos, Comments & Hashtags"
    assert apify_name.clean_title(
        "LinkedIn Jobs Scraper 2026 (No-Login, Fast & Verified) · Apify"
    ) == "LinkedIn Jobs Scraper 2026 (No-Login, Fast & Verified)"


def test_h1_jsonld_agreement_wins_over_seo_title():
    candidates = [
        ("title", "LinkedIn Jobs Scraper 2026 (No-Login, Fast & Verified) · Apify"),
        ("og:title", "LinkedIn Jobs Scraper 2026 (No-Login, Fast & Verified) · Apify"),
        ("h1", "LinkedIn Jobs Scraper (No Login Required)"),
        ("jsonld", "LinkedIn Jobs Scraper (No Login Required)"),
    ]
    selected, _ = apify_name.select_title(candidates)
    assert selected == "LinkedIn Jobs Scraper (No Login Required)"
    assert apify_name.final_name(selected) == \
        "Apify LinkedIn Jobs Scraper (No Login Required) MCP"


def test_input_title_confirmed_on_vendor_page_wins():
    candidates = [
        ("h1", "Lever.co Jobs Scraper API — Career Sites"),
        ("jsonld", "Lever.co Jobs Scraper API — Career Sites"),
        ("title", "Lever Jobs Scraper API — Live Career Sites · Apify"),
        ("og:title", "Lever Jobs Scraper API — Live Career Sites · Apify"),
    ]
    selected, reason = apify_name.select_title(
        candidates, given_title="Lever Jobs Scraper API")
    assert selected == "Lever Jobs Scraper API"
    assert "input title confirmed" in reason
    assert apify_name.final_name(selected) == "Apify Lever Jobs Scraper API MCP"


def test_visible_frequency_is_exact_and_capped():
    candidates = [
        ("h1", "LinkedIn Jobs Scraper - Job Postings API"),
        ("jsonld", "LinkedIn Jobs Scraper - Job Postings API"),
        ("title", "LinkedIn Jobs Scraper - Salary, Description, CSV"),
    ]
    visible = (
        "LinkedIn Jobs Scraper - Job Postings API. "
        "LinkedIn Jobs Scraper - Job Postings API. "
        + "LinkedIn Jobs Scraper " * 12
    )
    selected, reason = apify_name.select_title(candidates, visible_text=visible)
    assert selected == "LinkedIn Jobs Scraper - Job Postings API"
    assert "visible exact count=2" in reason


def test_special_character_triggers_registry_recheck():
    selected = "Lead List Contact Enricher: Verified Emails, Phones & Socials"
    assert apify_name.needs_registry_recheck(selected)
    confirmed, reason = apify_name.confirm_with_registries(selected, [
        ("agentatlas", "Lead List Contact Enricher MCP server"),
        ("glama", "Lead List Contact Enricher"),
    ])
    # AgentAtlas's generic "MCP server" suffix is removed before comparison.
    assert confirmed == "Lead List Contact Enricher"
    assert apify_name.final_name(confirmed) == \
        "Apify Lead List Contact Enricher MCP"


def test_special_character_without_registry_evidence_needs_review():
    selected = "Lead List Contact Enricher: Verified Emails, Phones & Socials"
    confirmed, reason = apify_name.confirm_with_registries(selected, [])
    assert confirmed == ""
    assert "requires an endpoint-mapped" in reason


def test_registry_can_confirm_functional_qualifier():
    selected = "LinkedIn Jobs Scraper (No Login Required)"
    confirmed, _ = apify_name.confirm_with_registries(selected, [
        ("agentatlas", "LinkedIn Jobs Scraper (No Login Required)"),
    ])
    assert confirmed == selected


def test_lever_suffix_and_creator_decisions():
    # Feature/freshness context is removed.
    assert apify_name.product_title(
        "Lever Jobs Scraper & API: New Postings Since Any Date"
    ) == "Lever Jobs Scraper & API"
    assert apify_name.product_title(
        "Lever Jobs Scraper & API - Salary, Remote, Last 24 Hours"
    ) == "Lever Jobs Scraper & API"
    # A short functional API descriptor is retained from the vendor title.
    candidates = [
        ("h1", "Lever Job Scraper: Company Job Listings to JSON"),
        ("jsonld", "Lever Job Scraper: Company Job Listings to JSON"),
        ("title", "Lever Job Scraper - Job Listings API · Apify"),
    ]
    selected, _ = apify_name.select_title(candidates)
    assert selected == "Lever Job Scraper - Job Listings API"
    assert apify_name.final_name(selected) == \
        "Apify Lever Job Scraper - Job Listings API MCP"
    assert apify_name.final_name(selected, creator="Turgay NANTA") == \
        "Apify Lever Job Scraper - Job Listings API by Turgay NANTA MCP"
    assert apify_name.final_name(
        "Lever Jobs Scraper & API: New Postings Since Any Date",
        creator="Public Records") == \
        "Apify Lever Jobs Scraper & API by Public Records MCP"


def test_multi_actor_pack_has_no_single_actor_name():
    actors = apify_name.product_actors(
        "https://mcp.apify.com?tools=leoworks/a,leoworks/b,leoworks/c")
    assert len(actors) == 3
    # The caller must use the pack's own documented title, not one actor's H1.
