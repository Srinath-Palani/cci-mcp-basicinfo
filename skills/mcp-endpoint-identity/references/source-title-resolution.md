# Source-title resolution — how to choose the canonical Name

The Name is the vendor's **product identity**, not the HTML SEO title, not a
registry alias, not the wire `serverInfo.name`, and not a name invented from the
URL slug. Use this procedure for every website.

## 1. Collect candidates before choosing

Fetch the vendor page and record every available title candidate:

| Candidate | Role |
|---|---|
| User/input title, when supplied | A claim to confirm, not automatically correct |
| Visible `H1` | Usually the canonical display name |
| JSON-LD `SoftwareApplication.name` | Structured product name; strong evidence |
| Breadcrumb product label | Supporting evidence |
| HTML `<title>` | Often SEO-modified; supporting evidence |
| `og:title` / `twitter:title` | Usually copied from the SEO title |
| Registry title | Fallback only when the vendor page is unavailable |

Do not select the first title you see. Do not select a title because it is
shorter, prettier, or easier to read.

## 2. Normalize candidates for comparison

For comparison only, normalize whitespace and apply these rules:

- Remove the site suffix: `· Apify`, `| Vendor`, `- Vendor Docs`.
- Remove pricing and marketing decoration: `[$1.5/1K]`, `($0.4/1k)`,
  `| $0.99/1k`, emoji, and standalone promotional years such as `2026` when the
  year is not part of the product identity.
- Fold typographic dashes to `-` for comparison.
- Preserve meaningful qualifiers: `(No Login Required)`, `(No Cookies)`, `API`,
  region, language, deployment, and functional descriptors.
- Preserve `&` vs `and` as the vendor uses it in the selected candidate.
- Do not translate during candidate comparison. Translation happens after the
  source-language canonical title is selected.

## 3. Decide which candidate is canonical

Apply in order:

1. **Input-title confirmation.** If the user/input supplied a title, and that
   exact title appears in a vendor-page candidate — or the candidate differs
   only by an SEO suffix after `-` or `:` — select the input title. Record the
   matching source. This is confirmation, not blind copying.
2. **H1 + JSON-LD agreement.** If H1 and JSON-LD agree, select that candidate
   even when the HTML/OG title is different.
3. **Independent-field support.** Otherwise score each normalized candidate by
   the number and strength of independent fields carrying it. H1/JSON-LD
   outrank HTML/OG/Twitter; breadcrumb supports; registry is last resort.
   Frequency across duplicated meta tags is not independent proof by itself.
4. **Visible-text repetition is supporting evidence only.** After removing
   scripts/styles, count EXACT full-candidate occurrences in visible text.
   Never count a short generic substring as support for a longer candidate.
   For example, `LinkedIn Jobs Scraper` may occur 12 times while the canonical
   H1 is `LinkedIn Jobs Scraper - Job Postings with Salary`; the short phrase
   is a shared category, not proof that the longer product name is wrong.
   Repetition is capped in `apify_name.py` so marketing copy cannot overwhelm
   H1/JSON-LD. Record `visible_exact_count` for the selected candidate.
5. **Tie.** Prefer H1, then JSON-LD, then breadcrumb, then HTML title.
6. **Conflict remains.** If two different product identities remain plausible,
   route to Human Review. Do not average them into a new name.

Record the selected candidate, its source, and the reason. Recommended internal
fields:

```json
{
  "name_candidates": [
    {"source": "h1", "value": "..."},
    {"source": "jsonld", "value": "..."},
    {"source": "title", "value": "..."}
  ],
  "name_selected_source": "h1+jsonld",
  "name_visible_exact_count": 2,
  "name_selection_reason": "H1 and JSON-LD agree; HTML title is SEO variant",
  "name_casing_source": "h1",
  "name_casing_noninitial": true
}
```

`name_casing_source` names the TITLE SURFACE the letter case was taken from, and
`name_casing_noninitial` records whether the first token was observed away from
the start of that surface. Both are required on any row whose Name is
lowercase-first (see section 3b).

## 3b. Casing authority — which surface the letter case comes from

Selecting the canonical WORDING (section 3) does not by itself settle the
LETTER CASE. Casing has its own authority rule.

**Casing comes only from a title surface.** The permitted surfaces are exactly:
visible `H1`, JSON-LD `SoftwareApplication.name`, breadcrumb product label,
HTML `<title>`, `og:title` / `twitter:title`, and the vendor's own nav or
product-card label.

**Running prose is wording evidence, never casing evidence.** A name read out of
a sentence or paragraph ("...you can connect loadbay to your agent...") carries
the case that sentence flow gave it, not the case the vendor chose. Use prose to
confirm that a product exists and what it is called; never to decide how it is
capitalized.

**Sentence-initial and title-initial position is not casing evidence in either
direction.** A token at the start of a sentence, an H1, or any other title
surface is capitalized by position, so that position proves nothing:

- it cannot show a name is capitalized — the capital may be positional only;
- it cannot show a name is lowercase — a lowercase brand is routinely
  capitalized when it opens a sentence.

Both directions are defects. Shipping `loadbay MCP` because a paragraph wrote it
mid-sentence is as wrong as shipping `Agentdatafeed MCP` because a sentence
opened with it. The catalogue's App Name column is a title position, not prose,
so prose casing never transfers to it unaltered.

**Lowercase-first ships only on positive proof.** A Name may keep a lowercase
first letter when EITHER:

1. the token appears lowercase in a NON-INITIAL position of a title surface
   (for example an H1 reading `Connect agentdatafeed to your stack`), OR
2. the token appears lowercase across 2+ INDEPENDENT title surfaces (for
   example H1 and JSON-LD `name` both reading `agentdatafeed`).

Record `name_casing_source` and `name_casing_noninitial`, and quote the title
surfaces in evidence. Without that proof, route the row to Human Review with the
collected title-surface quotes — do not capitalize it silently and do not ship
the lowercase form on prose alone.

Intra-word casing the vendor sets (`mxHERO`, `LlamaCloud`, `CloudBase`,
`0xArchive`, `AutoRAG`) is unaffected by this section and stays verbatim; this
rule governs only which surface the case is read FROM.

## 4. Special characters trigger a cross-registry identity check

ORDER MATTERS (user rule 2026-12-12): resolve the source title FIRST (verbatim
from the vendor page — registry only as fallback), THEN apply the Name
character allowlist as a filter. The allowlist never contributes a character.
Characters outside `_ # * @ : ! + / ( ) & -` are resolved out at resolution
time; the renderer's strip is a logged safety net only.

If the selected candidate contains `:`, `,`, `-`, `&`, parentheses, or any
other special character, do NOT immediately ship the long vendor title. Recheck
how other registries name THE SAME endpoint/actor — AgentAtlas, Glama,
Docker/mcp-registry, or another public registry.

- Confirm the mapping by actor ID, endpoint URL, or repository identity. A
  similar product name alone is not enough.
- If an endpoint-mapped registry confirms the full candidate, keep it.
- If it confirms the concise base before a descriptive `:`, `-`, `|`, or comma
  suffix, prefer that concise registry name. Example: Apify H1
  `Lead List Contact Enricher: Verified Emails, Phones & Socials`, while
  AgentAtlas and Glama map the same actor to `Lead List Contact Enricher` →
  final `Apify Lead List Contact Enricher MCP`.
- A functional qualifier confirmed by the registry, such as
  `(No Login Required)`, stays.
- No endpoint-mapped registry evidence, or conflicting registry identities,
  means Human Review. Do not choose whichever title looks cleanest.

## 5. Normalize the selected title into the final Name

After selection and any required registry recheck:

1. Translate non-English descriptors to English; keep recorded brand/acronym
   tokens. Follow `name-translation.md`.
2. Drop `Server`, tool counts, actor counts, pack sizes, prices, and harness
   clauses.
3. Preserve functional qualifiers such as `No Login Required` and `No Cookies`.
4. Apply the gateway/registry prefix.
5. Append ` MCP`.
6. Ensure the result is ASCII and unique in the report.

## Apify-specific procedure

Apify actor pages commonly have different H1 and SEO titles. Use the reusable
helper `scripts/apify_name.py`; do not improvise the parsing.

### Single-actor endpoint

For an Apify MCP URL, parse `tools` / `actors` and remove control entries:

- `actors`
- `docs`
- `fetch-actor-details`
- `apify/web-fetch`
- `apify/web-search`

If exactly one product actor remains, fetch:

```text
https://apify.com/<namespace>/<actor>
```

Collect H1, JSON-LD `SoftwareApplication.name`, breadcrumb, HTML title,
`og:title`, and `twitter:title`. Then:

```python
selected, reason = apify_name.select_title(
    candidates, given_title=input_title, visible_text=visible_page_text)
if apify_name.needs_registry_recheck(selected):
    # Fetch AgentAtlas/Glama/other registry entries and confirm they map to
    # THIS actor/endpoint before passing their titles here.
    selected, registry_reason = apify_name.confirm_with_registries(
        selected, endpoint_mapped_registry_candidates)
    if not selected:
        # Human Review; do not render a guessed name.
        pass
name = apify_name.final_name(selected)
```

Examples:

- H1 `LinkedIn Jobs Scraper (No Login Required)` →
  `Apify LinkedIn Jobs Scraper (No Login Required) MCP`.
  The qualifier is identity and must not be dropped.
- Input title `Lever Jobs Scraper API`, confirmed by the HTML/OG title
  `Lever Jobs Scraper API — Live Career Sites` →
  `Apify Lever Jobs Scraper API MCP`.
  Without that input title, H1/JSON-LD
  `Lever.co Jobs Scraper API — Career Sites` is the stronger candidate; do not
  silently shorten it unless the shorter form is independently confirmed.
- H1 `Bulk Email Sender: SMTP, Resend, SendGrid [$1.5/1K 💰]` →
  `Apify Bulk Email Sender: SMTP, Resend, SendGrid MCP`.
  Price and emoji are not identity.

### Apify suffix and creator rule

Do not copy everything after the product base. Split a candidate at a
descriptive `:`, spaced `-`, or `|` and classify the suffix:

- **Keep a short functional identity descriptor** such as `Job Listings API`
  or `Job Postings API`.
- **Remove feature/marketing context** such as `New Postings Since Any Date`,
  `Salary, Remote, Last 24 Hours`, `Verified Emails, Phones & Socials`, output
  formats, pricing, and popularity claims.
- If H1 and HTML title differ, prefer the candidate that retains a real
  functional descriptor over a candidate whose suffix was removed as feature
  context. Thus `Lever Job Scraper - Job Listings API` is preferred over
  `Lever Job Scraper: Company Job Listings to JSON`.
- If two actors then share the same product base, append the documented creator:
  `Apify Lever Jobs Scraper & API by Public Records MCP` and
  `Apify Lever Jobs Scraper & API by Anshuman Atrey MCP`.
- Never restore the removed marketing suffix just to make names unique. The
  creator is the disambiguator. Record the creator from the actor page's author
  metadata/breadcrumb, and mark third-party actors `Community`, not `Official`.

If the actor page returns 404/Page not found, do not invent a replacement name.
Use another cited vendor/registry source or route to Human Review.

### Multi-actor bundle

If more than one product actor remains, the endpoint is a **pack**, not one
actor. Do not name it after a single actor and do not concatenate actor names.
**The registry prefix alone is never a valid name:** `Apify MCP`,
`Apify Tools MCP`, and `Universal MCP` fail. The prefix must be followed by a
specific publisher/product/capability descriptor.

- If the user/input title or vendor pack page gives a pack title, confirm and
  use it.
- Otherwise use `<Apify> <Publisher> <shared capability> MCP` only when the
  shared publisher and capability are explicit in the actor list/docs.
- Never include `(14 Actors)`, tool counts, or the full actor list.
- If no defensible shared pack title exists, route to Human Review.
- Check the resulting name against every other pack; duplicate names fail.
- For subset/superset packs from one publisher, use a real content distinction,
  never a count. Example: `Apify Locaihost Data Tools MCP` for the base pack and
  `Apify Locaihost Data & Content Tools MCP` for the pack additionally carrying
  content/crawler and extra data-source actors.

### Direct `*.apify.actor` endpoint

Use the actor's own Apify page when it can be resolved from the host. Apply the
same H1/JSON-LD procedure and the `Apify` prefix. If the host-to-actor mapping
is ambiguous, do not guess from the host label alone.

## Official vendor endpoint vs community deployment

Name and Distribution are separate decisions, but they must agree.

- The vendor's own domain, or an endpoint explicitly listed in the vendor's
  official docs, keeps the plain product name: `Jiggicons MCP` / `Official`.
- A third-party hosted copy is `Community` even when it redirects to the vendor
  or returns identical `serverInfo`. Identical wire identity is not proof of
  vendor ownership.
- The community copy must not reuse the official plain name. With a documented
  creator: `Jiggicons by John MCP`. Record `name_creator`.
- Without a creator, use the hosting provider or registry prefix:
  `Vercel Jiggicons MCP`. Record `name_deployment_prefix`.
- Never invent a creator from a username or hostname. If neither creator nor
  provider/registry can be established, route to Human Review.
- The renderer and self-audit require this evidence for Community rows on
  generic hosting platforms. Duplicate-name checks separately prevent the
  official and community rows from shipping with the same name.

## Reviewer checklist

The independent reviewer must re-fetch the page and answer:

1. Which exact candidate did H1, JSON-LD, breadcrumb, and HTML title carry?
2. Was an input title confirmed, or merely copied?
3. Were price/year/SEO fragments removed?
4. Were functional qualifiers preserved?
5. Was a non-English descriptor translated?
6. Is this a single actor or a multi-actor pack?
7. Is the final name unique?

A reviewer who checks only that the final name appears somewhere on the page has
not verified the canonical name.
