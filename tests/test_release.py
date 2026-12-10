import asyncio
import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
from zipfile import ZipFile

from demiurge.catalog import PROVIDERS
from demiurge.evaluation import compare_manifest
from demiurge.integration import CLIENTS, client_config, pack_mcpb, prepare_work_plugin
from demiurge.ledger import Ledger, Profile
from demiurge.mcp_server import create_server
from demiurge.media import authorize_image, inspect_image
from demiurge.proxy import (Server, SetupWindow, browser_window_command, ensure_panel_server, panel_is_locked,
                            probe_panel, read_panel_state, read_setup_port, run_auto, save_setup_port)
from demiurge.client import ProviderError, Reply, ask, groq_reset_when_empty
from demiurge.rehearsal import simulate_route
from demiurge.router import cross_review, request_with_retries, retry_token_lab
from demiurge.web_ui import KEY_PROVIDERS, SIGNUP_PROVIDERS, render_key_setup, render_page
from demiurge.wire import parse_request

LOCAL_KEY = "fixture-token-demiurge-abcdefghijklmnopqrstuvwxyz"


class Upstream(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/v1/models" or not hasattr(self.server, "catalog"):
            self.send_error(404)
            return
        data = json.dumps({"data": self.server.catalog}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.received = data
        if self.path == "/tokenlab-temporary" and self.server.tokenlab_failure:
            status, retry_after = self.server.tokenlab_failure
            self.server.tokenlab_failure = None
            self.send_response(status)
            self.send_header("Retry-After", retry_after)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/limited":
            self.send_response(429)
            self.send_header("Retry-After", "120")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        counts = {"prompt_tokens": 8, "completion_tokens": 2}
        if data.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.send_sse({"choices": [{"delta": {"content": "Hola"}}]})
            self.server.release.wait(5)
            if self.server.interrupt:
                return
            self.send_sse({"choices": [{"delta": {"content": " mundo"}}]})
            self.send_sse({"choices": [{"delta": {}, "finish_reason": "stop"}]})
            self.send_sse({"choices": [], "usage": counts})
            if self.path != "/without-done":
                self.wfile.write(b"data: [DONE]\n\n")
        else:
            raw = json.dumps({
                "choices": [{"message": {"content": "Hola mundo"}, "finish_reason": "stop"}], "usage": counts,
            }).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            if self.path == "/last-request":
                self.send_header("x-ratelimit-remaining-requests", "0")
                self.send_header("x-ratelimit-reset-requests", "2m59.56s")
            self.end_headers()
            self.wfile.write(raw)

    def send_sse(self, body):
        self.wfile.write(b"data: " + json.dumps(body).encode() + b"\n\n")
        self.wfile.flush()

    def log_message(self, *_args):
        pass


def start(test, server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    test.addCleanup(thread.join, 5)
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    return server


def stop_panel(directory):
    state = read_panel_state(directory)
    if state is None:
        return
    try:
        os.kill(state["pid"], signal.SIGTERM)
    except OSError:
        pass
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and probe_panel(state["port"], timeout=0.2) is not None:
        time.sleep(0.1)


class ProxyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ledger = Ledger(Path(directory.name))
        self.ledger.save_profile(Profile("ollama", "qwen-test", True))
        self.upstream = start(self, ThreadingHTTPServer(("127.0.0.1", 0), Upstream))
        self.upstream.release = threading.Event()
        self.upstream.interrupt = False
        self.addCleanup(self.upstream.release.set)
        endpoint = f"http://127.0.0.1:{self.upstream.server_port}/v1/chat/completions"
        providers = patch.dict(PROVIDERS, {"ollama": replace(PROVIDERS["ollama"], endpoint=endpoint)})
        providers.start()
        self.addCleanup(providers.stop)
        self.proxy = start(self, Server(0, self.ledger, LOCAL_KEY))
        self.url = f"http://127.0.0.1:{self.proxy.server_port}"

    def request(self, path, obj=None, *, headers=None, authorized=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.proxy.server_port, timeout=3)
        self.addCleanup(conn.close)
        headers = dict(headers or {})
        if authorized:
            headers["Authorization"] = "Bearer " + LOCAL_KEY
        if obj is None:
            conn.request("GET", path, headers=headers)
        else:
            headers["Content-Type"] = "application/json"
            conn.request("POST", path, json.dumps(obj), headers=headers)
        response = conn.getresponse()
        self.addCleanup(response.close)
        return response

    def test_auth_and_origin_gate_precede_inference(self):
        for headers, auth, status in (({}, False, 401), ({"Origin": "https://example.org"}, True, 403),
                                      ({"Host": "example.org"}, True, 403)):
            with self.subTest(headers=headers, auth=auth):
                response = self.request("/v1/models", headers=headers, authorized=auth)
                self.assertEqual(response.status, status)
        self.assertEqual(self.ledger.status()["today"], [])
        response = self.request("/v1/models")
        self.assertIn("demiurge/ollama", response.read().decode())

    def test_local_panel_serves_the_setup_page_before_authentication(self):
        response = self.request("/", authorized=False)
        self.assertEqual(response.status, 200)
        body = response.read().decode()
        self.assertIn('id="setup-cards"', body)
        self.assertIn('data-origin="panel"', body)
        self.assertIn("data-panel-link", body)
        self.assertIn('href="/panel"', body)
        self.assertIn("Versión ", body)
        self.assertNotIn('id="practice"', body)
        self.assertIn(PROVIDERS["nvidia"].site, body)
        self.assertIn(PROVIDERS["amd"].site, body)
        self.assertIsNone(response.getheader("Set-Cookie"))
        self.assertEqual(self.ledger.status()["today"], [])

    def test_practice_panel_keeps_its_page_and_local_key_gate(self):
        response = self.request("/panel", authorized=False)
        self.assertEqual(response.status, 200)
        body = response.read().decode()
        self.assertIn('id="practice"', body)
        self.assertIn("Panel de Demiurge", body)
        self.assertIn("data-panel-home", body)
        self.assertIn('id="activity-orb"', body)
        self.assertEqual(self.ledger.status()["today"], [])

    def test_activity_panel_summarizes_real_attempts_and_context(self):
        completed = self.ledger.reserve("ollama", False)
        self.ledger.finish(completed, Reply("ok", 12, 8))
        failed = self.ledger.reserve("ollama", False)
        self.ledger.finish(failed, None)
        response = self.request("/panel/activity")
        self.assertEqual(response.status, 200)
        data = json.loads(response.read())
        self.assertEqual(data["totals"]["attempts"], 2)
        self.assertEqual(data["totals"]["ok"], 1)
        self.assertEqual(data["totals"]["failed"], 1)
        self.assertEqual(data["totals"]["input_tokens"], 12)
        self.assertEqual(data["totals"]["output_tokens"], 8)
        self.assertEqual(data["providers"][0]["provider"], "ollama")
        self.assertEqual(data["providers"][0]["name"], "Ollama")
        self.assertEqual(data["days"], 7)
        self.assertEqual(len(data["series"]), 7)
        self.assertEqual(data["context"]["checkpoints"], 0)
        self.assertEqual(self.request("/panel/activity", authorized=False).status, 401)

    def test_health_is_public_and_does_not_touch_activity_or_expose_the_key(self):
        with self.proxy._activity_lock:
            self.proxy._last_activity = time.monotonic() - 120
        response = self.request("/health", authorized=False)
        self.assertEqual(response.status, 200)
        data = json.loads(response.read())
        self.assertEqual(data["app"], "demiurge-mcp")
        self.assertEqual(data["pid"], os.getpid())
        self.assertNotIn("token", data)
        self.assertGreater(self.proxy.inactive_for(), 100)

    def test_passive_polling_does_not_reset_the_idle_clock(self):
        with self.proxy._activity_lock:
            self.proxy._last_activity = time.monotonic() - 120
        response = self.request("/panel/activity")
        self.assertEqual(response.status, 200)
        response.read()
        self.assertGreater(self.proxy.inactive_for(), 100)
        response = self.request("/")
        self.assertEqual(response.status, 200)
        response.read()
        self.assertLess(self.proxy.inactive_for(), 5)
        with self.proxy._activity_lock:
            self.proxy._last_activity = time.monotonic() - 120
        response = self.request("/setup/heartbeat")
        self.assertEqual(response.status, 200)
        response.read()
        self.assertLess(self.proxy.inactive_for(), 5)

    def test_ensure_panel_server_starts_once_and_reuses_the_live_panel(self):
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory, True)
        self.addCleanup(stop_panel, directory)
        with patch.dict(os.environ, {"DEMIURGE_HOME": str(directory)}), patch(
            "demiurge.proxy.open_setup_window", return_value=True,
        ) as browser:
            first, opened = ensure_panel_server(directory, idle_timeout=30)
            self.assertTrue(opened)
            self.assertFalse(first.reused)
            self.assertEqual(urlsplit(browser.call_args.args[0]).port, first.port)
            health = probe_panel(first.port)
            self.assertEqual(health["instance_id"], first.instance_id)
            self.assertTrue(panel_is_locked(directory))
            second, opened = ensure_panel_server(directory, idle_timeout=30)
            self.assertTrue(opened)
            self.assertTrue(second.reused)
            self.assertEqual(second.port, first.port)
            self.assertEqual(second.token, first.token)
            self.assertEqual(second.instance_id, first.instance_id)

    def test_ensure_panel_server_moves_away_from_a_taken_saved_port(self):
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory, True)
        self.addCleanup(stop_panel, directory)
        with socket.create_server(("127.0.0.1", 0)) as occupied:
            taken = occupied.getsockname()[1]
            save_setup_port(taken, directory)
            with patch.dict(os.environ, {"DEMIURGE_HOME": str(directory)}), patch(
                "demiurge.proxy.open_setup_window", return_value=True,
            ):
                endpoint, opened = ensure_panel_server(directory, idle_timeout=30)
            self.assertTrue(opened)
            self.assertNotEqual(endpoint.port, taken)
            self.assertEqual(read_setup_port(directory), endpoint.port)
            self.assertIsNotNone(probe_panel(endpoint.port))

    def test_setup_window_stops_after_inactivity_and_reopens_on_the_same_port(self):
        window = SetupWindow(self.ledger, idle_timeout=0.2)
        self.addCleanup(window.close)
        with patch("demiurge.proxy.open_setup_window", return_value=True) as browser:
            self.assertTrue(window.open())
            port = urlsplit(browser.call_args.args[0]).port
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and window.server is not None:
                time.sleep(0.05)
            self.assertIsNone(window.server)
            with socket.create_server(("127.0.0.1", port)):
                pass
            self.assertTrue(window.open())
            self.assertEqual(urlsplit(browser.call_args.args[0]).port, port)

    def test_pasting_a_key_activates_the_correct_connector(self):
        endpoint = f"http://127.0.0.1:{self.upstream.server_port}/chat"
        provider = replace(PROVIDERS["openrouter"], endpoint=endpoint)
        with patch.dict(PROVIDERS, {"openrouter": provider}), patch("demiurge.onboarding.system_vault"), patch(
            "demiurge.onboarding.save_key",
        ) as vault:
            result = self.request("/setup/connect", {"provider": "openrouter", "key": "fixture-api-key"})
            data = json.loads(result.read())
            self.assertEqual(result.status, 200)
            self.assertNotIn("fixture-api-key", json.dumps(data))
            vault.assert_called_once_with(provider, "fixture-api-key")
            request_model = self.upstream.received["model"]
            self.assertEqual(request_model, "openrouter/free")
            self.assertTrue(self.ledger.profiles()["openrouter"].delegate)

    def test_setup_window_reuses_a_local_form_and_limits_the_session_to_setup(self):
        window = SetupWindow(self.ledger)
        self.addCleanup(window.close)
        with patch("demiurge.proxy.open_setup_window", return_value=True) as browser:
            self.assertTrue(window.open())
            self.assertTrue(window.open())
            address = browser.call_args.args[0]
            self.assertEqual(address, browser.call_args_list[0].args[0])
        url = urlsplit(address)
        self.assertEqual(url.hostname, "127.0.0.1")
        token = parse_qs(url.fragment)["access"][0]
        with closing(http.client.HTTPConnection(url.hostname, url.port, timeout=3)) as connection:
            connection.request("GET", "/")
            response = connection.getresponse()
            body = response.read().decode()
            self.assertEqual(response.status, 200)
            self.assertNotIn('id="setup-provider"', body)
            self.assertIn('id="setup-cards" class="providers"', body)
            self.assertIn("Todas las opciones están visibles", body)
            self.assertIn('id="copy-session-link"', body)
            self.assertIn('id="open-session-window"', body)
            self.assertIn("«Copiar enlace» solo copia", body)
            self.assertIn('id="local-connection"', body)
            self.assertEqual(body.count('type="password"'), len(KEY_PROVIDERS))
            for provider in KEY_PROVIDERS:
                self.assertIn(f'id="proveedor-{provider}"', body)
                self.assertIn(f'id="api-key-{provider}"', body)
            self.assertIn('class="activate" open', body)
            self.assertIn('data-origin="chat"', body)
            self.assertNotIn("data-panel-link", body)
            self.assertNotIn(token, body)
            self.assertNotIn('id="chat"', body)
            cookie = response.getheader("Set-Cookie")
            self.assertIn("HttpOnly", cookie)
            self.assertIn("SameSite=Strict", cookie)
            cookie_value = cookie.split(";", 1)[0]

            connection.request("GET", "/setup/status")
            response = connection.getresponse()
            self.assertEqual(response.status, 401)
            response.read()

            trusted = {"Authorization": "Bearer " + token}
            connection.request("GET", "/setup/status", headers=trusted)
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            status_body = response.read().decode()
            self.assertNotIn(token, status_body)
            self.assertIn('"name": "Ollama"', status_body)

            connection.request("GET", "/setup/status", headers={"Cookie": cookie_value})
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            response.read()

            connection.request("GET", "/setup/session-link", headers={"Cookie": cookie_value})
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            session_link = json.loads(response.read())["url"]
            self.assertEqual(parse_qs(urlsplit(session_link).fragment)["access"][0], token)

            with patch("demiurge.proxy.open_setup_window", return_value=True) as open_window:
                connection.request("GET", "/setup/open-window", headers={"Cookie": cookie_value})
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(json.loads(response.read()), {"opened": True})
                self.assertIn(token, open_window.call_args.args[0])

            connection.request("GET", "/setup/heartbeat")
            response = connection.getresponse()
            self.assertEqual(response.status, 401)
            response.read()

            connection.request("GET", "/setup/heartbeat", headers=trusted)
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(json.loads(response.read()), {"active": True})

            connection.request("GET", "/setup/rehearsal?exercise=announced", headers=trusted)
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(json.loads(response.read())["real_requests"], 0)
            self.assertEqual(self.ledger.status()["today"], [])

            connection.request("POST", "/v1/chat/completions", "{}", trusted)
            response = connection.getresponse()
            self.assertEqual(response.status, 404)
            response.read()

            connection.request("GET", "/panel", headers=trusted)
            response = connection.getresponse()
            self.assertEqual(response.status, 404)
            response.read()

            connection.request("GET", "/panel/activity", headers=trusted)
            response = connection.getresponse()
            self.assertEqual(response.status, 404)
            response.read()

    def test_browser_launch_uses_an_explicit_new_window_switch(self):
        brave = browser_window_command(
            "BraveHTML", '"C:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe" --single-argument %1',
            "http://127.0.0.1:1234/#access=fixture",
        )
        self.assertEqual(brave[1], "--new-window")
        self.assertEqual(brave[-1], "http://127.0.0.1:1234/#access=fixture")
        firefox = browser_window_command("FirefoxURL", '"C:\\Firefox\\firefox.exe" -osint -url "%1"', "http://127.0.0.1/")
        self.assertEqual(firefox[1], "-new-window")
        self.assertIsNone(browser_window_command("UnknownURL", '"C:\\unknown.exe" %1', "http://127.0.0.1/"))

    def test_setup_window_keeps_a_shareable_address_for_mcp_lifetime(self):
        window = SetupWindow(self.ledger)
        self.addCleanup(window.close)
        with patch("demiurge.proxy.open_setup_window", return_value=True) as browser:
            self.assertTrue(window.open())
            first_server = window.server
            address = browser.call_args.args[0]
            url = urlsplit(address)
            token = parse_qs(url.fragment)["access"][0]
            time.sleep(0.45)
            self.assertIs(window.server, first_server)
            self.assertTrue(window.open())
            self.assertIs(window.server, first_server)
            self.assertEqual(browser.call_args.args[0], address)
            with closing(http.client.HTTPConnection(url.hostname, url.port, timeout=3)) as connection:
                connection.request("GET", "/setup/heartbeat", headers={"Authorization": "Bearer " + token})
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                response.read()

    def test_setup_window_reuses_the_saved_port_between_instances(self):
        directory = self.ledger.path.parent
        save_setup_port(18765, directory)
        window = SetupWindow(self.ledger)
        with patch("demiurge.proxy.open_setup_window", return_value=True) as browser:
            self.assertTrue(window.open())
            address = browser.call_args.args[0]
            self.assertEqual(urlsplit(address).port, 18765)
            self.assertEqual(read_setup_port(directory), 18765)
            # After closing, a new instance reuses the same saved port.
            window.close()
            window2 = SetupWindow(self.ledger)
            self.addCleanup(window2.close)
            with patch("demiurge.proxy.open_setup_window", return_value=True) as browser2:
                self.assertTrue(window2.open())
                self.assertEqual(urlsplit(browser2.call_args.args[0]).port, 18765)
                self.assertEqual(browser2.call_args.args[0].rsplit("/", 1)[0],
                                 address.rsplit("/", 1)[0])

    def test_amd_backup_can_be_disabled_or_enabled_without_another_key_or_query(self):
        self.ledger.save_profile(Profile("amd", "fixture-model", True))
        with patch("demiurge.onboarding.request") as send:
            for enabled in (False, True):
                response = self.request("/setup/amd-backup", {"enabled": enabled})
                self.assertEqual(response.status, 200)
                self.assertEqual(json.loads(response.read()), {"enabled": enabled})
                self.assertEqual(self.ledger.profiles()["amd"], Profile("amd", "fixture-model", enabled))
            send.assert_not_called()
        self.assertEqual(self.ledger.status()["today"], [])
        self.ledger.disable("amd")
        response = self.request("/setup/amd-backup", {"enabled": True})
        self.assertEqual(response.status, 409)
        response.read()
        self.assertNotIn("amd", self.ledger.profiles())

    def test_model_menu_reads_live_ids_and_saves_a_tested_amd_preference(self):
        self.ledger.save_profile(Profile("amd", "Qwen3.8-27B", False))
        self.upstream.catalog = [
            {"id": "DeepSeek-V4.1-Flash"},
            {"id": "embed-fixture", "type": "embedding"},
            {"id": "fixture-api-key"},
            {"id": "not a model id"},
        ]
        endpoint = f"http://127.0.0.1:{self.upstream.server_port}/v1/chat/completions"
        provider = replace(PROVIDERS["amd"], endpoint=endpoint)
        with patch.dict(PROVIDERS, {"amd": provider}), patch(
            "demiurge.onboarding.stored_key", return_value="fixture-api-key",
        ), patch("demiurge.router.stored_key", return_value="fixture-api-key"):
            response = self.request("/setup/models?provider=amd")
            data = json.loads(response.read())
            self.assertEqual(data["source"], "provider")
            self.assertEqual(data["models"], [
                {"id": "Qwen3.8-27B", "reasoning": []},
                {"id": "DeepSeek-V4.1-Flash", "reasoning": ["low", "high"]},
            ])
            self.assertEqual(self.ledger.status()["today"], [])

            choice = {"provider": "amd", "model": "DeepSeek-V4.1-Flash", "reasoning": "high"}
            data = json.loads(self.request("/setup/model", choice).read())
            self.assertEqual(data, {"model": "DeepSeek-V4.1-Flash", "reasoning": "high"})
            self.assertEqual(self.upstream.received["reasoning_effort"], "high")
            self.assertEqual(self.ledger.profiles()["amd"], Profile("amd", "DeepSeek-V4.1-Flash", False, "high"))
            self.assertEqual(self.request("/setup/model", choice).status, 200)
            self.assertEqual(self.ledger.status()["today"][0]["attempts"], 1)

            query = {"model": "demiurge/amd", "messages": [{"role": "user", "content": "Hola"}]}
            reply = self.request("/v1/chat/completions", query)
            self.assertEqual(reply.status, 200)
            reply.read()
            self.assertEqual(self.upstream.received["reasoning_effort"], "high")
            self.assertEqual(self.ledger.status()["today"][0]["attempts"], 2)

            invalid = self.request("/setup/model", {**choice, "model": "Qwen3.8-27B"})
            self.assertEqual(invalid.status, 400)
            invalid.read()
            self.assertEqual(self.ledger.status()["today"][0]["attempts"], 2)

    def test_nvidia_thinking_toggle_is_model_specific_and_rejected_changes_do_not_save(self):
        model = "nvidia/nemotron-3-ultra-550b-a55b"
        endpoint = f"http://127.0.0.1:{self.upstream.server_port}"
        provider = replace(PROVIDERS["nvidia"], endpoint=endpoint + "/v1/chat/completions")
        self.ledger.save_profile(Profile("nvidia", model, True))
        choice = {"provider": "nvidia", "model": model, "reasoning": "off"}
        with patch("demiurge.onboarding.stored_key", return_value="fixture-api-key"):
            with patch.dict(PROVIDERS, {"nvidia": provider}):
                data = json.loads(self.request("/setup/model", choice).read())
                self.assertEqual(data["reasoning"], "off")
                self.assertEqual(self.upstream.received["chat_template_kwargs"], {"enable_thinking": False})
                self.assertNotIn("reasoning_effort", self.upstream.received)
                medium = self.request("/setup/model", {**choice, "reasoning": "medium"})
                self.assertEqual(medium.status, 200)
                medium.read()
                self.assertEqual(self.upstream.received["chat_template_kwargs"], {
                    "enable_thinking": True, "medium_effort": True,
                })
            with patch.dict(PROVIDERS, {"nvidia": replace(provider, endpoint=endpoint + "/limited")}):
                failed = self.request("/setup/model", {**choice, "reasoning": "on"})
                self.assertEqual(failed.status, 429)
                failed.read()
        self.assertEqual(self.ledger.profiles()["nvidia"].reasoning, "medium")

    def test_dashboard_changes_automatically_and_pauses_a_limited_provider(self):
        self.ledger.disable("ollama")
        self.ledger.save_profile(Profile("openrouter", "openrouter/free", True))
        self.ledger.save_profile(Profile("groq", "openai/gpt-oss-20b", True))
        self.proxy.fallback = True
        base = f"http://127.0.0.1:{self.upstream.server_port}"
        selected = {
            "openrouter": replace(PROVIDERS["openrouter"], endpoint=base + "/limited"),
            "groq": replace(PROVIDERS["groq"], endpoint=base + "/chat"),
        }
        query = {"messages": [{"role": "user", "content": "Prueba"}], "model": "demiurge/auto"}
        with patch.dict(PROVIDERS, selected), patch("demiurge.router.stored_key", return_value="fixture-api-key"):
            for _ in range(2):
                response = self.request("/v1/chat/completions", query)
                self.assertEqual(response.status, 200)
                self.assertEqual(response.getheader("X-Demiurge-Provider"), "groq")
                response.read()
        usage = {row["provider"]: row for row in self.ledger.status()["today"]}
        self.assertEqual(usage["openrouter"]["attempts"], 1)
        self.assertEqual(usage["groq"]["attempts"], 2)
        self.assertEqual(self.ledger.status()["paused"][0]["provider"], "openrouter")

    def test_amd_connection_sends_one_short_query_and_stays_direct(self):
        endpoint = f"http://127.0.0.1:{self.upstream.server_port}/chat"
        provider = replace(PROVIDERS["amd"], endpoint=endpoint)
        with patch.dict(PROVIDERS, {"amd": provider}), patch("demiurge.onboarding.system_vault"), patch(
            "demiurge.onboarding.save_key",
        ) as vault:
            result = self.request(
                "/setup/connect", {"provider": "amd", "key": "fixture-api-key", "model": "Qwen3.8-27B"},
            )
            data = json.loads(result.read())
            self.assertEqual(result.status, 200)
            self.assertFalse(data["profile"]["delegate"])
            self.assertNotIn("fixture-api-key", json.dumps(data))
            vault.assert_called_once_with(provider, "fixture-api-key")
        self.assertEqual(self.upstream.received["messages"], [{"role": "user", "content": "Responde solo con OK."}])
        self.assertEqual(self.upstream.received["max_tokens"], 96)
        self.assertEqual(self.ledger.status()["today"][0]["attempts"], 1)

    def test_amd_retries_one_502_before_streaming(self):
        endpoint = f"http://127.0.0.1:{self.upstream.server_port}/tokenlab-temporary"
        provider = replace(PROVIDERS["amd"], endpoint=endpoint)
        self.upstream.tokenlab_failure = (502, "3")
        self.upstream.release.set()
        self.ledger.save_profile(Profile("amd", "Qwen3.8-27B", False))
        tick = time.time()

        def advance(seconds):
            nonlocal tick
            tick += seconds

        query = {"model": "demiurge/amd", "messages": [{"role": "user", "content": "Prueba"}], "stream": True}
        with (
            patch.dict(PROVIDERS, {"amd": provider}),
            patch("demiurge.router.stored_key", return_value="fixture-key"),
            patch("demiurge.ledger.time") as clock,
            patch("demiurge.router.time.sleep", side_effect=advance) as wait,
        ):
            clock.time.side_effect = lambda: tick
            response = self.request("/v1/chat/completions", query)
            self.assertEqual(response.status, 200)
            self.assertIn(b"Hola", response.read())
            wait.assert_called_once_with(3)
        with self.ledger.connect() as db:
            attempts = db.execute("SELECT outcome FROM attempts WHERE provider='amd' ORDER BY id").fetchall()
        self.assertEqual(attempts, [("error",), ("ok",)])

    def test_amd_preserves_a_long_retry_after_when_reconnecting(self):
        endpoint = f"http://127.0.0.1:{self.upstream.server_port}/tokenlab-temporary"
        provider = replace(PROVIDERS["amd"], endpoint=endpoint)
        self.upstream.tokenlab_failure = (503, "120")
        payload = {"provider": "amd", "key": "fixture-api-key", "model": "Qwen3.8-27B"}
        with patch.dict(PROVIDERS, {"amd": provider}), patch("demiurge.onboarding.system_vault"), patch(
            "demiurge.onboarding.save_key",
        ) as vault:
            response = self.request("/setup/connect", payload)
            self.assertEqual((response.status, response.getheader("Retry-After")), (503, "120"))
            response.read()
            response = self.request("/setup/connect", payload)
            self.assertEqual(response.status, 503)
            self.assertGreaterEqual(int(response.getheader("Retry-After")), 119)
            response.read()
            vault.assert_not_called()
        self.assertEqual(self.ledger.status()["today"][0]["attempts"], 1)

    def test_groq_success_reports_the_limit_before_the_next_request(self):
        self.ledger.disable("ollama")
        self.ledger.save_profile(Profile("groq", "openai/gpt-oss-20b", True))
        self.ledger.save_profile(Profile("gemini", "gemini-flash", True))
        self.proxy.fallback = True
        base = f"http://127.0.0.1:{self.upstream.server_port}"
        selected = {
            "groq": replace(PROVIDERS["groq"], endpoint=base + "/last-request"),
            "gemini": replace(PROVIDERS["gemini"], endpoint=base + "/chat"),
        }
        query = {"messages": [{"role": "user", "content": "Pregunta privada"}], "model": "demiurge/auto"}
        with patch.dict(PROVIDERS, selected), patch("demiurge.router.stored_key", return_value="fixture-api-key"):
            first = self.request("/v1/chat/completions", query)
            self.assertEqual(first.getheader("X-Demiurge-Provider"), "groq")
            first.read()
            second = self.request("/v1/chat/completions", query)
            self.assertEqual(second.getheader("X-Demiurge-Provider"), "gemini")
            header = second.getheader("X-Demiurge-Route")
            steps = json.loads(header)
            self.assertEqual([step["decision"] for step in steps], ["skipped", "answered"])
            self.assertEqual(steps[0]["reason"], "reported_quota")
            self.assertNotIn("Pregunta privada", header)
            self.assertNotIn("fixture-api-key", header)
            second.read()
        status = self.ledger.status()
        self.assertEqual(status["paused"][0]["source"], "provider_response")
        self.assertEqual(sum(entry["attempts"] for entry in status["today"]), 2)

    def test_rehearsal_runs_without_changing_live_profiles_or_usage(self):
        path = "/setup/rehearsal?exercise=announced"
        self.assertEqual(self.request(path, authorized=False).status, 401)
        response = self.request(path)
        data = json.loads(response.read())
        self.assertEqual(data["simulated_requests"], 1)
        self.assertEqual(data["real_requests"], 0)
        self.assertEqual(data["route"][0]["reason"], "reported_quota")
        self.assertEqual(self.ledger.status()["today"], [])

    def test_free_opencode_is_informative_and_never_accepts_a_key(self):
        response = self.request("/setup/connect", {"provider": "opencode", "key": "example"})
        self.assertEqual(response.status, 400)
        self.assertEqual(self.ledger.status()["today"], [])

    def test_client_config_in_the_dashboard_has_no_credentials_and_requires_local_access(self):
        path = "/setup/mcp-config?client=codex"
        self.assertEqual(self.request(path, authorized=False).status, 401)
        response = self.request(path)
        self.assertEqual(response.status, 200)
        content = json.loads(response.read())["content"]
        self.assertIn("[mcp_servers.demiurge]", content)
        self.assertIn("tool_timeout_sec = 200", content)
        self.assertNotIn(LOCAL_KEY, content)
        self.assertEqual(self.request("/setup/mcp-config?client=unknown").status, 400)

    def test_prompt_is_preserved_and_tool_requests_are_rejected(self):
        prompt = "A\n\nB\n"
        request = {"messages": [{"role": "user", "content": prompt}], "model": "demiurge/ollama"}
        rejected = self.request("/v1/chat/completions", {**request, "tools": []})
        self.assertEqual(rejected.status, 400)
        self.assertEqual(self.ledger.status()["today"], [])
        response = self.request("/v1/chat/completions", request)
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(response.read())["usage"]["total_tokens"], 10)
        self.assertEqual(self.upstream.received["messages"][0]["content"], prompt)

    def test_first_chunk_precedes_end_of_upstream(self):
        query = {"input": "Hola", "stream": True}
        response = self.request("/v1/responses", query)
        self.assertEqual(response.status, 200)
        prefix = b""
        while b'"delta": "Hola"' not in prefix:
            line = response.readline()
            self.assertTrue(line)
            prefix += line
        self.upstream.release.set()
        rest = response.read()
        self.assertIn(b"response.completed", rest)
        self.assertIn(b'Hola mundo', rest)

    def test_interruption_uses_error_event_instead_of_success(self):
        self.upstream.interrupt = True
        self.upstream.release.set()
        response = self.request("/v1/messages", {"messages": [{"role": "user", "content": "Hola"}], "stream": True})
        result = response.read()
        self.assertIn(b"event: error", result)
        self.assertNotIn(b"event: message_stop", result)
        self.assertEqual(self.ledger.status()["today"][0]["failed"], 1)

    def test_nvidia_eof_without_done_does_not_complete_or_repeat(self):
        endpoint = f"http://127.0.0.1:{self.upstream.server_port}/without-done"
        provider = replace(PROVIDERS["nvidia"], endpoint=endpoint)
        self.ledger.save_profile(Profile("nvidia", provider.model, True))
        self.upstream.release.set()
        with patch.dict(PROVIDERS, {"nvidia": provider}), patch(
            "demiurge.router.stored_key", return_value="fixture-key",
        ):
            response = self.request("/v1/responses", {"model": "demiurge/nvidia", "input": "Hola", "stream": True})
            result = response.read()
        self.assertIn(b'"delta": "Hola"', result)
        self.assertIn(b"event: error", result)
        self.assertNotIn(b"response.completed", result)
        usage = self.ledger.status()["today"][0]
        self.assertEqual((usage["attempts"], usage["failed"], usage["completed"]), (1, 1, 0))

    def test_openai_and_anthropic_sdk_text_and_streaming(self):
        try:
            from openai import OpenAI
            from anthropic import Anthropic
        except ImportError:
            self.skipTest("Install openai and anthropic to verify official clients.")
        self.upstream.release.set()
        messages = [{"role": "user", "content": "Hola"}]
        common = {"model": "demiurge/ollama"}
        with OpenAI(base_url=self.url + "/v1", api_key=LOCAL_KEY, max_retries=0) as client:
            result = client.chat.completions.create(**common, messages=messages)
            self.assertEqual(result.choices[0].message.content, "Hola mundo")
            with client.chat.completions.create(**common, messages=messages, stream=True) as stream:
                fragments = [event.choices[0].delta.content or "" for event in stream if event.choices]
            self.assertEqual("".join(fragments), "Hola mundo")
            result = client.responses.create(**common, input="Hola")
            self.assertEqual(result.output_text, "Hola mundo")
            with client.responses.stream(**common, input="Hola") as stream:
                fragments = [event.delta for event in stream if event.type == "response.output_text.delta"]
                self.assertEqual(stream.get_final_response().output_text, "Hola mundo")
            self.assertEqual("".join(fragments), "Hola mundo")
        with Anthropic(base_url=self.url, api_key=LOCAL_KEY, max_retries=0) as client:
            arguments = {**common, "messages": messages, "max_tokens": 128}
            self.assertEqual(client.messages.create(**arguments).content[0].text, "Hola mundo")
            with client.messages.stream(**arguments) as stream:
                self.assertEqual("".join(stream.text_stream), "Hola mundo")
                self.assertEqual(stream.get_final_message().usage.output_tokens, 2)

    def test_authorized_image_is_consumed_once(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory, "sample.png")
            image.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
            token = authorize_image(self.ledger, "ollama", image, "test-vision")
            self.assertEqual(inspect_image(self.ledger, token, "Describe la imagen").text, "Hola mundo")
            parts = self.upstream.received["messages"][0]["content"]
            self.assertTrue(parts[1]["image_url"]["url"].startswith("data:image/png;base64,"))
            with self.assertRaisesRegex(ProviderError, "ya se usó"):
                inspect_image(self.ledger, token, "Repite")


class ReleaseTests(unittest.TestCase):
    def test_work_plugin_configures_local_stdio_without_overwriting_other_catalogs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = prepare_work_plugin(root)
            config = json.loads(catalog.read_text(encoding="utf-8"))
            entry, = config["plugins"]
            plugin = root / entry["source"]["path"]
            manifest = json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))
            mcp = json.loads((plugin / "mcp.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["name"], entry["name"])
            self.assertEqual(mcp["mcpServers"]["demiurge"], {
                "type": "stdio", "command": sys.executable, "args": ["-m", "demiurge", "mcp"],
            })
            self.assertEqual(prepare_work_plugin(root), catalog)
            old = {**manifest, "version": "0.0.0-beta.1"}
            (plugin / "plugin.json").write_text(json.dumps(old), encoding="utf-8")
            self.assertEqual(prepare_work_plugin(root), catalog)
            self.assertEqual(json.loads((plugin / "plugin.json").read_text(encoding="utf-8")), manifest)
            self.assertEqual(json.loads((plugin / "mcp.json").read_text(encoding="utf-8")), mcp)
            catalog.write_text('{"name": "otro-catalogo"}', encoding="utf-8")
            with self.assertRaises(FileExistsError):
                prepare_work_plugin(root)
            self.assertEqual(json.loads(catalog.read_text(encoding="utf-8")), {"name": "otro-catalogo"})

    def test_chatgpt_preview_exposes_only_guides_over_mcp_http(self):
        try:
            import httpx
            from mcp import ClientSession
            from mcp.client.streamable_http import streamable_http_client
        except ImportError:
            self.skipTest("Install the optional MCP extra to test Streamable HTTP.")
        from demiurge.mcp_server import create_chatgpt_preview

        async def check():
            app = create_chatgpt_preview().streamable_http_app()
            url = "http://127.0.0.1:8001/mcp"
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http:
                    async with streamable_http_client(url, http_client=http) as (reader, writer, _):
                        async with ClientSession(reader, writer) as mcp:
                            await mcp.initialize()
                            listing = await mcp.list_tools()
                            self.assertEqual({tool.name for tool in listing.tools}, {
                                "provider_guide", "development_guide",
                            })
                            self.assertTrue(all(tool.annotations.readOnlyHint for tool in listing.tools))
                            rehearsal = await mcp.call_tool("provider_guide", {"exercise": "announced"})
                            self.assertFalse(rehearsal.isError)
                            self.assertIn('"real_requests": 0', rehearsal.content[0].text)
                            guide = await mcp.call_tool("development_guide", {"goal": "Hacer un sitio web"})
                            self.assertFalse(guide.isError)
                            self.assertEqual(guide.structuredContent["external_requests"], 0)
                            guide = await mcp.call_tool("development_guide", {
                                "goal": "Comprobar que se guarda un registro",
                                "scope": "web_test",
                            })
                            self.assertFalse(guide.isError)
                            self.assertEqual(guide.structuredContent["guide"], "web_test")
                            self.assertEqual(guide.structuredContent["external_requests"], 0)

        asyncio.run(check())

    def test_nvidia_waits_for_network_without_repeating_on_timeout(self):
        with patch("demiurge.client.build_opener") as build:
            open_request = build.return_value.open
            open_request.side_effect = URLError(TimeoutError("private transport detail"))
            with self.assertRaisesRegex(ProviderError, "180 segundos") as failure:
                ask(PROVIDERS["nvidia"], None, "Prueba", 96, "fixture-api-key")
            open_request.assert_called_once()
            self.assertEqual(open_request.call_args.kwargs["timeout"], 180)
        error = failure.exception
        self.assertEqual((error.status, error.reason, error.upstream), (504, "provider_timeout", False))
        self.assertNotIn("private transport detail", str(error))

    def test_amd_timeout_reports_the_wait_without_leaking_network_details(self):
        provider = PROVIDERS["amd"]
        with patch("demiurge.client.build_opener") as build:
            open_request = build.return_value.open
            open_request.side_effect = URLError(TimeoutError("private transport detail"))
            with self.assertRaisesRegex(ProviderError, "180 segundos") as failure:
                retry_token_lab("amd", lambda: ask(provider, None, "Prueba", 96, "fixture-api-key"))
            open_request.assert_called_once()
            self.assertEqual(open_request.call_args.kwargs["timeout"], 180)
        error = failure.exception
        self.assertEqual((error.status, error.reason, error.upstream), (504, "provider_timeout", False))
        self.assertNotIn("private transport detail", str(error))

    def test_quota_signal_is_provider_specific_and_requires_a_valid_reset_window(self):
        headers = {"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "2m59.56s"}
        self.assertAlmostEqual(groq_reset_when_empty(headers), 179.56)
        for malformed in ("-5s", "999999h", "5", "mañana", "3m???"):
            self.assertIsNone(groq_reset_when_empty({**headers, "x-ratelimit-reset-requests": malformed}))
        self.assertIsNone(groq_reset_when_empty({**headers, "x-ratelimit-remaining-requests": "1"}))
        self.assertIsNone(groq_reset_when_empty({"x-ratelimit-remaining-tokens": "0"}))

    def test_rehearsal_differentiates_rejection_and_an_avoided_request(self):
        for exercise, requests, route in (
            ("available", 1, ["answered"]),
            ("limit", 2, ["failed", "answered"]),
            ("announced", 1, ["skipped", "answered"]),
            ("exhausted", 2, ["failed", "failed"]),
        ):
            with self.subTest(exercise=exercise):
                result = simulate_route(exercise)
                self.assertEqual(result["simulated_requests"], requests)
                self.assertEqual(result["real_requests"], 0)
                self.assertEqual([step["decision"] for step in result["route"]], route)
                self.assertEqual(bool(result["reply"]), exercise != "exhausted")

    def test_signup_guide_has_official_links_and_no_form_or_script(self):
        body = render_page()
        self.assertEqual(body.count('class="provider"'), len(SIGNUP_PROVIDERS))
        for provider_id in SIGNUP_PROVIDERS:
            self.assertIn(f'href="{PROVIDERS[provider_id].site}"', body)
        self.assertIn(f'href="{PROVIDERS["amd"].reference}"', body)
        self.assertNotIn(PROVIDERS["openai"].site, body)
        self.assertNotIn(PROVIDERS["vertex"].site, body)
        self.assertNotIn("<form", body)
        self.assertNotIn("<script", body)
    def test_auto_fallback_uses_the_next_destination_after_transient_error(self):
        profiles = [Profile("ollama", "qwen-test", True), Profile("openrouter", "openrouter/free", True)]
        query = parse_request("chat", {"messages": [{"role": "user", "content": "Prueba"}]})
        expected = Reply("Segundo destino", 12, 8)
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory))
            with patch("demiurge.proxy.run_chat", side_effect=[ProviderError("Límite", 429), expected]) as sent:
                self.assertEqual(run_auto(ledger, profiles, query), (profiles[1], expected))
                self.assertEqual([call.args[1].provider for call in sent.call_args_list], ["ollama", "openrouter"])

    def test_retries_respect_server_wait_and_skip_unconfirmed_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory))
            args = (ledger, "ollama", "qwen-test", "Prueba", 32, None, 2)
            expected = Reply("Listo", 12, 8)
            with patch("demiurge.router.time.sleep") as sleep:
                with patch("demiurge.router.request", side_effect=[
                    ProviderError("Límite", 429, "3", upstream=True), expected,
                ]) as sent:
                    self.assertEqual(request_with_retries(*args), expected)
                    self.assertEqual(sent.call_count, 2)
                    sleep.assert_called_once_with(3)
                for error in (ProviderError("Sin conexión"), ProviderError("Límite", 429, "30", upstream=True)):
                    with patch("demiurge.router.request", side_effect=error) as sent:
                        with self.assertRaises(ProviderError):
                            request_with_retries(*args)
                        sent.assert_called_once()

    def test_cross_review_uses_at_most_two_distinct_providers_and_sends_little_context(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory))
            ledger.save_profile(Profile("ollama", "modelo-1", True))
            ledger.save_profile(Profile("openrouter", "openrouter/free", True))
            messages = [{"role": "user", "content": "Historial"}, {"role": "user", "content": "Pregunta actual"}]
            with patch("demiurge.router.complete_profile", side_effect=[
                Reply("Borrador", 14, 12), Reply("Corrección", 16, 11),
            ]) as send:
                results = cross_review(ledger, messages, max_tokens=150)
            self.assertEqual([item["provider"] for item in results], ["ollama", "openrouter"])
            self.assertEqual([call.args[3] for call in send.call_args_list], [75, 75])
            reviewer = send.call_args_list[1].args[2][1]["content"]
            self.assertEqual(json.loads(reviewer), {"pregunta": "Pregunta actual", "respuesta_a_revisar": "Borrador"})

    def test_client_configs_keep_the_executable_path_and_args(self):
        for client in CLIENTS:
            config = client_config(client, "C:\\Program Files\\Python\\python.exe")
            self.assertIn("Program Files", config)
            self.assertIn('"mcp"', config)
            if client != "codex":
                json.loads(config)
            else:
                self.assertIn("[mcp_servers.demiurge]", config)

    def test_bundle_contains_only_runtime_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory, "demiurge.mcpb")
            pack_mcpb(artifact)
            repeated = Path(directory, "repeated.mcpb")
            pack_mcpb(repeated)
            self.assertEqual(artifact.read_bytes(), repeated.read_bytes())
            with ZipFile(artifact) as archive:
                self.assertIsNone(archive.testzip())
                manifest = json.loads(archive.read("manifest.json"))
                self.assertEqual(manifest["server"]["type"], "uv")
                entry_point = manifest["server"]["entry_point"]
                self.assertIn(entry_point, archive.namelist())
                self.assertEqual(manifest["user_config"]["project_folder"]["type"], "directory")
                self.assertFalse(manifest["user_config"]["project_folder"]["required"])
                self.assertEqual(manifest["server"]["mcp_config"], {
                    "command": "uv",
                    "args": ["run", "--directory", "${__dirname}", entry_point, "${user_config.project_folder}"],
                })
                self.assertIn("src/demiurge/web/index.html", archive.namelist())
                self.assertFalse(any(".env" in name or ".sqlite" in name for name in archive.namelist()))

    def test_fixed_port_reports_conflict_without_announcing_a_server_or_printing_a_key(self):
        with tempfile.TemporaryDirectory() as directory, socket.create_server(("127.0.0.1", 0)) as occupied:
            port = occupied.getsockname()[1]
            environment = {**os.environ, "DEMIURGE_HOME": directory, "DEMIURGE_PROXY_KEY": LOCAL_KEY}
            for command, option in (("start", []), ("remote", []), ("serve", ["--daemon"])):
                with self.subTest(command=command):
                    process = subprocess.run(
                        [sys.executable, "-X", "utf8", "-m", "demiurge", command, "--port", str(port), *option],
                        env=environment, capture_output=True, encoding="utf-8", timeout=12,
                    )
                    self.assertEqual(process.returncode, 1, process.stderr)
                    self.assertEqual(process.stdout, "")
                    self.assertIn(f"El puerto local {port} está ocupado o reservado", process.stderr)
                    self.assertNotIn(LOCAL_KEY, process.stderr)

    def test_codex_cache_and_reasoning_are_not_counted_twice(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for session, cached in (("base", 30), ("opt", 60)):
                events = [
                    {"type": "thread.started", "thread_id": session},
                    {"type": "turn.completed", "usage": {
                        "input_tokens": 100, "cached_input_tokens": cached,
                        "output_tokens": 20, "reasoning_output_tokens": 10,
                    }},
                ]
                (folder / f"{session}.jsonl").write_text(
                    "\n".join(json.dumps(event) for event in events), encoding="utf-8-sig",
                )
            manifest = {
                "version": 1, "agent": "codex", "model": "example-model", "pairs": [{
                    "id": "pair", "baseline": {"result": "base.jsonl", "tests_passed": True, "auxiliary": []},
                    "optimized": {"result": "opt.jsonl", "tests_passed": True, "auxiliary": []},
                }],
            }
            path = folder / "manifest.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            report = compare_manifest(path)
            self.assertIn("Entrada sin caché: 40", report)
            self.assertEqual(report.count("Tokens totales: 120"), 2)


class ToolProfileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ledger = Ledger(Path(directory.name))

    def test_core_profile_keeps_the_main_flow_and_removes_advanced_tools(self):
        server = create_server(self.ledger, lambda: "ok", tool_profile="core")
        names = {tool.name for tool in asyncio.run(server.list_tools())}
        self.assertIn("provider_guide", names)
        self.assertIn("open_setup", names)
        self.assertIn("subagent_prepare", names)
        self.assertNotIn("acceptance_check", names)
        self.assertNotIn("drift_score", names)
        self.assertNotIn("swarm_step", names)

    def test_minimal_profile_keeps_beginner_verification_and_delegation(self):
        server = create_server(self.ledger, lambda: "ok", tool_profile="minimal")
        names = {tool.name for tool in asyncio.run(server.list_tools())}
        self.assertIn("development_guide", names)
        self.assertIn("agent_check", names)
        self.assertIn("send_delegation", names)
        self.assertIn("subagent_submit", names)
        self.assertNotIn("learning_memory", names)
        self.assertNotIn("research_method", names)
        self.assertNotIn("swarm_create", names)

    def test_unknown_profile_falls_back_to_the_full_toolset(self):
        server = create_server(self.ledger, lambda: "ok", tool_profile="unknown")
        names = {tool.name for tool in asyncio.run(server.list_tools())}
        self.assertIn("swarm_step", names)
        self.assertIn("drift_score", names)
