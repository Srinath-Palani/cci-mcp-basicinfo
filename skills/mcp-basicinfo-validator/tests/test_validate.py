"""Offline tests for validate.py (no network). Run:
python3 -m unittest discover -s skills/mcp-basicinfo-validator/tests -v
"""
import csv
import os
import subprocess
import sys
import tempfile
import unittest

VALIDATE = os.path.join(os.path.dirname(__file__), "..", "scripts", "validate.py")
HDR = ["endpoint_status", "input_name", "endpoint_url", "name", "distribution", "pricing_free",
       "pricing_paid", "hosting", "category", "tls", "transport", "deployment", "description"]


def row(name, url, status="OPEN", desc=None):
    base = name[:-4]
    d = desc or (f"{base} MCP Server enables AI assistants to read sample records. Its tool returns "
                 f"a short list. The service serves lookups directly into conversational workspaces.")
    return [status, base, url, name, "Official", "Yes", "No", "SaaS Vendor",
            "Data and Information Retrieval", "TLS 1.3 + TLS 1.2", "StreamableHttp", "Remote", d]


def run(rows):
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "batch.csv")
        with open(p, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(HDR)
            w.writerows(rows)
        empty = os.path.join(td, "ps")
        os.mkdir(empty)
        out = subprocess.run([sys.executable, "-I", VALIDATE, "--batch", p, empty],
                             capture_output=True, text=True).stdout
    return out


class TestValidate(unittest.TestCase):
    def test_clean_batch_passes(self):
        out = run([row("Alpha MCP", "https://alpha.example/mcp")])
        self.assertIn("BATCH: PASS", out)

    def test_dup_endpoint_trap44_even_with_different_names(self):
        out = run([row("Gamma MCP", "https://gamma.example/mcp"),
                   row("Gamma Alt MCP", "https://gamma.example/mcp/sse")])
        self.assertIn("[dup-endpoint]", out)
        self.assertIn("trap 44", out)

    def test_root_vs_mcp_and_doubled_mount_flagged(self):
        out = run([row("A MCP", "https://a.example/mcp"), row("A Two MCP", "https://a.example"),
                   row("B MCP", "https://b.example/mcp"), row("B Two MCP", "https://b.example/mcp/mcp")])
        self.assertEqual(out.count("[dup-endpoint]"), 2)

    def test_cross_host_not_flagged_offline(self):
        out = run([row("C MCP", "https://c.example/mcp"), row("C Two MCP", "https://other.example/mcp")])
        self.assertNotIn("[dup-endpoint]", out)

    def test_truncation_fp_fixed_midsentence_api_through_the(self):
        d = ("Lyrics MCP Server enables AI assistants to look up song lyrics. Two keyless tools wrap "
             "the public lyrics API through the vendor's cited-data gateway. Daily calls serve lookups "
             "directly into conversational workspaces.")
        out = run([row("Lyrics MCP", "https://l.example/mcp", desc=d)])
        self.assertNotIn("desc-truncated", out)

    def test_offvocab_status_flagged(self):
        out = run([row("D MCP", "https://d.example/mcp", status="RATE-LIMITED (429)")])
        self.assertIn("status-vocab", out)

    def test_gateway_prefix_trap38(self):
        out = run([row("Kraken MCP", "https://gateway.pipeworx.io/kraken/mcp")])
        self.assertIn("gateway-prefix", out)
        out = run([row("Pipeworx Kraken MCP", "https://gateway.pipeworx.io/kraken/mcp",
                       desc="Pipeworx Kraken MCP Server enables AI assistants to read market data. Its tool "
                            "returns a short list. The service serves lookups directly into conversational workspaces.")])
        self.assertNotIn("gateway-prefix", out)

    # ---- v1.20.0 additions (2026-12-07 Set8 validation session) ----

    def test_trap44_query_string_distinction_a1(self):
        # A1: same host+path but DIFFERENT query strings = distinct gateway
        # packs/servers, never a duplicate (live Set8 case: mcp.apify.com
        # ?tools=apifmcpfactory/tech-stack-detector vs ?tools=dizzyvinci/…).
        out = run([row("Apify Tech Detector MCP", "https://mcp.apify.com?tools=aa/detector"),
                   row("Apify Permits MCP", "https://mcp.apify.com?tools=bb/permits")])
        self.assertNotIn("[dup-endpoint]", out)
        # identical query + identical path is still a duplicate
        out = run([row("X MCP", "https://mcp.apify.com?tools=aa/detector"),
                   row("X Two MCP", "https://mcp.apify.com?tools=aa/detector")])
        self.assertIn("[dup-endpoint]", out)

    def test_trap45_operator_gateway_exempt(self):
        # pipeworx is distribution=operator in gateways.json — uniform Official
        # across many rows is the validated convention, NOT a blanket defect.
        rows = [row(f"Pipeworx Pack{i} MCP", f"https://gateway.pipeworx.io/pack{i}/mcp",
                    desc=f"Pack{i} MCP Server enables AI assistants to read data. Its tool returns "
                         f"a short list. The service serves lookups directly into conversational workspaces.")
                for i in range(6)]
        out = run(rows)
        self.assertNotIn("gateway-distribution", out)

    def test_trap45_per_pack_blanket_official_flagged(self):
        # mcp.ai is distribution=per-pack — 6 rows ALL Official is a defect.
        rows = [row(f"MCP.ai Pack{i} MCP", f"https://api.mcp.ai/p_pack{i}",
                    desc=f"Pack{i} MCP Server enables AI assistants to read data. Its tool returns "
                         f"a short list. The service serves lookups directly into conversational workspaces.")
                for i in range(6)]
        out = run(rows)
        self.assertIn("[gateway-distribution]", out)
        self.assertIn("trap 45", out)

    def test_a3_standalone_rows_warning(self):
        out = run([row("Solo MCP", "https://solo.example/mcp")])
        self.assertIn("[warn] mechanical re-derivation IMPOSSIBLE", out)

    def test_a2_unknown_multi_row_host_surfaced(self):
        # a host with >=5 rows not in the gateway table gets an info note
        # (never a defect) so it surfaces for gateway-table review.
        rows = [row(f"Widget{i} MCP", f"https://gw.unknown-gw.example/pack{i}",
                    desc=f"Widget{i} MCP Server enables AI assistants to read data. Its tool returns "
                         f"a short list. The service serves lookups directly into conversational workspaces.")
                for i in range(5)]
        out = run(rows)
        self.assertIn("unknown multi-row host", out)
        self.assertNotIn("[gateway-distribution]", out)


if __name__ == "__main__":
    unittest.main()
