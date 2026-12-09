#!/usr/bin/env python3
"""
mcp-basicinfo-validator — Phase 2 deterministic checks.

Schema/rule conformance for CSVs produced by /MCP:mcp-basic-info.
NO network calls. Same input => same output.

Usage:
  validate.py <per-server.csv>           # schema + rule checks for one per-server CSV
  validate.py --batch <batch.csv> <dir>  # batch header + re-derivation vs per-server CSVs in <dir>
  validate.py --schema                   # print both expected schemas and exit
  validate.py --version                  # print version and exit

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
  - Path containment: batch per-server lookup stays inside the supplied dir
    (slugger already strips path separators; double-checked with realpath).
"""

__version__ = "1.20.0"

import csv
import json
import os
import re
import sys
import urllib.parse

# Resource bound: refuse pathologically large inputs (DoS guard).
MAX_BYTES = 10 * 1024 * 1024  # 10 MiB is far above any legitimate report

# CSV formula-injection: characters that make a spreadsheet treat a cell as a
# formula when the report is opened. Prefix with a single quote to neutralize.
_FORMULA_LEAD = ("=", "+", "-", "@", "\t", "\r", "\n")


def sanitize(value):
    """Neutralize spreadsheet-formula injection in an untrusted cell value.

    Returns a safe string for echoing into the validation report. A leading
    formula character is escaped with a single quote; embedded CR/LF/TAB are
    replaced with spaces so a cell cannot break out of its field.
    """
    if value is None:
        return ""
    s = str(value)
    s = s.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    if s.startswith(_FORMULA_LEAD):
        s = "'" + s
    return s

# ---------------------------------------------------------------- schemas

SCHEMA_V1 = [
    ("Server Info", ["Name", "Description", "Category", "Endpoint URL"]),
    ("Distribution Type", ["Official", "Community"]),
    ("Pricing", ["Free", "Paid"]),
    ("Hosting Provider", ["SaaS Vendor", "3rd Party SaaS", "GitHub", "GitLab",
                          "Bitbucket", "SourceHut/Gitea/Gogs"]),
    ("Data Protection", ["TLS 1.3", "TLS 1.2", "Lower versions or no encryption"]),
    ("Transport Protocol", ["STDIO", "HTTP/SSE", "StreamableHttp", "FastAPI"]),
    ("Deployment Approach", ["Local", "Container", "Remote"]),
]

SCHEMA_V2 = [
    ("Server Info", ["Name", "Description", "Category", "Endpoint URL",
                     "Traffic name", "Handshake name", "Handshake title"]),
    ("Distribution Type", ["Official", "Community"]),
    ("Pricing", ["Free", "Paid"]),
    ("Hosting Provider", ["SaaS Vendor", "3rd Party SaaS", "GitHub", "GitLab",
                          "Bitbucket", "SourceHut/Gitea/Gogs"]),
    ("Authentication", ["OAuth 2.1 - Authorization Code Flow",
                        "OAuth 2.1 - Client Credentials Flow",
                        "Bearer Token", "Personal Access Token", "API Token"]),
    ("Data Protection", ["TLS 1.3", "TLS 1.2", "Lower versions or no encryption"]),
    ("Transport Protocol", ["STDIO", "HTTP/SSE", "StreamableHttp", "FastAPI"]),
    ("Tools Operations", ["Read-only operations",
                          "Read-only and/or update operations",
                          "Read-only update and/or delete operations"]),
    ("Deployment Approach", ["Local", "Container", "Remote"]),
    ("Compliance & Certifications", ["HIPAA", "GDPR", "SOC 2", "FedRAMP"]),
    ("Capabilities", ["Tools", "Resources", "Prompts", "Sampling"]),
]

BATCH_HEADER_V1 = ["endpoint_status", "input_name", "endpoint_url", "name",
                  "distribution", "pricing_free", "pricing_paid", "hosting", "category",
                  "tls", "transport", "deployment", "description"]
# legacy v2 header (pre-unification runs) — accepted read-only for validating old batches
BATCH_HEADER_V2 = ["input_name", "endpoint_url", "name", "distribution",
                  "pricing_free", "pricing_paid", "hosting", "category", "tls",
                  "transport", "deployment", "description", "endpoint_status"]
# CLEAN report header (2026-12-01 user rule): the shareable 11-column final
# report — the frozen v1 header minus endpoint_status + input_name. Recognized
# so the packaging step's clean reports validate; it has no status column, so
# row-level status traps (26/27/28/29/30) are skipped and pairing checks run.
BATCH_HEADER_CLEAN = ["endpoint_url", "name", "distribution", "pricing_free",
                      "pricing_paid", "hosting", "category", "tls", "transport",
                      "deployment", "description"]
# legacy alias (v2) — kept so older call sites keep working
BATCH_HEADER = BATCH_HEADER_V2

# Non-per-server files that may live in a run dir — never indexed as per-server data
# (mirrors render_batch.py's ARTIFACT_FILES).
ARTIFACT_FILES = {"cleaned_endpoints.csv", "intake_report.csv", "discovered_sets.csv",
                  "probe_results.csv", "intake_summary.json", "endpoint_status.json",
                  "validation_verdicts.json"}

PER_SERVER_HEADER = ["Category", "Attribute", "Status",
                     "Evidence / Value", "Verification Method"]

ALLOWED_STATUS = {"Yes", "No", "Connection Pass – Yes",
                  "Connection Failed, marked based on source: Yes",
                  "NA", "BLANK"}
FREE_TEXT_ATTRS = {"Name", "Description", "Category", "Endpoint URL", "Traffic name"}

DESC_TAIL = "directly into conversational workspaces."
DESC_PLACEHOLDERS = [
    "documented capabilities access",
    "the server's tools",
    "generic placeholder",
]

# Probe/status facts AND research-process meta-commentary that NEVER belong in a
# Description (validator trap 25, 2026-12-01: merged report shipped 23/121
# descriptions leaking 402/404/502/"suspended"/"could not be enumerated", and a
# second pass shipped "no documentation was found"/"archived metadata only"/
# "as described by the vendor" filler — endpoint_status is the only home for
# status facts; the Description is purely about the endpoint's function, use
# case, and exposed tools). Checked case-insensitively; product names that
# legitimately contain digits (Klymax402, x402) are whitelisted by stripping
# them first.
# Trap 25 probe-leak regex. Status codes are a leak ONLY in status context —
# within ~24 chars of a probe/status keyword (returns, error, gateway,
# persistent, refuses, HTTP, Cloudflare…). A bare 3-digit number next to a
# NOUN is usually a legitimate vendor count ("500 cocktail recipes",
# "1,500+ deals" — 2026-12-02 live false positives: AgentDeals, Cocktail
# Glass). The code must not be glued to another number (1,500 / 500+ are
# counts, never codes). 19-case canary-tested both directions.
_LEAK_KEYWORDS = (r"refuses?|returns?|returned|responds?|responded|answers?|answered|persistent|"
                  r"error|status|code|https?|gateway|origin|timeout|unrouted|"
                  r"unavailable|failure|failed|gone|closed|blocked|waf\b|nxdomain|"
                  r"internal error|service unavailable|cloudflare|connection|"
                  r"probe|retr(?:y|ies)|request(?:s|ed)?|endpoint|deployment|suspended|deleted|payment")
_LEAK_CODE = r"(?<![\d])(?<!\d,)(?:40[0-9]|41[0-9]|50[0-9]|52[0-9]|10[0-9][0-9])(?![\d])"
DESC_PROBE_LEAK_RE = re.compile(
    rf"\b(?:{_LEAK_KEYWORDS})\b[^.]{{0,24}}{_LEAK_CODE}"
    rf"|{_LEAK_CODE}[^.]{{0,24}}\b(?:{_LEAK_KEYWORDS})\b"
    r"|refuses requests|function undocumented|upstream is dead"
    r"|endpoint persistently|endpoint unreachable|could not be enumerated"
    r"|no tools could be|request-limit|unrecoverable|no information is recoverable"
    r"|no archived or reachable|deployment is gone|does not resolve|origin is down"
    r"|waf-blocked|suspended service|deleted service|site deleted|site not found"
    r"|deployment_not_found|netskope|nxdomain|all requests 401|dns resolution"
    r"|unrouted|error 1042|render suspended|service suspended|is suspended"
    # research-process meta-commentary (2026-12-01 second pass)
    r"|no documentation was found|publishes no mcp documentation"
    r"|no mcp capability text|archived metadata only|not yet documented"
    r"|no verified users|cannot integrate|under construction|none identified"
    r"|work-in-progress|no function documented|unidentif"
    r"|as described by the (vendor|service|protocol)|where available"
    r"|no tool documentation|no public documentation|no reachable vendor"
    r"|unknown vendor|no docs or listing",
    re.I,
)
DESC_PROBE_WHITELIST = ("Klymax402", "x402", "Seedance 2.0")

# Attribute columns that MUST be empty on a DEAD batch row (validator trap 26,
# 2026-12-01 user rule: a completely-dead endpoint carries no attributes — only
# endpoint_status + input_name + endpoint_url are written. Gated/blocked-alive
# rows keep their attributes.)
BATCH_ATTR_COLS = ("name", "distribution", "pricing_free", "pricing_paid",
                   "hosting", "category", "tls", "transport", "deployment",
                   "description")
# Pricing/category hard defaults for NON-dead rows (2026-12-01 user rules):
# unfound pricing is never NA; category is never blank/NA/"not determinable".
CAT_BAD_RE = re.compile(r"^\s*$|^na$|not determinable", re.I)
# Trap 43 (2026-12-03 user rule): category must be EXACTLY one of the 4-value
# taxonomy — any other value is INVENTED and forbidden ("Business and Finance",
# "Finance and Payments", "Healthcare", "IoT Management"…). Classify by the
# tool's FUNCTION into the nearest of the 4. Hosting must come from the closed
# hosting vocabulary below.
CATEGORY_TAXONOMY = frozenset({
    "File and Document Management",
    "Developer and Coding Tools",
    "Data and Information Retrieval",
    "Productivity and Communication",
})
HOSTING_VOCAB = frozenset({
    "saas vendor", "3rd party saas", "github", "gitlab", "bitbucket",
    "sourcehut/gitea/gogs",
})

# Trap 32 (2026-12-01 user rule): no special characters in name/description —
# accented letters must be ASCII-folded (ã→a, ç→c, á→a) and typographic dashes
# replaced with a plain hyphen. Live case: batch 4 shipped "Aclimação MCP",
# "Ablakunio Nyílászáró MCP", "São Paulo" in a description.
NON_ASCII_RE = re.compile(r"[^\x00-\x7F]")

# Trap 34 (2026-12-02 user rule; amended 2026-12-03 user override): parentheses
# are the ONLY special BRACKET characters allowed in name/description — no
# : ; @ # $ % ^ * _ ~ ` | < > [ ] { } \. The AMPERSAND "&" is ALLOWED
# (2026-12-03 user override) when the vendor's own branding uses it (MotherDuck
# & DuckDB, Weights & Biases, Wyndham Hotels & Resorts) — match the vendor page;
# do NOT rewrite "&" to "and". Live cases in the 2026-12-02 batch3 run: "SEC
# EDGAR: full-text filing search", ad_reader / ask_pipeworx tool names,
# "Code::Stats", "@aliases". Hyphens, commas, periods, apostrophes, and
# parentheses are fine.
FORBIDDEN_CHAR_RE = re.compile(r"[:;@#$%^*_~`|<>\[\]{}\\]")
# Trap 35 (2026-12-02 user rule): sensitive phrases never written in a
# description, even when the server's own domain is that topic. Live case:
# "research chapter 11 bankruptcy cases" (ElevenFlo). Reworded functionally
# ("research US corporate restructuring cases from structured docket data").
SENSITIVE_PHRASES = (
    "chapter 11 bankruptcy",
    "chapter 11 case",
    "chapter eleven",
)
# Trap 36 (2026-12-02 user rule): "(Unofficial)" is a distribution signal, never
# part of a name or description — a vendor/registry title marker declaring the
# wrapper is not endorsed by the underlying vendor (Pipeworx pack pages:
# "GunBroker (Unofficial)", "Bamboohr (Unofficial)"). It must be dropped from
# Name/Description and recorded as Distribution Type: Community = Yes, with the
# status noted in the Distribution evidence cell. A report writing
# "(Unofficial)" in name or description is a defect (case-insensitive).
UNOFFICIAL_RE = re.compile(r"\(\s*unofficial\s*\)", re.I)

NAME_SUFFIX_EXCEPTIONS = ("MockMCP", "Model Context Protocol")

# Traps 38–41 (2026-12-03 user rules) — wrapper-gateway prefix checks. A wrapper
# gateway host serving many unrelated packs must prefix each pack's Name with the
# gateway vendor's token (Pipeworx, Lazymac, …), evidence from the gateway's own
# root page/JSON. Brand-joined prefixes pass (ViridisOS). Exception hosts (pure
# registries / personal proxies) keep the tool's own name, no prefix.
#
# v1.20.0 (2026-12-07): the gateway table moved to scripts/gateways.json so new
# gateways are added by DATA, never code. Each entry also carries a distribution
# class: 'operator' (gateway vendor runs the endpoint — uniform Official is
# legitimate; pipeworx, decided 2026-12-07) or 'per-pack' (distribution must be
# decided per pack; a blanket Official pile on one host is the trap-45 defect).
# Built-in defaults below are the fallback when gateways.json is absent.
_GATEWAY_JSON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "gateways.json")


def _load_gateway_table():
    """Load the gateway prefix/distribution table from gateways.json.

    Returns (prefix_map, prefix_globs, exceptions) where prefix_map values are
    (prefix_token, distribution_class). Falls back to the built-in defaults on
    any load/parse error — the validator must never fail because a data file
    is missing or malformed.
    """
    prefix, globs, excepts = {}, [], []
    try:
        with open(_GATEWAY_JSON_PATH, encoding="utf-8") as f:
            tbl = json.load(f)
        for host, spec in tbl.get("prefix", {}).items():
            prefix[host.lower()] = (spec["prefix"],
                                    spec.get("distribution", "per-pack"))
        for g in tbl.get("prefix_globs", []):
            globs.append((g["startswith"], g["endswith"], g["prefix"],
                          g.get("distribution", "per-pack")))
        excepts = [h.lower() for h in tbl.get("exceptions", [])]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if not prefix:  # fall back to the frozen built-in defaults
        prefix = {
            "gateway.pipeworx.io": ("Pipeworx", "operator"),
            "api.lazy-mac.com": ("Lazymac", "per-pack"),
            "api.mcp.ai": ("MCP.ai", "per-pack"),
            "mcp.apify.com": ("Apify", "per-pack"),
            "mcp.viridisconservation.com": ("Viridis", "per-pack"),
            "tooloracle.io": ("ToolOracle", "per-pack"),
            "feedoracle.io": ("FeedOracle", "per-pack"),
            "mcp.mcpbundles.com": ("MCPBundles", "per-pack"),
            "mcp.olyport.com": ("Olyport", "per-pack"),
        }
        globs = [("apim-agentforge-", ".azure-api.net", "AgentForge", "per-pack")]
        excepts = ["server.smithery.ai",
                   "nexgendata-mcp-proxy.steve-corbeil.workers.dev"]
    return prefix, globs, excepts


GATEWAY_PREFIX, GATEWAY_PREFIX_GLOBS, GATEWAY_PREFIX_EXCEPT = \
    _load_gateway_table()
# Every known gateway-vendor token (for trap 41 cross-gateway mismatch).
GATEWAY_FAMILY = {v[0] for v in GATEWAY_PREFIX.values()} | \
    {g[2] for g in GATEWAY_PREFIX_GLOBS}
# Trap 45 threshold: a non-operator gateway host whose packs are ALL Official
# across at least this many rows is a blanket-distribution defect.
GATEWAY_DIST_MIN_ROWS = 5

# Trap 42 brand whitelist — legitimate doubled brand tokens that are NOT
# stutters (Coc Coc is the Vietnamese browser brand).
DOUBLED_BRAND_WHITELIST = frozenset({"coc"})

# F4 (2026-12-03) — dual noun/verb words the desc-nonverb check must not flag
# when used as verbs ("file court documents", "record expenses").
DUAL_NOUN_VERB_ALLOW = frozenset({
    "file", "record", "report", "map", "track", "scan", "query", "search",
})

# F5/F6 (2026-12-03) — banned marketing/verb words, matched WHOLE-WORD only.
# "super" must not match "superhero"/"supervisors"; "great" must not match the
# brand "Great Question". Verb "helps" banned; noun "help desk/center" exempt.
BANNED_WORD_RE = re.compile(
    r"\b(specialized|amazing|powerful|super|great|excellent|helps)\b", re.I)
BANNED_WORD_BRAND_EXEMPT = frozenset({"great question", "streamline hq"})

# V1 (2026-12-03) — allowed endpoint_status class tokens. validate.py previously
# read only DEAD/TRANSIENT/RECOVERED prefixes and was blind to the OPEN/OAUTH/KEY
# class — a KEY-vs-OAUTH flip was invisible to the deterministic pass. A token
# outside this vocabulary is a defect.
STATUS_CLASS_VOCAB = (
    "OPEN", "OAUTH-GATED", "KEY-GATED", "WAF-BLOCKED",
    "DEAD", "TEMPORARILY DOWN", "TRANSIENT-DOWN", "RECOVERED",
)

# Placeholder/user-input URL pattern: an unresolved {token} template segment in the
# endpoint URL ({studio}-{game}, {connector_token}, {namespace}, {private_cloud_url} …).
# Such URLs are dropped at the researcher's Step 0 (logged USER-INPUT-REQUIRED) —
# a report row carrying one is a defect (validator trap 20).
PLACEHOLDER_RE = re.compile(r"\{[A-Za-z0-9_-]+\}")

# ---------------------------------------------------------------- helpers


def defect(defects, check, detail):
    defects.append(f"[{check}] {detail}")


class UnsafeInput(Exception):
    """Raised when an input file fails a security preflight (symlink/size)."""


def preflight(path):
    """Security preflight for an input file. Raises UnsafeInput on violation."""
    if os.path.islink(path):
        raise UnsafeInput(f"refusing to read symlink: {path}")
    if not os.path.isfile(path):
        raise UnsafeInput(f"not a regular file: {path}")
    size = os.path.getsize(path)
    if size > MAX_BYTES:
        raise UnsafeInput(f"file too large ({size} bytes > {MAX_BYTES}): {path}")


def read_csv(path):
    preflight(path)
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    return rows


def detect_schema(rows):
    """Return (schema_name, expected) or (None, None)."""
    n = len(rows) - 1  # minus header
    if n == sum(len(a) for _, a in SCHEMA_V1):
        return "v1", SCHEMA_V1
    if n == sum(len(a) for _, a in SCHEMA_V2):
        return "v2", SCHEMA_V2
    return None, None


def expected_pairs(schema):
    return [(cat, attr) for cat, attrs in schema for attr in attrs]


def name_base(name):
    return name[:-4] if name.endswith(" MCP") else name


# Trap 33 (2026-12-02, user rule — live case: batch3 run shipped 132/380 broken
# descriptions). The sentence-1 verb slot must be a VERB PHRASE; sentence 2 must
# be per-server; vendor proper nouns keep vendor-page casing; no truncation,
# doubling, or spacing errors.
# Common verbs seen across clean catalogue-style descriptions.
DESC_VERBS = re.compile(
    r"^(?:read|write|send|receive|manage|search|query|fetch|create|update|delete|list|run"
    r"|accept|convert|evaluate|filter|access|get|post|browse|track|monitor|analyze|generate"
    r"|build|download|upload|process|handle|use|work|interact|perform|execute|retrieve"
    r"|look ?up|check|verify|publish|share|revise|score|explore|anchor|record|register"
    r"|serve|route|move|preserve|validate|translate|audit|improve|add|remove|put|watch"
    r"|play|draw|design|deploy|discover|answer|ask|offer|sell|buy|pay|charge|quote|order"
    r"|ship|count|parse|scrape|crawl|summarize|extract|compare|compute|calculate|measure"
    r"|detect|identify|classify|categorize|group|sort|select|choose|recommend|suggest"
    r"|plan|schedule|book|reserve|enroll|subscribe|notify|alert|remind|report|log|store"
    r"|save|load|import|export|sync|connect|link|bind|mount|configure|customize|extend"
    r"|test|debug|fix|patch|provision|automate|view|display|present|stream|figure"
    r"|research|request|exchange|operate|make|procure|host|participate|enforce"
    r"|serve|mirror|mint|burn|stake|swap|bridge|lend|borrow|earn|claim|airdrop"
    r"|text|call|dial|transcribe|caption|embed|cite|reference|resolve|shorten"
    r"|preview|annotate|segment|redact|mask|notarize|timestamp|attest|trace"
    r"|forecast|predict|simulate|estimate|dispatch|migrate|restore|persist"
    r"|refresh|invalidate|bulk[- ]create|bulk[- ]manage|self[- ]host"
    r"|configure|automate|visualize|render|edit|format|clean|normalize|understand"
    r"|interpret|explain|describe|outline|draft|compose|correlate|place|resolve"
    r"|track|trace|prepare|estimate|rate|rank|weigh|browse|explore|seek|locate|pinpoint"
    r"|review|inspect|study|learn|practice|train|coach|teach|tutor|grade|assess"
    r"|draft|compose|rewrite|refine|polish|proofread|correct|complete|finish|sign"
    r"|approve|reject|approve|deny|block|allow|enable|disable|start|stop|pause|resume"
    r"|restart|reset|launch|trigger|initiate|begin|commence|back|support|endorse"
    r"|advise|counsel|guide|lead|direct|steer|navigate|pilot|captain|command|instruct"
    r"|notify|announce|broadcast|inform|tell|discuss|chat|converse|talk|speak"
    r"|transform|change|alter|modify|adjust|tune|calibrate|adapt|evolve|develop"
    r"|own|possess|hold|keep|retain|maintain|sustain|continue|carry|bring|take|give"
    r"|meet|join|combine|merge|unify|consolidate|aggregate|sum|total|tally|enumerate"
    r"|catalog|index|file|lodge|apply|submit|declare|state|assert|claim|prove"
    r"|demonstrate|exhibit|reveal|expose|uncover|sense|perceive|notice|observe|watch"
    r"|peruse|consume|drink|eat|taste|purchase|acquire|obtain|collect|gather|amass"
    r"|accumulate|stockpile|inventory|supply|provide|furnish|equip|deliver|distribute"
    r"|allocate|assign|delegate|dispatch|forward|relay|broadcast|transmit|cast|stream"
    r"|mirrors?|reflect|echo|duplicate|copy|paste|clone|fork|branch|merge|rebase"
    r"|read|write|edit|view|preview|open|close|lock|unlock|seal|wrap|unwrap|pack"
    r"|unpack|compress|decompress|encode|decode|encrypt|decrypt|hash|checksum"
    r"|serialize|deserialize|compile|transpile|execute|invoke|call|trigger|emit"
    r"|listen|hear|record|capture|snapshot|image|photograph|scan|image|x-?ray"
    r"|diagnose|treat|heal|cure|repair|mend|restore|recover|backup|archive|preserve"
    r"|commit|push|pull|clone|checkout|switch|tag|release|version|deploy|rollback"
    r"|scale|balance|route|proxy|gateway|tunnel|bridge|connect|attach|pair|link"
    r"|sync|synchronize|replicate|mirror|cache|buffer|queue|schedule|batch|chunk"
    r"|paginate|scroll|filter|refine|narrow|widen|expand|broaden|deepen|extend"
    r"|shorten|reduce|decrease|increase|grow|shrink|condense|simplify|clarify"
    r"|clean|tidy|organize|arrange|order|sort|sequence|align|justify|center|indent"
    r"|highlight|underline|italicize|bold|capitalize|lowercase|camelize|snake|kebab"
    r"|slugify|escape|unescape|validate|sanitize|escape|guard|protect|shield|defend"
    r"|insure|ensure|assure|verify|confirm|double|check|recheck|review|audit|inspect"
    r"|watch|observe|monitor|supervise|oversee|manage|administer|govern|rule|reign"
    r"|control|regulate|adjust|tune|calibrate|configure|customize|personalize"
    r"|tailor|adapt|adopt|embrace|accept|include|incorporate|integrate|embed|insert"
    r"|inject|graft|splice|weave|blend|mix|stir|combine|fuse|weld|solder|join"
    r"|fasten|buckle|clamp|grip|grasp|clench|clutch|hold|carry|lift|raise|lower"
    r"|drop|fall|rise|climb|ascend|descend|dive|plunge|leap|jump|hop|skip|bounce"
    r"|bound|spring|vault|hurdle|clear|cross|traverse|navigate|steer|pilot|sail"
    r"|row|paddle|canoe|kayak|raft|float|drift|swim|sink|drown|submerge|emerge"
    r"|surface|appear|vanish|disappear|hide|show|display|present|exhibit|demonstrate"
    r"|reveal|expose|uncover|discover|find|locate|detect|sense|perceive|notice"
    r"|observe|watch|monitor|track|trace|follow|pursue|chase|hunt|seek|search"
    r"|look|peek|glance|glimpse|view|see|witness|experience|undergo|endure|survive"
    r"|enjoy|appreciate|savor|relish|delight|love|adore|cherish|treasure|value"
    r"|prize|honor|respect|admire|praise|applaud|celebrate|congratulate|toast"
    r"|cheer|root|support|back|endorse|approve|recommend|suggest|advise|counsel"
    r"|guide|lead|direct|steer|navigate|pilot|captain|command|order|instruct"
    r"|teach|train|coach|mentor|tutor|educate|inform|enlighten|illuminate|clarify"
    r"|explain|interpret|translate|convert|transform|change|alter|modify|adjust"
    r"|tune|calibrate|fine|perfect|refine|hone|sharpen|dull|blunt|soften|harden"
    r"|strengthen|weaken|disable|enable|activate|deactivate|trigger|fire|launch"
    r"|initiate|begin|start|commence|embark|engage|involve|include|contain"
    r"|comprise|consist|constitute|compose|form|shape|mold|model|sculpt|carve"
    r"|etch|engrave|inscribe|print|stamp|mark|label|tag|name|call|title|entitle"
    r"|describe|depict|portray|represent|symbolize|signify|mean|imply|suggest"
    r"|hint|indicate|signal|flag|note|remark|comment|discuss|talk|converse|chat"
    r"|dialogue|debate|argue|dispute|contend|quarrel|fight|battle|combat|clash"
    r"|conflict|oppose|resist|defy|rebel|revolt|protest|object|dissent|disagree"
    r"|differ|vary|shift|evolve|develop|grow|mature|age|ripen|mellow|season"
    r"|flavor|spice|salt|pepper|dress|garnish|decorate|ornament|embellish|adorn"
    r"|beautify|prettify|groom|primp|clothe|garb|attire|outfit|equip|arm|furnish"
    r"|supply|provide|offer|give|donate|gift|present|bestow|grant|award|reward"
    r"|compensate|pay|spend|buy|purchase|acquire|obtain|get|receive|collect"
    r"|gather|accumulate|amass|hoard|stockpile|store|stock|inventory|catalog"
    r"|index|list|enumerate|itemize|count|tally|total|sum|add|subtract|minus"
    r"|deduct|reduce|decrease|diminish|lessen|lower|dim|fade|darken|lighten"
    r"|brighten|glow|shine|polish|wipe|scrub|clean|wash|rinse|dry|iron|press"
    r"|fold|unfold|stretch|flex|bend|twist|turn|rotate|spin|revolve|orbit|circle"
    r"|cycle|loop|repeat|iterate|recur|revisit|return|come|go|leave|depart|exit"
    r"|quit|cease|halt|stop|end|finish|conclude|complete|close|shut|seal|lock"
    r"|unlock|open|start|launch|restart|reboot|reset|initialize|boot|load|import"
    r"|export|save|write|read|scan|parse|analyze|process|execute|run|invoke"
    r"|trigger|emit|broadcast|publish|post|share|send|receive|accept|deliver"
    r"|distribute|allocate|assign|delegate|dispatch|forward|relay|transmit"
    r"|cast|stream|mirror|reflect|echo|copy|paste|clone|fork|branch|merge|join"
    r"|split|divide|separate|part|slice|cut|carve|chop|dice|mince|grate|shred"
    r"|crush|grind|pulverize|powder|mill|beat|whisk|stir|blend|mix|knead|bake"
    r"|roast|grill|fry|boil|simmer|steam|poach|brew|pour|serve|plate|garnish"
    r"|taste|smell|touch|feel|see|hear|listen|speak|say|tell|talk|discuss|debate"
    r")\b", re.I)
# generic sentence-2 boilerplate shipped across many servers in the 2026-12-02
# batch3 run (78 rows shared one of these two)
DESC_GENERIC_SENT2 = (
    "querying this dataset via the gateway ask tools",
    "querying the dataset with grounded citations",
    "querying this dataset with grounded citations",
    "querying the dataset via the gateway ask tools",
)
# mid-word truncation: a 1-3 letter lowercase fragment right before " through"
DESC_TRUNCATION_RE = re.compile(r"(?:^|[\s,])(?:[a-z]{1,3}|par) through the ", re.I)


def check_description(desc, name, defects, where):
    base = name_base(name)
    opener = f"{base} MCP Server enables AI assistants to "
    if not desc.startswith(opener):
        defect(defects, "desc-opener",
               f"{where}: Description does not open with {sanitize(opener)!r}")
    if not desc.rstrip().endswith(DESC_TAIL):
        defect(defects, "desc-tail",
               f"{where}: Description does not end with {DESC_TAIL!r}")
    if len(desc) > 450:
        defect(defects, "desc-length",
               f"{where}: Description is {len(desc)} chars (> 450)")
    # sentence count: split on '. ' boundaries of the three template sentences
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", desc.strip()) if s]
    if len(sentences) != 3:
        defect(defects, "desc-sentences",
               f"{where}: Description has {len(sentences)} sentences (expected 3)")
    low = desc.lower()
    for ph in DESC_PLACEHOLDERS:
        if ph in low:
            defect(defects, "desc-placeholder",
                   f"{where}: placeholder boilerplate {sanitize(ph)!r} in Description")
    check_desc_grammar(desc, defects, where)
    check_desc_probe_leak(desc, defects, where)



# Trap 33 noun/blurb openers: an English verb never has these shapes. Live
# defect set from the 2026-12-02 batch3 run. A small verb-allow list rescues
# legitimate hyphenated verbs (bulk-create, self-host) and verb-looking nouns
# are NOT listed here unless they appeared as real defects.
NOUN_START_RE = re.compile(
    r"^(?:japanese|germany|nasa|cornell|keyless|endoflife\.date|meta-aggregator"
    r"|registered|digimon|stats|data|database|aggregator"
    r"|api|webhook|dataset|records?|entries?|images?|videos?|photos?"
    r"|articles?|papers?|documents?|files?|notes?|tasks?|projects?"
    r"|tickets?|customers?|users?|accounts?|payments?|invoices?"
    r"|products?|stocks?|crypto|tokens?|wallets?|chains?|protocols?"
    r"|networks?|nodes?|servers?|endpoints?|tools?|agents?|workflows?"
    r"|pipelines?|jobs?|queues?|chats?|workspaces?|calendars?|events?"
    r"|meetings?|bookings?|locations?|regions?|countries?|cities?"
    r"|climate|food|recipes?|cocktails?|drinks?|restaurants?|commerce"
    r"|advertising|marketing|seo|analytics|metrics?|statistics|census"
    r"|elections?"
    r"|[a-z]+-(?:aggregator|archive|database|marketplace|directory"
    r"|catalog|library|collection|repository|dataset|registry))\b")
# NOTE: deliberately NOT listed (dual-use words that are common verbs in
# catalogue-style descriptions — store, research, shop, archive, index,
# catalog, place, order, count, list, rate, rank, label, tag, text, call,
# dial, sign, book, survey, poll, vote, price, quote, message, email,
# contact, address, purchase, trade, swap, bridge, monitor, alert, trace,
# mask, reference, weather, travel, directory, marketplace, library,
# collection, repository, feed, channel, finance, science, education, legal,
# health, news, sports). Flagging them caused false positives on 20+ clean
# rows in the 2026-12-02 regression (Ace Memory "to store…", AdKit/Adology
# "to research…", Ansvar laws "to research…").
# legitimate hyphenated verbs rescued from the noun-compound pattern
VERB_COMPOUND_ALLOW = re.compile(
    r"^(?:bulk[- ](?:create|manage|update|delete|send)|self[- ]host"
    r"|fine[- ]tune|pattern[- ]match|fact[- ]check|cross[- ](?:reference|check)"
    r"|zero[- ]code|no[- ]code|low[- ]code)\b", re.I)

def check_desc_grammar(desc, defects, where):
    """Trap 33 (2026-12-02, user rule — 132/380 broken descriptions in the
    batch3 run). Mechanical grammar/shape checks on the 3-sentence template:

    1. sentence-1 verb slot: after 'enables AI assistants to ' the next word
       must be a VERB. Dataset blurbs, noun lists, possessives
       ('germany's official statistics'), and mangled-case tokens (nASA,
       cornell Lab) fail here.
    2. no generic sentence-2 boilerplate (phrases shipped across many servers).
    3. no mid-word truncation before ' through'.
    4. no doubled consecutive words.
    5. no spacing errors: double spaces, space before comma/period, missing
       space after comma between letters.
    """
    # --- 1. verb slot ---
    m = re.match(r"^.+? enables AI assistants to (.+?)(?: programmatically)? through the ",
                 desc)
    if m:
        slot = m.group(1)
        toks = slot.split()
        first = toks[0].strip(",") if toks else ""
        if first:
            # mangled casing: lowercase first letter with an internal capital
            # (nASA, deepL, defiLlama, cornell Lab is caught as non-verb too)
            if re.match(r"^[a-z].*[A-Z]", first):
                defect(defects, "desc-casing",
                       f"{where}: sentence-1 verb slot starts with mangled-case token "
                       f"{sanitize(first)!r} — proper nouns use vendor-page casing "
                       f"(NASA, DeepL, Cornell Lab) (trap 33)")
            elif first[0].islower() and NOUN_START_RE.match(first) \
                    and not VERB_COMPOUND_ALLOW.match(first) \
                    and first.lower() not in DUAL_NOUN_VERB_ALLOW:
                defect(defects, "desc-nonverb",
                       f"{where}: sentence-1 verb slot starts with a noun/blurb "
                       f"{sanitize(first)!r} — the slot must state the FUNCTION as a "
                       f"verb phrase ('to query confirmed exoplanets from the NASA "
                       f"Exoplanet Archive…'), never a dataset blurb/noun list "
                       f"(trap 33)")
            # possessive start ('germany's official statistics')
            if re.search(r"['’]s\b", first):
                defect(defects, "desc-possessive",
                       f"{where}: sentence-1 verb slot starts with a possessive "
                       f"{sanitize(first)!r} — rewrite as a verb phrase (trap 33)")
            # noun-list: a comma list whose FIRST token is a definite NOUN
            # (NOUN_START_RE) or mangled-case token — "Word, lowercase-descriptor"
            # blurbs. A verb + comma list ("negotiate, pay, and trade" — 2026-12-02
            # Focxle false positive) is correct catalogue style, never flagged.
            if re.match(r"^\S+,\s+[a-z]", slot) and (
                    NOUN_START_RE.match(first) or re.match(r"^[a-z].*[A-Z]", first)):
                defect(defects, "desc-nounlist",
                       f"{where}: sentence-1 verb slot is a product/dataset blurb "
                       f"(noun + comma list) — rewrite as the server's function "
                       f"(trap 33)")
    # --- 2. generic sentence-2 boilerplate ---
    low_desc = desc.lower()
    for ph in DESC_GENERIC_SENT2:
        if ph in low_desc:
            defect(defects, "desc-generic-sent2",
                   f"{where}: generic sentence-2 boilerplate {sanitize(ph)!r} — "
                   f"line 2 must be written PER SERVER from that server's tool "
                   f"evidence, never shared across servers (trap 33)")
            break
    # --- 3. mid-word truncation before 'through' ---
    # 2026-12-06 FP fix (1.18.1): the regex fires on ANY "…API/par/xyz through
    # the …" mid-sentence — a true truncation ENDS the description there. Only
    # flag when no complete sentence follows the match (within 40 chars of end).
    tm = None
    for _m in DESC_TRUNCATION_RE.finditer(desc):
        if len(desc) - _m.end() < 40:
            tm = _m
    if tm:
        ctx = desc[max(0, tm.start() - 30):tm.end() + 20]
        defect(defects, "desc-truncated",
               f"{where}: description truncated mid-word before 'through' "
               f"(…{sanitize(ctx)}…) — the dataset blurb was cut off; write the "
               f"full function (trap 33)")
    # --- 4. doubled consecutive words (brand-whitelisted; trap 42 also scans) ---
    dm = re.search(r"\b(\w{3,})\s+\1\b", desc, re.I)
    if dm and dm.group(1).lower() not in DOUBLED_BRAND_WHITELIST:
        defect(defects, "desc-doubled",
               f"{where}: doubled word {sanitize(dm.group(0))!r} (trap 33)")
    # --- 6. banned marketing/verb words (whole-word; brand/proper-noun exempt) ---
    # Marketing "great/super/powerful" is a LOWERCASE standalone adjective. A
    # capitalized token is a proper noun (Great Britain, Great Firewall, Great
    # Question) and is never a marketing violation.
    for bm in BANNED_WORD_RE.finditer(desc):
        tok = bm.group(0)
        if tok[0].isupper():
            continue  # proper noun — exempt
        if tok.lower() in BANNED_WORD_BRAND_EXEMPT:
            continue
        defect(defects, "desc-banned-word",
               f"{where}: banned marketing/verb word {sanitize(tok)!r} — "
               f"use a functional term ('helps'→'assists'); brand/proper-noun "
               f"names exempt (trap 33)")
        break
    # --- 5. spacing errors ---
    if re.search(r"  +", desc):
        defect(defects, "desc-spacing",
               f"{where}: double/multiple spaces in description (trap 33)")
    # space before punctuation — EXCEPT dot-brand names ("the .prompts platform"):
    # a period followed by a letter is part of a brand/domain token, never a
    # spacing defect (2026-12-02 live false positive).
    sm = re.search(r"\s+([,;:]|\.(?!\w))", desc)
    if sm:
        defect(defects, "desc-spacing",
               f"{where}: space before punctuation in description (trap 33)")
    if re.search(r"[a-z],[a-z]", desc):
        defect(defects, "desc-spacing",
               f"{where}: missing space after comma in description (trap 33)")


def check_desc_probe_leak(desc, defects, where):
    """Trap 25: probe/status facts never belong in a Description.

    HTTP codes, DNS/probe outcomes and enumeration-failure phrases belong in
    endpoint_status only. Whitelists product names that legitimately contain
    digits before matching.
    """
    scrubbed = desc
    for w in DESC_PROBE_WHITELIST:
        scrubbed = scrubbed.replace(w, "X")
    m = DESC_PROBE_LEAK_RE.search(scrubbed)
    if m:
        defect(defects, "desc-probe-leak",
               f"{where}: probe/status fact {sanitize(m.group(0))!r} in Description "
               f"— belongs in endpoint_status only (trap 25)")


def check_description_na(desc, defects, where):
    """Description guards when the Name is NA (unresolvable).

    The fixed "{Base} MCP Server enables…" opener cannot be derived from an NA
    name, so the opener guard is skipped. Tail, length, sentence-count,
    placeholder and probe-leak guards still apply — an NA name never excuses a
    placeholder, a malformed description, or probe/status leakage.
    """
    if not desc.rstrip().endswith(DESC_TAIL):
        defect(defects, "desc-tail",
               f"{where}: Description does not end with {DESC_TAIL!r}")
    if len(desc) > 450:
        defect(defects, "desc-length",
               f"{where}: Description is {len(desc)} chars (> 450)")
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", desc.strip()) if s]
    if len(sentences) != 3:
        defect(defects, "desc-sentences",
               f"{where}: Description has {len(sentences)} sentences (expected 3)")
    low = desc.lower()
    for ph in DESC_PLACEHOLDERS:
        if ph in low:
            defect(defects, "desc-placeholder",
                   f"{where}: placeholder boilerplate {sanitize(ph)!r} in Description")
    check_desc_probe_leak(desc, defects, where)


# ---------------------------------------------------------------- checks


def validate_per_server(path):
    defects = []
    warnings = []
    try:
        rows = read_csv(path)
    except UnsafeInput as e:
        defect(defects, "security", str(e))
        return defects, warnings, None
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        defect(defects, "io", f"{sanitize(path)}: cannot parse CSV ({e})")
        return defects, warnings, None
    if not rows:
        defect(defects, "empty", f"{sanitize(path)}: file is empty")
        return defects, warnings, None

    header = rows[0]
    if header != PER_SERVER_HEADER:
        defect(defects, "header",
               f"{sanitize(path)}: header {[sanitize(h) for h in header]} "
               f"!= expected {PER_SERVER_HEADER}")
        return defects, warnings, None

    schema_name, schema = detect_schema(rows)
    if schema is None:
        defect(defects, "row-count",
               f"{sanitize(path)}: {len(rows) - 1} data rows — neither v1 (24 rows/7 categories) nor v2 legacy (43)")
        return defects, warnings, None

    data = rows[1:]
    expected = expected_pairs(schema)
    actual = [(r[0], r[1]) for r in data if len(r) >= 2]

    # row set + order
    if actual != expected:
        exp_set, act_set = set(expected), set(actual)
        for p in expected:
            if p not in act_set:
                defect(defects, "row-missing",
                       f"{sanitize(path)}: missing row {p[0]}/{p[1]}")
        for p in actual:
            if p not in exp_set:
                defect(defects, "row-extra",
                       f"{sanitize(path)}: unexpected row {sanitize(p[0])}/{sanitize(p[1])}")
        if exp_set == act_set:
            defect(defects, "row-order",
                   f"{sanitize(path)}: all rows present but order differs from schema")

    by_attr = {}
    for r in data:
        if len(r) < 5:
            defect(defects, "col-count",
                   f"{sanitize(path)}: row {[sanitize(c) for c in r[:2]]} "
                   f"has {len(r)} columns (< 5)")
            continue
        by_attr[(r[0], r[1])] = r

    def get(cat, attr):
        return by_attr.get((cat, attr), [None, None, "", "", ""])

    # --- Name suffix
    name_row = get("Server Info", "Name")
    name = name_row[2].strip()
    name_is_na = name in ALLOWED_STATUS  # NA / BLANK etc. = honest status, not a name
    if name and not name_is_na:
        # Embedded-MCP exception: MCP inside a word with no trailing " MCP"
        # (e.g. "MockMCP", "0nMCP", "Model Context Protocol") — documented exception
        # class in the research skill, matched as a pattern, not a fixed list.
        embedded_mcp = ("MCP" in name) and not name.endswith(" MCP")
        exc = any(e in name for e in NAME_SUFFIX_EXCEPTIONS) or embedded_mcp
        if not exc and not name.endswith(" MCP"):
            defect(defects, "name-suffix",
                   f"{sanitize(path)}: Name {sanitize(name)!r} does not end with ' MCP'")
        if re.search(r"\s+MCP\s+MCP$", name):
            defect(defects, "name-suffix",
                   f"{sanitize(path)}: Name {sanitize(name)!r} has doubled ' MCP' suffix")
        if name.endswith(" Server"):
            defect(defects, "name-suffix",
                   f"{sanitize(path)}: Name {sanitize(name)!r} retains dropped word 'Server'")
        if UNOFFICIAL_RE.search(name):
            defect(defects, "unofficial-marker",
                   f"{sanitize(path)}: Name {sanitize(name)!r} contains '(Unofficial)' — "
                   f"a distribution signal, not a name token; drop it from the name and "
                   f"mark Distribution Type: Community = Yes (trap 37)")
    elif name_is_na:
        # NA-with-reason is honest labeling (false-positive exclusion); the reason
        # itself is verified by the status-vocabulary / NA-reason check below.
        pass
    else:
        defect(defects, "name-empty", f"{sanitize(path)}: Name row is empty")

    # --- Description guards
    desc_row = get("Server Info", "Description")
    desc = desc_row[2]
    if desc.strip():
        if name_is_na:
            # Name unresolvable -> the fixed "{Base} MCP Server enables…" opener
            # cannot be derived from a name; only the tail / placeholder / length
            # guards apply, never the opener-from-name guard.
            check_description_na(desc, defects, sanitize(path))
        else:
            check_description(desc, name, defects, sanitize(path))
    else:
        defect(defects, "desc-empty", f"{sanitize(path)}: Description row is empty")

    # --- Status vocabulary + NA reasons
    for (cat, attr), r in by_attr.items():
        status = r[2].strip()
        evidence = r[3].strip()
        if attr in FREE_TEXT_ATTRS:
            pass  # free text allowed
        elif status == "BLANK":
            if attr not in ("Handshake name", "Handshake title"):
                defect(defects, "status-vocab",
                       f"{sanitize(path)}: BLANK not allowed on {sanitize(cat)}/{sanitize(attr)}")
        elif status not in ALLOWED_STATUS:
            defect(defects, "status-vocab",
                   f"{sanitize(path)}: {sanitize(cat)}/{sanitize(attr)} has "
                   f"non-standard status {sanitize(status)!r}")
        if status == "NA" and not evidence:
            defect(defects, "na-reason",
                   f"{sanitize(path)}: {sanitize(cat)}/{sanitize(attr)} is NA with "
                   f"empty Evidence (reason required)")

    # --- Placeholder / user-input endpoint URL (trap 20)
    # Any report row whose endpoint URL still contains an unresolved {token}
    # template segment should never have been researched — Step-0 drop material.
    ep_row = get("Server Info", "Endpoint URL")
    ep_url = ep_row[2].split(" (")[0].split(" —")[0].strip()
    ph = PLACEHOLDER_RE.search(ep_url)
    if ph:
        defect(defects, "placeholder-endpoint",
               f"{sanitize(path)}: Endpoint URL {sanitize(ep_url)!r} contains unresolved "
               f"template token {ph.group(0)!r} — placeholder/user-input URLs are never "
               f"researched (dropped at Step 0, logged USER-INPUT-REQUIRED)")

    # --- Status convention on live-probed transport/TLS rows (trap 24)
    # render_batch.py joins ONLY 'Connection Pass – Yes' into the batch tls/transport
    # cells. A row whose Evidence cites a LIVE probe result (initialize/200/401/402/403,
    # probe TLSv1.3/TLSv1.2) but whose Status is plain 'Yes' silently degrades the
    # batch cell to 'NA — no successful handshake' / 'No confirmed remote transport'.
    LIVE_PROBE_MARKERS = ("initialize", "probe a", "probe b", "probe (", "live probe",
                          "http 200", "http 401", "http 402", "http 403",
                          "→ 200", "→ 401", "→ 402", "→ 403",
                          "ssl connection using", "tlsv1.3", "tlsv1.2",
                          "mcpsessionid", "mcp-session-id")
    for cat, attr in (("Data Protection", "TLS 1.3"), ("Data Protection", "TLS 1.2"),
                      ("Transport Protocol", "HTTP/SSE"), ("Transport Protocol", "StreamableHttp")):
        r = get(cat, attr)
        status, evidence = r[2].strip(), r[3].strip().lower()
        if status == "Yes" and any(m in evidence for m in LIVE_PROBE_MARKERS):
            defect(defects, "status-convention",
                   f"{sanitize(path)}: {sanitize(cat)}/{sanitize(attr)} is plain 'Yes' with live-probe "
                   f"evidence — must be 'Connection Pass – Yes' (plain Yes degrades the batch "
                   f"tls/transport derivation)")

    # --- Mutual exclusions
    def yes_count(cat, attrs):
        return sum(1 for a in attrs if get(cat, a)[2].strip() == "Yes")

    def mutual(cat, attrs, label):
        y = yes_count(cat, attrs)
        na = sum(1 for a in attrs
                 if get(cat, a)[2].strip() in ("NA", "Connection Failed, marked based on source: Yes"))
        if y > 1:
            defect(defects, "mutual-exclusion",
                   f"{sanitize(path)}: {label} has {y} Yes rows (mutually exclusive)")
        elif y == 0 and na < len(attrs):
            defect(defects, "mutual-exclusion",
                   f"{sanitize(path)}: {label} has no Yes row and not all rows NA/source-labeled")

    mutual("Distribution Type", ["Official", "Community"], "Distribution Type")
    mutual("Pricing", ["Free", "Paid"], "Pricing")
    if schema_name == "v2":
        to_attrs = next(attrs for c, attrs in SCHEMA_V2 if c == "Tools Operations")
        to = yes_count("Tools Operations", to_attrs)
        if to > 1:
            defect(defects, "mutual-exclusion",
                   f"{sanitize(path)}: Tools Operations has {to} Yes rows (highest level only)")

        # --- Authentication co-occurrence (PAT->Bearer, OAuth->Bearer)
        def auth(attr):
            return get("Authentication", attr)[2].strip() == "Yes"
        oauth = (auth("OAuth 2.1 - Authorization Code Flow")
                 or auth("OAuth 2.1 - Client Credentials Flow"))
        bearer = auth("Bearer Token")
        pat = auth("Personal Access Token")
        if pat and not bearer:
            defect(defects, "auth-cooccurrence",
                   f"{sanitize(path)}: Personal Access Token Yes but Bearer Token No "
                   f"(PAT implies Bearer)")
        if oauth and not bearer:
            defect(defects, "auth-cooccurrence",
                   f"{sanitize(path)}: OAuth 2.1 flow Yes but Bearer Token No "
                   f"(OAuth implies Bearer)")
        # STDIO -> OAuth always No
        stdio = get("Transport Protocol", "STDIO")[2].strip() == "Yes"
        if stdio and oauth:
            defect(defects, "auth-cooccurrence",
                   f"{sanitize(path)}: STDIO Yes but OAuth flow Yes (STDIO cannot OAuth)")

    return defects, warnings, schema_name


# ---------------------------------------------------------------- batch


def slug_from_endpoint(url):
    s = re.sub(r"^https?://", "", url.strip())
    s = re.sub(r"^www\.", "", s)  # researcher drops leading www.
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s


def validate_batch(batch_path, directory):
    defects = []
    notes = []
    warnings = []
    row_order_positions = []   # trap 31: (row_index, input_order_pos, endpoint)
    row_order_untracked = 0    # rows not covered by the order source (skipped)
    name_to_eps = {}           # trap 40: normalized name -> set of endpoint urls
    host_paths = {}            # trap 44: host -> [(row_index, path, query, raw url)]
    host_dists = {}            # trap 45: host -> [distribution value per row]
    data_row_count = 0         # A3: total non-header rows seen
    paired_rows = 0            # A3: rows with a paired per-server CSV
    try:
        rows = read_csv(batch_path)
    except UnsafeInput as e:
        defect(defects, "security", str(e))
        return defects, notes, warnings
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        defect(defects, "io", f"{sanitize(batch_path)}: cannot parse CSV ({e})")
        return defects, notes, warnings
    if not rows:
        defect(defects, "empty", f"{sanitize(batch_path)}: file is empty")
        return defects, notes, warnings
    # Batch header is version-dependent, auto-detected like the per-server schema:
    # v1 = the current 13-column batch (endpoint_status first, deployment included)
    # produced by the 24-row/7-category researcher; v2 = the legacy 43-row-era
    # header, readable for old batches only.
    # A single hard-coded header made the validator reject every valid v1 batch —
    # the format-stability bug (both schemas are documented, frozen contracts).
    # FROZEN CONTRACT CHECKS (2026-12-01, user rule — format drift is a defect):
    # 1. endpoint_status must be the FIRST column of any batch;
    # 2. forbidden auth-gated columns must never appear (the 2026-11-30 wave-A run
    #    shipped capabilities/tools_operations/authentication_detail — never requested).
    # These run on EVERY header, recognized or not — a drifted format must be named,
    # not just generically rejected.
    hdr = rows[0]
    is_clean = hdr == BATCH_HEADER_CLEAN
    if hdr and hdr[0] != "endpoint_status" and not is_clean:
        defect(defects, "batch-header",
               f"{sanitize(batch_path)}: endpoint_status is NOT the first column "
               f"(found {sanitize(hdr[0])!r} first) — the frozen contract requires "
               f"endpoint_status first")
    # 2026-12-03 (4B output contract): the batch is frozen at 13 columns — any
    # agent-invented tool/resource/authentication attribute column is a defect.
    forbidden = [h for h in hdr if h.lower() in (
        "capabilities", "tools_operations", "authentication_detail",
        "tools", "resources", "prompts", "authentication", "auth", "scopes",
        "read", "write", "delete", "sampling", "detailed_info")]
    if forbidden:
        defect(defects, "batch-header",
               f"{sanitize(batch_path)}: forbidden auth-gated/attribute column(s) present: "
               f"{', '.join(forbidden)} — the batch contract is frozen at 13 columns; "
               f"tool/resource/auth attributes belong to mcp-tool, never this CSV")
    batch_header = rows[0] if rows[0] in (BATCH_HEADER_V1, BATCH_HEADER_V2,
                                          BATCH_HEADER_CLEAN) else None
    if batch_header is None:
        defect(defects, "batch-header",
               f"{sanitize(batch_path)}: header {[sanitize(h) for h in rows[0]]} "
               f"!= the frozen 13-column batch header (endpoint_status first) "
               f"nor the legacy v2 header nor the 11-column clean header")
        return defects, notes, warnings
    is_v2 = batch_header is BATCH_HEADER_V2
    if is_v2 and BATCH_HEADER_V2[:len(BATCH_HEADER_V1)] != BATCH_HEADER_V1[:len(BATCH_HEADER_V2)]:
        # unreachable guard kept for safety: v2 must extend v1's column order
        defect(defects, "batch-header", "internal: v2 batch header is not a v1 extension")
        return defects, notes, warnings

    # Path containment root: per-server lookups must stay inside this dir.
    root = os.path.realpath(directory)

    # Split-report awareness (2026-12-01, user rule — active/dead split at render):
    # basicinfo_dead_*.csv is the SEPARATE not-active report. Its confirmed-DEAD
    # rows are blank by design (trap 26); its TEMPORARILY DOWN / RECOVERED rows
    # were deliberately NOT researched (user: "whichever is dead I asked to not
    # research") — their attribute blanks are not trap-27/28/29 defects. In the
    # MAIN report the reverse holds: any DEAD / TEMPORARILY DOWN / TRANSIENT-DOWN
    # row found there is misplaced (it belongs in the split) — trap 30.
    is_dead_report = "_dead_" in os.path.basename(batch_path) or \
        os.path.basename(batch_path).startswith("basicinfo_dead") or \
        re.match(r"basicinfo_\w*_dead\.csv$", os.path.basename(batch_path)) is not None
    # (covers basicinfo_dead_*, *_dead_*, and the campaign master register
    # basicinfo_master_dead.csv — "master_dead.csv" has no trailing underscore
    # after "dead", which the plain substring checks missed, so every DEAD row
    # in the master dead register falsely fired trap 30 split-misplaced)

    # Trap 31 (batch-order, 2026-12-01 user rule): batch rows must follow the
    # user's INPUT order, never alphabetical — the user tracks rows against a
    # spreadsheet. Order source = .intake_order.json (hidden internal file,
    # 2026-12-02 user rule: no visible cleaned CSV in the user's folder; legacy
    # cleaned_endpoints.csv still read for old run dirs) in the run dir. Checked
    # ONLY when the order source exists and covers the batch's rows; a batch
    # validated outside its run dir (no order source) is skipped — order cannot
    # be verified without the source, and a false alphabetical alarm on a
    # correctly-ordered file is worse than the check not running (live case: the
    # 2026-12-01 packaged reports were validated from the deliverables folder,
    # which has no order source).
    order_source = []
    for src_path in (os.path.join(directory, ".intake_order.json"),
                     os.path.join(directory, "cleaned_endpoints.csv")):
        if not (os.path.isfile(src_path) and not os.path.islink(src_path)):
            continue
        try:
            if src_path.endswith(".json"):
                for pos, entry in enumerate(json.load(open(src_path))):
                    raw = entry.get("endpoint_url", "")
                    for v in (raw, entry.get("normalized_url", ""),
                              raw + "/" if not raw.endswith("/") else raw.rstrip("/")):
                        if v:
                            order_source.append((v, pos))
            else:
                ce_rows = read_csv(src_path)
                # spelling-tolerant position index: raw URL, normalized URL col,
                # trailing-slash variants — mirrors render_batch.resolve_order
                for pos, cr in enumerate(ce_rows[1:]):
                    if len(cr) < 3:
                        continue
                    for s in [c for c in (cr[2], cr[3] if len(cr) > 3 else None) if c]:
                        for v in (s, s + "/" if not s.endswith("/") else s.rstrip("/")):
                            order_source.append((v, pos))
            break  # first existing source wins (.intake_order.json preferred)
        except (UnsafeInput, OSError, UnicodeDecodeError, csv.Error,
                json.JSONDecodeError, ValueError):
            order_source = []
    order_pos = {}
    for v, pos in order_source:
        order_pos.setdefault(v, pos)

    # Per-server pairing: index the directory's per-server CSVs by the Endpoint URL
    # row they actually contain (spelling-tolerant), NOT by a filename guess derived
    # from the batch URL. The researcher names files by NAME slug (afd-institute-mcp.csv)
    # or product slug — a URL-derived slug (mcp-afdinstitute-com-api-mcp.csv) never
    # matches, every pairing silently failed, and ALL batch re-derivation was skipped
    # as "standalone rows" (2026-12-01 live run: 43/43 rows skipped, 0 validated).
    index = {}
    for fname in sorted(os.listdir(directory)) + sorted(
            (os.path.join("per_server", f) for f in
             os.listdir(os.path.join(directory, "per_server")))
            if os.path.isdir(os.path.join(directory, "per_server")) else []):
        if (not fname.endswith(".csv") or fname in ARTIFACT_FILES
                or fname.startswith(("basicinfo_", "mcp_attributes_", "combined_"))):
            continue
        fpath = os.path.join(directory, fname)
        if not os.path.isfile(fpath) or os.path.islink(fpath):
            continue
        try:
            ps_rows = read_csv(fpath)
        except (UnsafeInput, OSError, UnicodeDecodeError, csv.Error):
            continue
        if not ps_rows or ps_rows[0] != PER_SERVER_HEADER:
            continue
        for x in ps_rows[1:]:
            if len(x) >= 3 and x[1] == "Endpoint URL":
                ep = x[2].split(" (")[0].split(" —")[0].strip()
                for s in (ep, ep.rstrip("/"), ep + "/"):
                    index.setdefault(s, fpath)
                break

    for i, r in enumerate(rows[1:], start=2):
        if len(r) != len(batch_header):
            defect(defects, "batch-cols",
                   f"{sanitize(batch_path)} row {i}: {len(r)} columns (!= {len(batch_header)})")
            continue
        data_row_count += 1
        rec = dict(zip(batch_header, r))
        ep_key = rec["endpoint_url"].split(" (")[0].split(" —")[0].strip()

        # ---- traps 26/27/28: row-level contract checks (independent of pairing) ----
        # CLEAN reports (11-col shareable) have NO endpoint_status column — every
        # status trap is skipped for them; only pairing/derivation checks run.
        status = rec.get("endpoint_status", "").strip() if not is_clean else ""
        is_dead = status.upper().startswith("DEAD")
        is_transient = status.upper().startswith("TRANSIENT-DOWN") or \
            status.upper().startswith("TEMPORARILY DOWN")
        is_recovered = status.upper().startswith("RECOVERED")
        # trap 30 (2026-12-01 user rule): TEMPORARILY DOWN ≠ DEAD — a
        # gateway-alive 5xx state (502/503/504/522/523/530/1042, Render cold
        # start, Railway "Application failed to respond") is not provably
        # permanent, and such rows live in the SPLIT (dead) report where they
        # are identified separately from DEAD. In the MAIN report, any DEAD /
        # TRANSIENT-DOWN / TEMPORARILY DOWN row is misplaced (it belongs in the
        # split) — that misplacement is the defect. Live case:
        # a2a-artifact-handoff.onrender.com was DEAD-mislabeled from a Render
        # cold start and answered a full initialize on recheck.
        if is_transient and is_dead:
            is_dead = False  # defensive: TRANSIENT-DOWN never enters the blank regime
        # basicinfo_merged_* is the MASTER archive (pre-split, all rows — active
        # and dead together by design): split-misplacement does not apply to it.
        is_merged = "merged" in os.path.basename(batch_path)
        if not is_clean and not is_merged and not is_dead_report and (is_dead or is_transient):
            defect(defects, "split-misplaced",
                   f"row {i} ({sanitize(rec.get('input_name') or ep_key)}): status "
                   f"{sanitize(status)!r} belongs in the SEPARATE dead/not-active "
                   f"report (basicinfo_dead_*.csv), not the main basicinfo report — "
                   f"the main report carries only active rows (trap 30)")
        if not is_clean and not is_merged and is_dead_report and not (is_dead or is_transient or is_recovered):
            defect(defects, "split-misplaced",
                   f"row {i} ({sanitize(rec.get('input_name') or ep_key)}): ACTIVE "
                   f"status {sanitize(status)!r} does not belong in the dead/not-active "
                   f"report — move the row to the main basicinfo report (trap 30)")
        if is_dead:
            # trap 26: a completely-dead endpoint carries NO attribute values
            filled = [c for c in BATCH_ATTR_COLS
                      if c in rec and rec[c].strip()]
            if filled:
                defect(defects, "dead-attrs",
                       f"row {i} ({sanitize(rec.get('input_name') or ep_key)}): DEAD row "
                       f"carries attribute values ({', '.join(filled)}) — dead endpoints "
                       f"write only endpoint_status + input_name + endpoint_url (trap 26)")
        elif is_dead_report and (is_transient or is_recovered):
            # TEMPORARILY DOWN / RECOVERED rows in the split report were
            # deliberately NOT researched (user rule: dead ⇒ no research). Blank
            # attributes there are by design — traps 27/28/29 do not apply.
            # If they DO carry attributes (researched before going down), the
            # dead-attrs-style check does not apply either — attributes are kept.
            pass
        else:
            # trap 32: no special characters in name/description (2026-12-01 user
            # rule): accented letters must be folded to their plain base letter
            # (ã→a, ç→c, á→a) and typographic dashes to a plain hyphen — even when
            # the vendor's own app text uses them (live case: "Aclimação MCP" /
            # "São Paulo" shipped in batch 4). input_name is exempt (byte-match
            # the user's input). Applies to every header variant that has these
            # columns, including CLEAN and dead reports.
            for col in ("name", "description"):
                if col in rec:
                    val = rec[col] or ""
                    special = NON_ASCII_RE.findall(val)
                    if special:
                        defect(defects, "special-chars",
                               f"row {i} ({sanitize(rec.get('input_name') or ep_key)}): "
                               f"{col} contains special character(s) {sorted(set(special))} "
                               f"— ASCII-fold to the plain base letter (ã→a, ç→c, —→-) "
                               f"(trap 32)")
            # trap 34 (2026-12-02 user rule): forbidden special characters in
            # name/description — parentheses are the ONLY allowed special
            # characters (rewrites: "EDGAR:" → "EDGAR", ad_reader → "ad reader",
            # "Agents & Swarms" → "Agents and Swarms"). Applies to name +
            # description on every report variant.
            for col in ("name", "description"):
                if col in rec:
                    val = rec[col] or ""
                    bad = sorted(set(FORBIDDEN_CHAR_RE.findall(val)))
                    if bad:
                        defect(defects, "forbidden-chars",
                               f"row {i} ({sanitize(rec.get('input_name') or ep_key)}): "
                               f"{col} contains forbidden special character(s) {bad} — "
                               f"parentheses are the only allowed specials; rewrite "
                               f"tool names with spaces (ad_reader → 'ad reader'), "
                               f"drop colons/@/& (trap 34)")
            # trap 35 (2026-12-02 user rule): sensitive phrases never appear in a
            # description — reword functionally without the sensitive wording.
            if "description" in rec:
                dlow = (rec["description"] or "").lower()
                for ph in SENSITIVE_PHRASES:
                    if ph in dlow:
                        defect(defects, "sensitive-phrase",
                               f"row {i} ({sanitize(rec.get('input_name') or ep_key)}): "
                               f"description contains the sensitive phrase "
                               f"{sanitize(ph)!r} — describe the function without it "
                               f"('research US corporate restructuring cases from "
                               f"structured docket data') (trap 35)")
                        break
            # trap 37 (2026-12-02 user rule): "(Unofficial)" never appears in
            # name or description — it is a distribution signal (Community =
            # Yes), not a name token. Pipeworx pack pages title wrappers
            # "GunBroker (Unofficial)" / "Bamboohr (Unofficial)"; the register
            # name is "Pipeworx GunBroker MCP" and the unofficial status lives
            # in the Distribution evidence cell.
            for col in ("name", "description"):
                if col in rec and UNOFFICIAL_RE.search(rec[col] or ""):
                    defect(defects, "unofficial-marker",
                           f"row {i} ({sanitize(rec.get('input_name') or ep_key)}): "
                           f"{col} contains '(Unofficial)' — a distribution signal, "
                           f"not a name token; drop it from name/description and "
                           f"mark Distribution Type: Community = Yes (trap 37)")
            # trap 36 (2026-12-02 user rule; FP-fixed 2026-12-03): the server name
            # appears exactly ONCE in the description — the opener — plus the fixed
            # template slots ("through the {Vendor} platform", "{Name} Server").
            # Sentences 2 and 3 use pronouns. Live case: "Dussmann das
            # Kulturkaufhaus" 3x in one sentence.
            # 2026-12-03 FP fixes: (F1) WHOLE-WORD matching — "Time" must not match
            # "timezones/timestamps", "Seal" not "sealed", "Temporal" not
            # "temporal clock"; min base length 4 to count at all. (F2) the approved
            # 3-sentence template legitimately uses the base up to 3× (opener +
            # "through the {base} platform" + "{base} Server"), so allowance is 3,
            # not 2. (F3) URL substrings in relationship notes are stripped before
            # counting so "api.iridiumhqmcp.com" doesn't add a phantom occurrence.
            if "name" in rec and "description" in rec and rec["description"].strip() \
                    and not is_clean:
                nm = (rec["name"] or "").strip()
                dsc = rec["description"] or ""
                b = nm[:-4].strip() if nm.endswith(" MCP") else nm
                if len(b) >= 4:
                    # F3: remove URL-ish tokens before counting name occurrences.
                    dsc_nourl = re.sub(r"https?://\S+|\b\S+\.(?:com|io|ai|dev|net|org|app|co)\S*",
                                       " ", dsc, flags=re.I)
                    # F1: whole-word, case-insensitive.
                    occurrences = len(re.findall(r"\b" + re.escape(b) + r"\b",
                                                 dsc_nourl, re.I))
                    # F2: allowed = 3 fixed template slots (opener + "through the
                    # {base} platform" + "{base} Server"). More = repetition defect.
                    if occurrences > 3:
                        defect(defects, "name-repetition",
                               f"row {i} ({sanitize(rec.get('input_name') or ep_key)}): "
                               f"the server name appears {occurrences}x in the "
                               f"description — it belongs in the opener and the fixed "
                               f"template slots ('through the {sanitize(b)} platform', "
                               f"'{sanitize(b)} Server'); sentences 2 and 3 use pronouns "
                               f"(It provides… / This hosted remote endpoint allows…) "
                               f"(trap 36)")
            # trap 33 (row-level, independent of pairing): description grammar/
            # shape — the batch column is the deliverable the user reads, so the
            # verb-slot / generic-sent2 / truncation / doubling / spacing checks
            # run on every non-dead row with a description, standalone or paired.
            # (Trap 25's probe-leak check already runs row-level via the paired
            # path AND check_desc_probe_leak on the batch column; this mirrors it.)
            if "description" in rec and rec["description"].strip() \
                    and not is_clean:
                check_desc_grammar(rec["description"], defects,
                                   f"batch row {i} "
                                   f"({sanitize(rec.get('name') or ep_key)})")
            # trap 27: pricing is never NA on a live/gated row (unfound = Free)
            if ("pricing_free" in rec and "pricing_paid" in rec
                    and rec["pricing_free"].strip().upper() == "NA"
                    and rec["pricing_paid"].strip().upper() == "NA"):
                defect(defects, "pricing-na",
                       f"row {i} ({sanitize(rec.get('name') or ep_key)}): pricing left NA "
                       f"— unfound pricing defaults to Free=Yes/Paid=No (trap 27)")
            # trap 28: category is never blank/NA/not-determinable on a live/gated row
            if "category" in rec and CAT_BAD_RE.match(rec["category"]):
                defect(defects, "category-blank",
                       f"row {i} ({sanitize(rec.get('name') or ep_key)}): category "
                       f"{sanitize(rec['category'])!r} — must be classified into the "
                       f"4-value taxonomy, never blank/NA/not determinable (trap 28)")
            # trap 43 (2026-12-03 user rule): category must be EXACTLY one of the
            # 4-value taxonomy — any other value is INVENTED (anti-invention rule).
            # Hosting must come from the closed hosting vocabulary.
            if "category" in rec and not CAT_BAD_RE.match(rec["category"]):
                cv = rec["category"].strip()
                if cv not in CATEGORY_TAXONOMY:
                    defect(defects, "category-invented",
                           f"row {i} ({sanitize(rec.get('name') or ep_key)}): category "
                           f"{sanitize(cv)!r} is not one of the 4-value taxonomy — "
                           f"invented categories (e.g. 'Business and Finance') are "
                           f"forbidden; classify by tool function (trap 43)")
            if "hosting" in rec and rec["hosting"].strip():
                hv = rec["hosting"].strip().lower()
                # hosting may be a multi-value cell ("SaaS Vendor + 3rd Party SaaS")
                parts = [p.strip() for p in re.split(r"\+|/and/", hv) if p.strip()]
                unknown = [p for p in parts if p not in HOSTING_VOCAB]
                if unknown:
                    defect(defects, "hosting-invented",
                           f"row {i} ({sanitize(rec.get('name') or ep_key)}): hosting "
                           f"{sanitize(rec['hosting'])!r} carries non-vocabulary value(s) "
                           f"{unknown} — use the closed hosting vocabulary (trap 43)")
            # V1: endpoint_status class token must be in the closed vocabulary.
            if "endpoint_status" in rec and rec["endpoint_status"].strip() and not is_clean:
                tok = rec["endpoint_status"].split("(")[0].strip().upper()
                if tok and not any(tok.startswith(v) for v in STATUS_CLASS_VOCAB):
                    defect(defects, "status-vocab",
                           f"row {i} ({sanitize(rec.get('name') or ep_key)}): endpoint_status "
                           f"{sanitize(rec['endpoint_status'])[:40]!r} — class token not in "
                           f"the closed vocabulary (OPEN/OAUTH-GATED/KEY-GATED/WAF-BLOCKED/"
                           f"DEAD/TEMPORARILY DOWN/RECOVERED)")
            # trap 42: doubled-word full-string scan (extends trap 33 beyond the
            # opener) — "Pipeworx Pipeworx", "directly directly". Brand exception:
            # legitimate doubled brand tokens are whitelisted.
            if "description" in rec and rec["description"].strip() and not is_clean:
                m = re.search(r"\b(\w{3,})\s+\1\b", rec["description"], re.I)
                if m and m.group(1).lower() not in DOUBLED_BRAND_WHITELIST:
                    defect(defects, "desc-doubled-word",
                           f"row {i} ({sanitize(rec.get('name') or ep_key)}): doubled word "
                           f"'{sanitize(m.group(0))}' in description (trap 42)")
            # traps 38/39/41: wrapper-gateway prefix checks (host-based).
            # v1.20.0: GATEWAY_PREFIX values are (token, distribution-class).
            if "endpoint_url" in rec and rec["endpoint_url"].strip() and not is_clean:
                host = urllib.parse.urlparse(rec["endpoint_url"]).netloc.lower()
                if host and host not in GATEWAY_PREFIX_EXCEPT:
                    gw = GATEWAY_PREFIX.get(host)
                    if not gw:
                        for gpre, gsuf, gp, gd in GATEWAY_PREFIX_GLOBS:
                            if host.startswith(gpre) and host.endswith(gsuf):
                                gw = (gp, gd)
                    if gw:
                        prefix = gw[0]
                        nm = (rec.get("name") or "").strip()
                        # trap 38: Name must start with the gateway prefix
                        # (substring match — brand-joined like ViridisOS passes).
                        if nm and not nm.lower().startswith(prefix.lower()):
                            defect(defects, "gateway-prefix",
                                   f"row {i} ({sanitize(rec.get('input_name') or ep_key)}): "
                                   f"name {sanitize(nm)!r} on gateway host {host} must start "
                                   f"with the gateway prefix {prefix!r} (trap 38)")
                        # trap 39: doubled vendor parenthetical — "Prefix … (Prefix) MCP".
                        if nm and re.search(r"\(\s*" + re.escape(prefix) + r"\s*\)\s*MCP$", nm, re.I):
                            defect(defects, "gateway-dup-paren",
                                   f"row {i} ({sanitize(rec.get('input_name') or ep_key)}): "
                                   f"name {sanitize(nm)!r} repeats the gateway vendor in a "
                                   f"parenthetical — drop '( {prefix} )' (trap 39)")
            # trap 41: cross-gateway mismatch — Name leads with a gateway-vendor
            # token that does not match the host's gateway family (FeedOracle
            # product on tooloracle.io). Flagged as a defect with the evidence.
            if "endpoint_url" in rec and "name" in rec and not is_clean:
                host = urllib.parse.urlparse(rec["endpoint_url"]).netloc.lower()
                nm = (rec.get("name") or "").strip()
                host_fam = (GATEWAY_PREFIX.get(host) or next(
                    (gp for gpre, gsuf, gp, gd in GATEWAY_PREFIX_GLOBS
                     if host.startswith(gpre) and host.endswith(gsuf)), None) or [None])[0]
                if nm and host_fam:
                    lead = nm.split(" ", 1)[0]
                    if lead in GATEWAY_FAMILY and lead != host_fam:
                        defect(defects, "gateway-mismatch",
                               f"row {i} ({sanitize(rec.get('input_name') or ep_key)}): "
                               f"name leads with {lead!r} but host {host} belongs to "
                               f"{host_fam!r} — cross-gateway mix-up; verify the vendor "
                               f"family (trap 41)")
            # trap 44 collection: same-host endpoint rows for path-variant dedup.
            # v1.20.0 (A1, 2026-12-07 Set8 session): the endpoint IDENTITY now
            # includes the QUERY STRING. mcp.apify.com?tools=actorA/tool vs
            # ?tools=actorB/tool are two distinct actors = two distinct servers
            # behind a query-parameter gateway — the old host+path-only key
            # falsely flagged them as one endpoint (live false positive, Set8
            # rows 32/316). Two rows are duplicates only when their query
            # strings match (or both are empty).
            if "endpoint_url" in rec and rec["endpoint_url"].strip():
                _u = urllib.parse.urlparse(rec["endpoint_url"].strip())
                if _u.netloc:
                    host_paths.setdefault(_u.netloc.lower(), []).append(
                        (i, _u.path.rstrip("/") or "", (_u.query or "").lower(),
                         rec["endpoint_url"].strip()))
            # trap 40 collection: same normalized name on distinct endpoint urls.
            if "name" in rec and rec["name"].strip() and ep_key:
                name_to_eps.setdefault(rec["name"].strip().lower(), set()).add(ep_key)
            # trap 45 collection (v1.20.0): host -> per-row distribution value.
            if "distribution" in rec and "endpoint_url" in rec \
                    and rec["endpoint_url"].strip() and not is_clean and not is_dead:
                _h45 = urllib.parse.urlparse(rec["endpoint_url"].strip()).netloc.lower()
                if _h45 and _h45 not in GATEWAY_PREFIX_EXCEPT:
                    host_dists.setdefault(_h45, []).append(
                        (rec["distribution"] or "").strip())
            # trap 29: transport NA/"no confirmed" on a non-dead row whose URL path
            # carries a transport signal — infer from the path, labeled (2026-12-01)
            # user rule; cross-checked against mcp-researcher-skill L15 discriminators.
            # CLEAN reports have no status column but traps 27/28/29 still apply —
            # the clean report is the FINAL active deliverable; NA pricing, blank
            # categories, and un-inferred transport are defects there too.
            if "transport" in rec and not is_clean:
                tr = rec["transport"].strip()
                if tr and (tr.upper().startswith("NA")
                           or tr.lower().startswith("no confirmed")):
                    low_ep = rec["endpoint_url"].lower()
                    has_sse = low_ep.rstrip("/").endswith("/sse")
                    has_mcp = "/mcp" in low_ep or low_ep.split("//", 1)[-1].rstrip("/").split("/", 1)[-1] == ""
                    if has_sse or has_mcp:
                        defect(defects, "transport-na",
                               f"row {i} ({sanitize(rec.get('name') or ep_key)}): transport "
                               f"{sanitize(tr)!r} but the endpoint path carries a transport "
                               f"signal ({'/sse' if has_sse else '/mcp'}) — infer it, labeled "
                               f"'inferred from endpoint path (...), live probe unavailable' "
                               f"(trap 29)")

        # trap 31 row collection: record this row's input-order position when the
        # order source covers it — verified for monotonicity after the row loop
        if order_pos:
            p = (order_pos.get(ep_key) if ep_key in order_pos else
                 order_pos.get(ep_key.rstrip("/")) if ep_key.rstrip("/") in order_pos else
                 order_pos.get(ep_key + "/") if (ep_key + "/") in order_pos else None)
            if p is not None:
                row_order_positions.append((i, p, ep_key))
            else:
                row_order_untracked += 1

        per_path = index.get(ep_key) or index.get(ep_key.rstrip("/")) or index.get(ep_key + "/")
        if per_path is not None:
            paired_rows += 1
        if per_path is None:
            # containment guard still applies to whatever we might construct
            slug = slug_from_endpoint(rec["endpoint_url"])
            probe = os.path.join(directory, slug + ".csv")
            if os.path.commonpath([root, os.path.realpath(probe)]) != root:
                defect(defects, "security",
                       f"row {i}: per-server path escapes directory: {sanitize(slug)}.csv")
                continue
            # Batch-only output is the default (per-server CSVs not emitted). A batch row
            # with no paired per-server file is NOT a defect — record INFO and skip
            # re-derivation for that row.
            notes.append(f"row {i}: standalone batch row, no per-server CSV "
                         f"(endpoint {sanitize(ep_key)}) — re-derivation skipped")
            continue

        # containment: the indexed path must stay inside the directory
        if os.path.commonpath([root, os.path.realpath(per_path)]) != root:
            defect(defects, "security",
                   f"row {i}: per-server path escapes directory: {sanitize(per_path)}")
            continue
        slug = os.path.basename(per_path)

        try:
            ps = read_csv(per_path)
        except (UnsafeInput, OSError, UnicodeDecodeError, csv.Error) as e:
            defect(defects, "batch-pair",
                   f"row {i}: paired per-server CSV {slug}.csv unreadable ({e})")
            continue
        if not ps or ps[0] != PER_SERVER_HEADER:
            defect(defects, "batch-pair",
                   f"row {i}: paired per-server CSV {slug}.csv bad header")
            continue
        by_attr = {(x[0], x[1]): x for x in ps[1:] if len(x) >= 5}

        def st(cat, attr):
            return by_attr.get((cat, attr), [None, None, "", "", ""])[2].strip()

        def affirmed(cat, attr):
            return st(cat, attr) in (
                "Yes", "Connection Pass – Yes",
                "Connection Failed, marked based on source: Yes")

        # description verbatim
        per_desc = st("Server Info", "Description")
        if rec["description"] != per_desc:
            defect(defects, "batch-desc",
                   f"row {i} ({sanitize(rec['name'])}): batch description != per-server "
                   f"Description cell (must be byte-identical)")
        # trap 25 also fires on the batch column itself (standalone batch rows
        # without per-server pairing still get the probe-leak guard), and trap 33
        # (grammar/shape: verb slot, generic sent-2, truncation, doubling, spacing)
        # applies to the batch column regardless of pairing — the batch CSV is the
        # deliverable the user reads.
        check_desc_probe_leak(rec["description"], defects,
                              f"batch row {i} ({sanitize(rec['name'])})")
        check_desc_grammar(rec["description"], defects,
                           f"batch row {i} ({sanitize(rec['name'])})")

        # tls re-derivation
        tls_yes = [a for a in ("TLS 1.3", "TLS 1.2")
                   if affirmed("Data Protection", a)]
        if affirmed("Data Protection", "Lower versions or no encryption"):
            tls_exp = "Lower versions or no encryption"
        elif tls_yes:
            tls_exp = " + ".join(tls_yes)
        else:
            tls_exp = None
        if tls_exp and rec["tls"] != tls_exp:
            defect(defects, "batch-tls",
                   f"row {i} ({sanitize(rec['name'])}): batch tls {sanitize(rec['tls'])!r} != derived "
                   f"{tls_exp!r}")

        # transport re-derivation
        tr_order = ["STDIO", "HTTP/SSE", "StreamableHttp", "FastAPI"]
        tr_yes = [a for a in tr_order if affirmed("Transport Protocol", a)]
        if tr_yes and rec["transport"] != " + ".join(tr_yes):
            defect(defects, "batch-transport",
                   f"row {i} ({sanitize(rec['name'])}): batch transport {sanitize(rec['transport'])!r} "
                   f"!= derived {' + '.join(tr_yes)!r}")

        # deployment re-derivation — both headers carry a deployment column
        # (unified v1: endpoint_status first; legacy v2: 13 cols with deployment)
        dep_order = ["Local", "Container", "Remote"]
        dep_yes = [a for a in dep_order if affirmed("Deployment Approach", a)]
        if dep_yes and rec["deployment"] != " + ".join(dep_yes):
            defect(defects, "batch-deployment",
                   f"row {i} ({sanitize(rec['name'])}): batch deployment "
                   f"{sanitize(rec['deployment'])!r} != derived {' + '.join(dep_yes)!r}")

        # distribution
        dist = "Official" if affirmed("Distribution Type", "Official") else \
               "Community" if affirmed("Distribution Type", "Community") else None
        if dist and rec["distribution"] != dist:
            defect(defects, "batch-distribution",
                   f"row {i} ({sanitize(rec['name'])}): batch distribution "
                   f"{sanitize(rec['distribution'])!r} != derived {dist!r}")

        # name match
        per_name = st("Server Info", "Name")
        if per_name and rec["name"] != per_name:
            defect(defects, "batch-name",
                   f"row {i}: batch name {sanitize(rec['name'])!r} != per-server Name "
                   f"{sanitize(per_name)!r}")

        # category match
        per_cat = st("Server Info", "Category")
        if per_cat and rec["category"] != per_cat:
            defect(defects, "batch-category",
                   f"row {i} ({sanitize(rec['name'])}): batch category {sanitize(rec['category'])!r} "
                   f"!= per-server {sanitize(per_cat)!r}")

    # Trap 31 verification (batch-order): the rows' input-order positions must be
    # monotonically increasing — i.e. the batch preserves the user's input
    # sequence. Alphabetically-sorted rows against a non-alphabetical input list
    # fail here. Only fires when the order source (cleaned_endpoints.csv) covered
    # at least 2 tracked rows; rows absent from the source (endpoint changed
    # between runs) never count against the file.
    if len(row_order_positions) >= 2:
        positions = [p for _, p, _ in row_order_positions]
        if positions != sorted(positions):
            bad_rows = [i for (i, _p, _e), q in
                        zip(row_order_positions, sorted(positions)) if _p != q][:5]
            defect(defects, "batch-order",
                   f"{sanitize(batch_path)}: row order does NOT follow the user's input "
                   f"order (the internal order source) — rows {', '.join(str(i) for i in bad_rows)} "
                   f"are out of sequence (trap 31)")
    if row_order_untracked:
        notes.append(f"{row_order_untracked} row(s) not in the order source "
                     f"— order not verified for those")

    # Trap 40 (2026-12-03 user rule): the same normalized Name on two or more
    # DISTINCT endpoint URLs is a duplicate-name collision — it must have been
    # disambiguated at research time (AgentReady Store Audit vs Docs Search) or
    # carry an intentional-variant note. Bare duplicates are a defect.
    for norm, eps in sorted(name_to_eps.items()):
        if len(eps) > 1:
            defect(defects, "dup-name",
                   f"name {sanitize(norm)!r} appears on {len(eps)} distinct endpoints "
                   f"({', '.join(sanitize(e) for e in sorted(eps)[:4])}"
                   f"{'…' if len(eps) > 4 else ''}) — disambiguate with the vendor "
                   f"page's per-endpoint descriptor or annotate the variant (trap 40)")

    # Trap 44 (2026-12-06 user rule): same-server duplicates must have been
    # resolved — two rows on the SAME host whose paths are known variants of one
    # endpoint are one server, not two. Deterministic path relationships only:
    #   - trailing-slash desync            /mcp vs /mcp/
    #   - root vs /mcp                     host vs host/mcp
    #   - StreamableHttp/SSE transport pair /mcp vs /mcp/sse, /api/mcp vs /api/mcp/sse
    #   - doubled mount                    /mcp vs /mcp/mcp
    # Renamed rows (different Names) still get caught here — the 2026-12-06 dedup
    # test showed bare trap 40 misses them. Cross-host variants (agentdocs.eu vs
    # getagentdocs.com) and path-sibling alternates (/mcp vs /mcp-admin, /api/mcp
    # vs /api/v2/) are NOT decidable offline — those stay Phase-3 agent checks.
    def _variants(p1, p2):
        ps = {p1, p2}
        if p1 == p2:
            return "trailing-slash desync (identical path)"
        if ps == {"", "/mcp"}:
            return "root vs /mcp mount"
        if p2 == p1 + "/sse" or p1 == p2 + "/sse":
            return "same-mount SSE transport pair"
        if ps == {"/mcp", "/mcp/mcp"}:
            return "doubled /mcp mount"
        return None

    for host, entries in sorted(host_paths.items()):
        seen = []
        for idx, path, query, raw in entries:
            for sidx, spath, squery, sraw in seen:
                # A1: differing query strings = distinct gateway packs/servers —
                # never a duplicate, regardless of path relationship.
                if query != squery:
                    continue
                rel = _variants(spath, path)
                if rel:
                    defect(defects, "dup-endpoint",
                           f"rows {sidx} and {idx} on host {sanitize(host)} are the same "
                           f"server endpoint twice ({rel}: {sanitize(sraw)} vs "
                           f"{sanitize(raw)}) — consolidate to ONE row with the legacy "
                           f"URL noted in the Endpoint URL evidence (trap 44)")
            seen.append((idx, path, query, raw))

    # Trap 45 (v1.20.0, 2026-12-07 Set8 session): gateway-blanket distribution.
    # A gateway host's packs must be labeled per-pack against the underlying
    # vendor (skill Phase-5 rule) — a blanket Official pile on a per-pack
    # gateway is a defect. Operator-run gateways (pipeworx, per the 2026-12-07
    # decision recorded in gateways.json) are exempt: uniform Official is the
    # validated convention there.
    for host, dists in sorted(host_dists.items()):
        if len(dists) < GATEWAY_DIST_MIN_ROWS:
            continue
        gw = GATEWAY_PREFIX.get(host) or next(
            ((gp, gd) for gpre, gsuf, gp, gd in GATEWAY_PREFIX_GLOBS
             if host.startswith(gpre) and host.endswith(gsuf)), None)
        officials = sum(1 for d in dists if d.lower() == "official")
        if gw and gw[1] == "per-pack" and officials == len(dists):
            defect(defects, "gateway-distribution",
                   f"host {sanitize(host)} carries {len(dists)} rows ALL Official — "
                   f"a per-pack gateway must have distribution decided PER PACK "
                   f"against the underlying vendor, never one blanket value "
                   f"(trap 45)")
        elif not gw:
            # A2 (v1.20.0): an unrecognized host serving many rows — surface it
            # for gateway-table review. Info, never a defect: we cannot know
            # offline whether it is a multi-tenant gateway or one vendor.
            notes.append(f"unknown multi-row host {sanitize(host)} "
                         f"({len(dists)} rows) not in the gateway table — if it is "
                         f"a wrapper gateway, add it to scripts/gateways.json so "
                         f"trap 38/45 checks apply")

    # A3 (v1.20.0, 2026-12-07 Set8 session): when NO row paired with a per-server
    # CSV, the mechanical batch<->per-server re-derivation did not run at all —
    # say so as a WARNING so the report states its evidence ceiling honestly
    # instead of silently degrading (live case: Set8 validated with 498/498
    # standalone rows, re-derivation silently skipped).
    if data_row_count and paired_rows == 0:
        warnings.append(
            f"mechanical re-derivation IMPOSSIBLE: 0/{data_row_count} rows paired "
            f"with a per-server CSV in {sanitize(directory)} — tls/transport/"
            f"deployment/distribution/description re-derivation checks did not run; "
            f"only row-level traps were verified")

    return defects, notes, warnings


# ---------------------------------------------------------------- main


def print_schema():
    for label, schema in (("v1 (24 rows)", SCHEMA_V1), ("v2 legacy (43 rows)", SCHEMA_V2)):
        print(f"== {label} ==")
        for cat, attrs in schema:
            for a in attrs:
                print(f"{cat},{a}")
    print("== batch header ==")
    print(",".join(BATCH_HEADER_V1))
    print("== batch header v2 ==")
    print(",".join(BATCH_HEADER_V2))


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    if argv[0] in ("-V", "--version"):
        print(f"mcp-basicinfo-validator validate.py {__version__}")
        return 0
    if argv[0] == "--schema":
        print_schema()
        return 0
    if argv[0] == "--batch":
        if len(argv) != 3:
            print("usage: validate.py --batch <batch.csv> <dir>", file=sys.stderr)
            return 2
        if not os.path.isdir(argv[2]):
            print(f"[io] not a directory: {sanitize(argv[2])}")
            print("BATCH: FAIL (1 defects)")
            return 1
        defects, notes, warnings = validate_batch(argv[1], argv[2])
        for d in defects:
            print(d)
        for n in notes:
            print(f"[info] {n}")
        for w in warnings:
            print(f"[warn] {w}")
        print(f"BATCH: {'FAIL' if defects else 'PASS'} "
              f"({len(defects)} defects, {len(notes)} standalone rows"
              f"{f', {len(warnings)} warnings' if warnings else ''})")
        return 1 if defects else 0

    defects, warnings, schema_name = validate_per_server(argv[0])
    for d in defects:
        print(d)
    for w in warnings:
        print(f"[warn] {w}")
    print(f"PER-SERVER ({schema_name or '?'}): "
          f"{'FAIL' if defects else 'PASS'} ({len(defects)} defects)")
    return 1 if defects else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
