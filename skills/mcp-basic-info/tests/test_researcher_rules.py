"""Offline unit tests (no network) for the 2026-12-07 researcher rules.
Run:  python3 -m unittest discover -s skills/mcp-basic-info/tests -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import canonical_endpoint as ce  # noqa: E402
import render_batch as rb  # noqa: E402


def fake(scores):
    """prober stub: url -> score (default 0)."""
    return lambda u: scores.get(u, 0)


class TestClassify(unittest.TestCase):
    def test_handshake_is_2(self):
        body = '{"jsonrpc":"2.0","id":1,"result":{"serverInfo":{"name":"x"}}}'
        self.assertEqual(ce.classify(200, "application/json", body, ""), 2)
        self.assertEqual(ce.classify(200, "text/event-stream",
                                     'event: message\ndata: {"jsonrpc":"2.0"}', ""), 2)

    def test_health_json_html_coral_are_0(self):
        self.assertEqual(ce.classify(200, "", '{"ok":true,"service":"x"}', ""), 0)
        self.assertEqual(ce.classify(200, "", "<!doctype html>", ""), 0)
        self.assertEqual(ce.classify(200, "", '{"Output":{"__type":"UnknownOperationException"}}', ""), 0)

    def test_gated_is_1(self):
        self.assertEqual(ce.classify(401, "", "", ""), 1)
        self.assertEqual(ce.classify(402, "", "", ""), 1)
        self.assertEqual(ce.classify(403, "", "", 'Bearer realm="x"'), 1)

    def test_waf_403_and_errors_are_0(self):
        self.assertEqual(ce.classify(403, "", "<html>", ""), 0)
        for c in (404, 405, 502, 0):
            self.assertEqual(ce.classify(c, "", "", ""), 0)


class TestProbeFlags(unittest.TestCase):
    def test_probe_requests_compressed_bodies(self):
        import inspect
        self.assertIn('"--compressed"', inspect.getsource(ce.probe))


class TestChoose(unittest.TestCase):
    H = "https://h.example"

    def test_root_preferred_when_root_handshakes(self):  # appwrite rule
        c, _ = ce.choose(self.H + "/mcp", fake({self.H: 2, self.H + "/mcp": 2}))
        self.assertEqual(c, self.H)

    def test_gated_root_does_not_earn_root(self):
        c, _ = ce.choose(self.H + "/mcp", fake({self.H: 1, self.H + "/mcp": 1}))
        self.assertEqual(c, self.H + "/mcp")

    def test_health_root_keeps_mcp(self):
        c, _ = ce.choose(self.H + "/mcp", fake({self.H + "/mcp": 1}))
        self.assertEqual(c, self.H + "/mcp")

    def test_doubled_mount(self):  # basicops
        c, why = ce.choose(self.H + "/mcp/mcp", fake({self.H + "/mcp": 1}))
        self.assertEqual(c, self.H + "/mcp")
        self.assertIn("doubled", why)

    def test_sse_variant_to_streamable_base(self):  # cryptopolitan
        c, _ = ce.choose(self.H + "/mcp/sse", fake({self.H + "/mcp": 1}))
        self.assertEqual(c, self.H + "/mcp")

    def test_sse_base_dead_keeps_sse(self):
        c, _ = ce.choose(self.H + "/mcp/sse", fake({self.H + "/mcp/sse": 1}))
        self.assertEqual(c, self.H + "/mcp/sse")

    def test_version_sse_chain(self):  # claribi /mcp/v1/sse -> /mcp/v1 -> /mcp/v2
        sc = {self.H + "/mcp/v1": 1, self.H + "/mcp/v2": 1}
        c, why = ce.choose(self.H + "/mcp/v1/sse", fake(sc))
        self.assertEqual(c, self.H + "/mcp/v2")
        self.assertIn("version advance", why)

    def test_v2_dead_keeps_v1(self):
        c, _ = ce.choose(self.H + "/api/v1/mcp", fake({self.H + "/api/v1/mcp": 1}))
        self.assertEqual(c, self.H + "/api/v1/mcp")

    def test_supabase_functions_v1_untouched(self):
        u = self.H + "/functions/v1/mcp-server/mcp"
        c, _ = ce.choose(u, fake({u: 1, self.H + "/functions/v2/mcp-server/mcp": 2}))
        self.assertEqual(c, u)

    def test_root_fallback_to_mcp(self):  # marrow
        c, _ = ce.choose(self.H, fake({self.H + "/mcp": 1}))
        self.assertEqual(c, self.H + "/mcp")

    def test_working_root_stays_root(self):
        c, _ = ce.choose(self.H, fake({self.H: 2, self.H + "/mcp": 2}))
        self.assertEqual(c, self.H)

    def test_query_preserved_and_unparseable(self):
        c, _ = ce.choose("https://a.io?tools=x", fake({}))
        self.assertEqual(c, "https://a.io?tools=x")
        self.assertEqual(ce.choose("not a url", fake({}))[1], "unparseable")

    def test_private_hosts_never_probed(self):
        for h in ("localhost", "127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.1.1", "172.16.0.9"):
            self.assertTrue(ce.is_private_host(h), h)
            self.assertEqual(ce.probe(f"http://{h}/mcp"), 0)
        self.assertFalse(ce.is_private_host("mcp.example.com"))


class TestProbeSweepDecode(unittest.TestCase):
    def test_gzip_body_decoded(self):
        import gzip
        import probe_sweep as ps
        raw = gzip.compress(b'{"jsonrpc":"2.0","id":1,"result":{"serverInfo":{"name":"x"}}}')
        self.assertIn("serverInfo", ps.decode_body(raw, "gzip"))
        self.assertIn("serverInfo", ps.decode_body(raw, ""))  # magic-byte sniff, header missing
        self.assertEqual(ps.decode_body(b"plain", ""), "plain")
        self.assertIsInstance(ps.decode_body(b"\x1f\x8bbroken", "gzip"), str)  # never raises


class TestStatusVocab(unittest.TestCase):
    def test_ok_passthrough(self):
        for s in ("OPEN", "OAUTH-GATED", "KEY-GATED (402 payment)", "WAF-BLOCKED (403)",
                  "DEAD (404)", "TEMPORARILY DOWN (502)", "RECOVERED"):
            self.assertEqual(rb.short_status(s), s)

    def test_legacy_mapped(self):
        self.assertTrue(rb.short_status("TRANSIENT-DOWN (502)").startswith("TEMPORARILY DOWN"))
        self.assertTrue(rb.short_status("BLOCKED (sni)").startswith("WAF-BLOCKED"))
        self.assertTrue(rb.short_status("RATE-LIMITED (persistent 429)").startswith("WAF-BLOCKED"))

    def test_empty_ok(self):
        self.assertEqual(rb.short_status(""), "")

    def test_offvocab_rejected(self):
        for s in ("ACCESS-GATED (302)", "BROKEN (405)", "UNREACHABLE (dns)"):
            with self.assertRaises(SystemExit, msg=s):
                rb.short_status(s)


class TestSameServerGuard(unittest.TestCase):
    @staticmethod
    def rows(*urls):
        return [{"endpoint_url": u} for u in urls]

    def rel(self, *urls):
        return [h[2] for h in rb.same_server_variants(self.rows(*urls))]

    def test_user_patterns_caught(self):
        self.assertEqual(len(self.rel("https://mcp.appwrite.io/mcp", "https://mcp.appwrite.io")), 1)
        self.assertEqual(len(self.rel("https://app.basicops.com/mcp", "https://app.basicops.com/mcp/mcp")), 1)
        self.assertEqual(len(self.rel("https://claribi.com/mcp/v1/", "https://claribi.com/mcp/v1/sse")), 1)
        self.assertEqual(len(self.rel("https://agent.cryptopolitan.com/mcp/sse",
                                      "https://agent.cryptopolitan.com/mcp")), 1)
        self.assertEqual(len(self.rel("https://x.io/mcp", "https://x.io/mcp/")), 1)

    def test_not_decidable_offline_not_flagged(self):
        self.assertEqual(self.rel("https://4bots.net/api/mcp", "https://4bots.net/mcp"), [])
        self.assertEqual(self.rel("https://agentdocs.eu/mcp", "https://getagentdocs.com/mcp"), [])
        self.assertEqual(self.rel("https://go.coremodels.io/mcp", "https://go.coremodels.io/mcp-admin"), [])
        self.assertEqual(self.rel("https://craigmbrown.com/api/mcp", "https://craigmbrown.com/api/v2/"), [])

    def test_gateway_packs_not_flagged(self):
        self.assertEqual(self.rel("https://gateway.pipeworx.io/kraken/mcp",
                                  "https://gateway.pipeworx.io/kroger/mcp"), [])


if __name__ == "__main__":
    unittest.main()
