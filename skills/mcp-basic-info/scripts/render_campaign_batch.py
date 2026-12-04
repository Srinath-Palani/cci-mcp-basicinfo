#!/usr/bin/env python3
"""render_campaign_batch.py — merge synth slices into active.csv/inactive.csv
for a campaign batch (batches 011+), with mechanical trap validation.

Reads:  batch_results/batch_NNN/synth/slice_*.json (research records, 13 fields)
        batch_results/batch_NNN/sweep.json        (probe data — input order)
        batches/batch_NNN.csv                     (input order source)
Writes: batch_NNN/active.csv, batch_NNN/inactive.csv (frozen 13-col contract)
Exit 1 on validation defects (prints them).
"""
import csv, json, os, re, sys, unicodedata

ROOT = os.path.expanduser("~/Documents/mcp-basicinfo-report")
COLS = ["endpoint_status","input_name","endpoint_url","name","distribution",
        "pricing_free","pricing_paid","hosting","category","tls","transport",
        "deployment","description"]
CATEGORIES = {"Data and Information Retrieval","Productivity and Communication",
              "Developer and Coding Tools","File and Document Management"}
HOSTING_OK = {"SaaS Vendor","3rd Party SaaS","GitHub","GitLab","Bitbucket",
              "SourceHut/Gitea/Gogs","SaaS Vendor + GitHub","3rd Party SaaS + GitHub"}
BAD_CHARS = set(":;@$%^&*_~`|<>[]{}\\")  # parens are the ONLY allowed specials
LEAK_PATTERNS = [
    r"\b40[0-9]\b", r"\b50[0-9]\b", r"\b1042\b", r"\b429\b",
    r"does not resolve", r"unreachable", r"deployment deleted", r"site not found",
    r"suspended", r"WAF", r"could not be enumerated", r"no tools could be",
    r"no documentation was found", r"not yet documented", r"none identified",
    r"as described by the vendor", r"request-limit",
    r"auth[- ]gated", r"authentication required", r"requires authentication",
    r"api key required", r"\boauth\b", r"\bgated\b",
]
SENSITIVE = [r"chapter 11", r"bankrupt"]

def ascii_fold(s):
    if not s: return s
    s = unicodedata.normalize("NFKD", s)
    out = []
    for ch in s:
        if ch in "–—−": out.append("-")
        elif ord(ch) < 128: out.append(ch)
        elif unicodedata.combining(ch): continue
        else: out.append(ch)
    return "".join(out).encode("ascii","ignore").decode()

def main(bid):
    bdir = os.path.join(ROOT, f"batch_{bid}")
    rdir = os.path.join(ROOT, "batch_results", f"batch_{bid}")
    inp = list(csv.DictReader(open(os.path.join(ROOT,"batches",f"batch_{bid}.csv"), newline="")))
    order = [r["endpoint_url"] for r in inp]

    # merge slices
    recs = {}
    sdir = os.path.join(rdir, "synth")
    for f in sorted(os.listdir(sdir)):
        for rec in json.load(open(os.path.join(sdir,f))):
            recs[rec["endpoint_url"]] = rec
    missing = [u for u in order if u not in recs]
    if missing:
        print(f"DEFECT: {len(missing)} endpoints without research records: {missing[:5]}")
        sys.exit(1)

    defects = []
    active, inactive = [], []
    for u in order:
        r = recs[u]
        row = {c: ascii_fold(str(r.get(c,"") or "")).strip() for c in COLS}
        row["input_name"] = inp[[i for i,x in enumerate(order) if x==u][0]]["input_name"] if False else r["input_name"]
        row["endpoint_url"] = u
        st = row["endpoint_status"]
        # --- validations ---
        if st.startswith("DEAD"):
            for c in COLS[3:]:
                if row[c]: defects.append(f"{row['input_name']}: DEAD row carries attribute {c}")
        else:
            if not row["name"].endswith(" MCP") and row["name"] and "Protocol" not in row["name"]:
                defects.append(f"{row['input_name']}: name '{row['name']}' lacks MCP suffix")
            if row["distribution"] not in ("Official","Community",""):
                defects.append(f"{row['input_name']}: bad distribution '{row['distribution']}'")
            if {row["pricing_free"],row["pricing_paid"]} not in ({"Yes","No"},{"Yes","Yes"},{"No","Yes"}) or (row["pricing_free"]==row["pricing_paid"]==""):
                defects.append(f"{row['input_name']}: pricing not mutually exclusive: '{row['pricing_free']}'/'{row['pricing_paid']}'")
            if row["category"] not in CATEGORIES:
                defects.append(f"{row['input_name']}: bad category '{row['category']}'")
            if row["hosting"] not in HOSTING_OK:
                defects.append(f"{row['input_name']}: bad hosting '{row['hosting']}'")
            if row["deployment"] != "Remote":
                defects.append(f"{row['input_name']}: deployment '{row['deployment']}' != Remote")
            d = row["description"]
            if d:
                if len(d) > 450: defects.append(f"{row['input_name']}: description {len(d)} chars > 450")
                if not d.endswith("directly into conversational workspaces."):
                    defects.append(f"{row['input_name']}: description lacks fixed tail")
                if not d.startswith(f"{row['name']} Server enables AI assistants to "):
                    defects.append(f"{row['input_name']}: S1 opener malformed")
                sents = re.split(r"(?<=[.!?])\s+", d)
                if len(sents) != 3: defects.append(f"{row['input_name']}: {len(sents)} sentences, not 3")
                nb = re.sub(r"\s?mcp\b","",row["name"].lower()).replace(" mcp","").strip()
                base = row["name"].rsplit(" MCP",1)[0].lower()
                body = " ".join(sents[1:]) if len(sents)>1 else ""
                if base and body.count(base) > 1:
                    defects.append(f"{row['input_name']}: name-base repeats {body.count(base)}x in body")
                for pat in LEAK_PATTERNS:
                    if re.search(pat, d, re.I):
                        defects.append(f"{row['input_name']}: leak pattern /{pat}/ in description")
                for pat in SENSITIVE:
                    if re.search(pat, d, re.I):
                        defects.append(f"{row['input_name']}: sensitive phrase /{pat}/")
                for ch in BAD_CHARS:
                    if ch in row["name"] or ch in d:
                        defects.append(f"{row['input_name']}: forbidden char '{ch}'")
                if re.search(r"(?![\d,.])(.)\1\1", d.replace("...","")):
                    defects.append(f"{row['input_name']}: doubled-word/triple-char suspect")
                if "  " in d or " ," in d:
                    defects.append(f"{row['input_name']}: spacing defect")
                if not d.isascii():
                    defects.append(f"{row['input_name']}: non-ASCII after fold")
        (inactive if (st.startswith("DEAD") or st.startswith("TEMPORARILY") or st.startswith("TRANSIENT")) else active).append(row)

    if defects:
        print(f"{len(defects)} DEFECTS in batch_{bid}:")
        for d in defects: print(" -", d)
        sys.exit(1)

    os.makedirs(bdir, exist_ok=True)
    for fn, rows in (("active.csv",active),("inactive.csv",inactive)):
        with open(os.path.join(bdir,fn),"w",newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLS); w.writeheader(); w.writerows(rows)
    print(f"batch_{bid}: {len(active)} active, {len(inactive)} inactive, 0 defects")

if __name__ == "__main__":
    main(sys.argv[1].zfill(3))
