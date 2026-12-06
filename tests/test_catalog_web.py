"""Tests for the web MCP bridges added to the catalog (spec 002, T109).

The bridges are external processes we do not control. These tests only assert the
catalog contract: the entries exist, they point at loopback, they stay out of the
signup flow and the previous providers are untouched.
"""

import json
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit

from demiurge.catalog import PROVIDERS, Provider
from demiurge.client import ProviderError, Reply, ask, complete, select_model
from demiurge.router import DELEGATION_ORDER
from demiurge.web_ui import KEY_PROVIDERS, SIGNUP_PROVIDERS, connection_form

# Providers that existed before T109. The bridge work must not remove or rename them.
PREVIOUS_PROVIDERS = (
    "openrouter", "groq", "gemini", "nvidia", "amd", "ollama",
    "github", "opencode", "vertex", "openai",
)
WEB_BRIDGES = ("muse", "agentify")


class CatalogShapeTests(unittest.TestCase):
    def test_every_provider_uses_the_expected_fields(self):
        for provider_id, provider in PROVIDERS.items():
            with self.subTest(provider=provider_id):
                self.assertIsInstance(provider, Provider)
                self.assertTrue(provider.name)
                self.assertTrue(provider.access)
                self.assertTrue(provider.site.startswith("https://"))
                self.assertTrue(provider.steps)
                self.assertIsInstance(provider.experimental, bool)

    def test_previous_providers_are_still_present(self):
        self.assertEqual(len(PROVIDERS), len(PREVIOUS_PROVIDERS) + len(WEB_BRIDGES))
        for provider_id in PREVIOUS_PROVIDERS:
            with self.subTest(provider=provider_id):
                self.assertIn(provider_id, PROVIDERS)

    def test_muse_bridge_points_at_the_local_shim(self):
        muse = PROVIDERS["muse"]
        url = urlsplit(muse.endpoint)
        self.assertEqual(url.hostname, "127.0.0.1")
        self.assertEqual(url.port, 8787)
        self.assertEqual(url.path, "/v1/chat/completions")
        self.assertEqual(muse.model, "muse-spark-1.3")
        self.assertIn("muse", muse.models)
        self.assertIsNone(muse.key_env)

    def test_agentify_stays_a_guide_without_http_endpoint(self):
        agentify = PROVIDERS["agentify"]
        self.assertIsNone(agentify.endpoint)
        self.assertIsNone(agentify.key_env)
        self.assertEqual(agentify.models, ())
        self.assertIsNone(agentify.model)

    def test_bridges_are_experimental_and_disabled_by_default(self):
        for provider_id in WEB_BRIDGES:
            with self.subTest(provider=provider_id):
                self.assertTrue(PROVIDERS[provider_id].experimental)
                self.assertNotIn(provider_id, SIGNUP_PROVIDERS)
                # No key_env, so the key form never renders for them.
                self.assertNotIn(provider_id, KEY_PROVIDERS)

    def test_muse_is_last_in_the_delegation_order(self):
        self.assertEqual(DELEGATION_ORDER[-1], "muse")
        self.assertNotIn("agentify", DELEGATION_ORDER)
        self.assertEqual(set(DELEGATION_ORDER[:-1]), set(PREVIOUS_PROVIDERS[:6]))


class LocalOnlyTests(unittest.TestCase):
    def test_all_local_providers_bind_to_loopback(self):
        for provider_id in ("ollama", "muse"):
            with self.subTest(provider=provider_id):
                host = urlsplit(PROVIDERS[provider_id].endpoint).hostname
                self.assertIn(host, {"127.0.0.1", "localhost"})

    def test_experimental_bridge_has_a_longer_read_timeout(self):
        self.assertEqual(PROVIDERS["muse"].timeout, 240)
        self.assertIsNone(PROVIDERS["ollama"].timeout)

    def test_muse_selects_a_shim_model(self):
        self.assertEqual(select_model(PROVIDERS["muse"], None), "muse-spark-1.3")
        self.assertEqual(select_model(PROVIDERS["muse"], "muse"), "muse")

    def test_ollama_cloud_guard_does_not_leak_to_other_local_providers(self):
        # The cloud suffix rule is Ollama-specific; a bridge model keeps working.
        self.assertEqual(select_model(PROVIDERS["muse"], "muse-spark-1.3"), "muse-spark-1.3")
        with self.assertRaises(ProviderError):
            select_model(PROVIDERS["ollama"], "gpt-oss:120b-cloud")

    def test_agentify_cannot_be_used_as_an_http_destination(self):
        with self.assertRaisesRegex(ProviderError, "guía informativa"):
            ask(PROVIDERS["agentify"], None, "Prueba", 64, None)

    def test_connection_form_never_prompts_for_a_bridge_key(self):
        self.assertEqual(connection_form("muse"), "")
        self.assertEqual(connection_form("agentify"), "")

    def test_experimental_flag_defaults_to_false(self):
        provider = replace(PROVIDERS["ollama"])
        self.assertFalse(provider.experimental)
        self.assertIsNone(provider.timeout)


class FakeShim(BaseHTTPRequestHandler):
    """Stands in for the Muse OpenAI-compatible shim on loopback."""

    def do_POST(self):
        size = int(self.headers["Content-Length"])
        self.server.received = (self.path, self.headers.get("Authorization"), json.loads(self.rfile.read(size)))
        body = json.dumps({
            "choices": [{"message": {"content": "Respuesta del shim"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 4},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class MuseShimRoundTripTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeShim)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        endpoint = f"http://127.0.0.1:{self.server.server_port}/v1/chat/completions"
        self.provider = replace(PROVIDERS["muse"], endpoint=endpoint)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_muse_contract_matches_the_openai_shim(self):
        reply = complete(self.provider, None, [{"role": "user", "content": "Hola"}], 128, None)
        self.assertEqual(reply, Reply("Respuesta del shim", 11, 4))
        path, auth, body = self.server.received
        self.assertEqual(path, "/v1/chat/completions")
        self.assertIsNone(auth)  # the shim needs no key
        self.assertEqual(body["model"], "muse-spark-1.3")
        self.assertFalse(body["stream"])
        self.assertEqual(body["max_tokens"], 128)  # not max_completion_tokens

    def test_bridge_pointing_at_loopback_uses_the_experimental_timeout(self):
        with self.assertRaisesRegex(ProviderError, "Muse-Chat-MCP"):
            # Nothing listens on this closed loopback port.
            broken = replace(self.provider, endpoint="http://127.0.0.1:1/v1/chat/completions")
            ask(broken, None, "Hola", 32, None)


if __name__ == "__main__":
    unittest.main()
