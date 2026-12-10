"""Authenticated loopback API for the three text protocols."""

import errno
import hmac
import http.client
import json
import os
import secrets
import socket
import socketserver
import sqlite3
import subprocess
import sys
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from itertools import chain
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from .catalog import MODEL_MENU_PROVIDERS, PROVIDERS, model_reasoning_options
from .client import ProviderError, Reply, provider_response, stream_deltas
from .integration import CLIENTS, client_config
from .ledger import Ledger, Profile
from .onboarding import change_model, connect_provider, model_catalog
from .rehearsal import simulate_route
from .router import complete_profile, cross_review, delegated_profiles, profile_attempt, retry_token_lab, route_profiles
from .web_ui import render_key_setup, render_page
from .wire import PATHS, Encoder, Request, parse_request

KEY_ENV = "DEMIURGE_PROXY_KEY"
MAX_BODY = 256 * 1024
ALIASES = ("demiurge/auto", "demiurge/code", "demiurge/reasoning")
LOCAL_UI_IDLE_TIMEOUT = 20 * 60
SETUP_PORT_FILE = "setup-port.txt"
PANEL_STATE_FILE = "panel-state.json"
PANEL_LOCK_FILE = "panel.lock"
PANEL_BOOT_LOCK_FILE = "panel-boot.lock"
PANEL_APP = "demiurge-mcp"
PANEL_START_TIMEOUT = 8.0
ASSETS = {
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/portable.css": ("portable.css", "text/css"),
    "/portable.js": ("portable.js", "text/javascript"),
}
PASSIVE_GET_PATHS = frozenset({"/health", "/panel/activity", *ASSETS})


@dataclass(frozen=True)
class PanelEndpoint:
    """Address of the single local panel service."""

    url: str
    port: int
    token: str
    instance_id: str
    reused: bool


def setup_port_path(directory: Path | None = None) -> Path:
    """Location of the stored local setup port, shared by the MCP and the CLI."""
    return (directory or Ledger.default_directory()) / SETUP_PORT_FILE


def read_setup_port(directory: Path | None = None) -> int | None:
    path = setup_port_path(directory)
    try:
        raw = path.read_text(encoding="ascii").strip()
        port = int(raw)
    except (OSError, ValueError):
        return None
    return port if 1 <= port <= 65535 else None


def save_setup_port(port: int, directory: Path | None = None) -> None:
    path = setup_port_path(directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(port), encoding="ascii")


def panel_state_path(directory: Path | None = None) -> Path:
    return (directory or Ledger.default_directory()) / PANEL_STATE_FILE


def panel_lock_path(directory: Path | None = None) -> Path:
    return (directory or Ledger.default_directory()) / PANEL_LOCK_FILE


def read_panel_state(directory: Path | None = None) -> dict | None:
    path = panel_state_path(directory)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("app") != PANEL_APP:
        return None
    try:
        port = int(data["port"])
        token = str(data["token"])
        instance_id = str(data["instance_id"])
        pid = int(data.get("pid", 0))
    except (KeyError, TypeError, ValueError):
        return None
    if not 1 <= port <= 65535 or not token or not instance_id:
        return None
    return {**data, "app": PANEL_APP, "port": port, "token": token,
            "instance_id": instance_id, "pid": pid}


def write_panel_state(state: dict, directory: Path | None = None) -> None:
    path = panel_state_path(directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(state, ensure_ascii=False))
    if os.name != "nt":
        os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def clear_panel_state(directory: Path | None = None, instance_id: str | None = None) -> None:
    state = read_panel_state(directory)
    if state is None or (instance_id is not None and state["instance_id"] != instance_id):
        return
    try:
        panel_state_path(directory).unlink()
    except OSError:
        pass


def _lock_handle(handle) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(handle.fileno(), 0, os.SEEK_SET)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock_handle(handle) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(handle.fileno(), 0, os.SEEK_SET)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def acquire_file_lock(path: Path, timeout: float = 0.0):
    """Take an exclusive, non-blocking lock on a file, or return None."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = path.open("a+b")
    except OSError:
        return None
    try:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            if _lock_handle(handle):
                return handle
            if time.monotonic() >= deadline:
                handle.close()
                return None
            time.sleep(0.05)
    except OSError:
        handle.close()
        return None


def release_file_lock(handle) -> None:
    if handle is not None:
        _unlock_handle(handle)
        handle.close()


def panel_is_locked(directory: Path | None = None) -> bool:
    """True when a Demiurge panel process holds the lifetime lock."""
    path = panel_lock_path(directory)
    if not path.exists():
        return False
    handle = acquire_file_lock(path, timeout=0)
    if handle is None:
        return True
    release_file_lock(handle)
    return False


def probe_panel(port: int, timeout: float = 0.6) -> dict | None:
    """Read the public /health signature of a live panel, without its key."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request("GET", "/health")
        response = connection.getresponse()
        if response.status != 200:
            return None
        data = json.loads(response.read(4096))
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        connection.close()
    if not isinstance(data, dict) or data.get("app") != PANEL_APP:
        return None
    return data


def local_key() -> str:
    return os.environ.get(KEY_ENV, "")


def checked_key(key: str) -> bytes:
    if not key.isascii() or len(key) < 24 or not all(32 < ord(char) < 127 for char in key):
        raise ProviderError(f"Genera una clave local con demiurge proxy-key y asígnala a {KEY_ENV}.", 400)
    return key.encode("ascii")


def local_bind_error(port: int, error: OSError) -> OSError | ProviderError:
    if port and (error.errno in {errno.EADDRINUSE, errno.EACCES} or getattr(error, "winerror", None) in {10013, 10048}):
        return ProviderError(
            f"El puerto local {port} está ocupado o reservado. Para abrir el panel, inicia Demiurge sin fijar un puerto. "
            "Para un cliente HTTP, elige otro puerto o usa 0 si puedes usar la dirección que se muestre.", 409,
        )
    return error


def candidates(ledger: Ledger, query: Request) -> list[Profile]:
    profiles = delegated_profiles(ledger)
    if query.model in ALIASES:
        if not profiles:
            raise ProviderError("Conecta un proveedor para habilitar el modo automático.", 503)
        return profiles[:1]
    if query.model in {"demiurge/council", "demiurge/review"}:
        if query.stream or len(profiles) < 2:
            raise ProviderError("El Consejo usa dos destinos habilitados y una respuesta sin streaming.", 400)
        return profiles[:2]
    explicit = profiles.copy()
    amd = ledger.profiles().get("amd")
    if amd and not amd.delegate:
        explicit.append(amd)
    matched = [profile for profile in explicit if query.model == f"demiurge/{profile.provider}"]
    if not matched:
        raise ProviderError("Modelo local desconocido. Consulta GET /v1/models.", 404)
    return matched


def run_chat(ledger: Ledger, profile: Profile, query: Request) -> Reply:
    return complete_profile(ledger, profile, query.messages, query.max_tokens)


def run_auto(ledger: Ledger, profiles: list[Profile], query: Request, trace: list[dict] | None = None
             ) -> tuple[Profile, Reply]:
    return route_profiles(profiles, lambda profile: run_chat(ledger, profile, query),
                          trace if trace is not None else [])


def run_council(ledger: Ledger, profiles: list[Profile], query: Request) -> Reply:
    def one(profile: Profile) -> tuple[str, Reply | None]:
        label = PROVIDERS[profile.provider].name
        try:
            reply = run_chat(ledger, profile, query)
            return f"{label}\n{reply.text}", reply
        except ProviderError as exc:
            return f"{label}\nNo disponible. {exc}", None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(one, profiles))
    replies = [reply for _, reply in outcomes if reply is not None]
    if not replies:
        raise ProviderError("Los dos proveedores del Consejo devolvieron un error.")
    all_reported = len(replies) == len(profiles)
    return Reply(
        "\n\n".join(text for text, _ in outcomes),
        sum(r.input_tokens for r in replies) if all_reported and all(r.input_tokens is not None for r in replies) else None,
        sum(r.output_tokens for r in replies) if all_reported and all(r.output_tokens is not None for r in replies) else None,
        "length" if any(reply.finish_reason == "length" for reply in replies) else "stop",
    )


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Demiurge"
    sys_version = ""

    def setup(self) -> None:
        self.request.settimeout(15)
        super().setup()

    def log_message(self, *_args) -> None:
        pass

    def headers_for(self, status: int, content_type: str, length: int | None = None,
                    retry_after: str | None = None, provider: str | None = None,
                    route: list[dict] | None = None, cookie: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'")
        if retry_after is not None and retry_after.isdecimal() and len(retry_after) < 10:
            self.send_header("Retry-After", retry_after)
        if length is not None:
            self.send_header("Content-Length", str(length))
        if provider:
            self.send_header("X-Demiurge-Provider", provider)
        if route:
            self.send_header("X-Demiurge-Route", json.dumps(route, separators=(",", ":")))
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.close_connection = True

    def json_response(self, status: int, payload: dict, retry_after: str | None = None,
                      provider: str | None = None, route: list[dict] | None = None) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.headers_for(status, "application/json; charset=utf-8", len(data), retry_after, provider, route)
        self.wfile.write(data)

    def error_response(self, error: ProviderError, api: str | None = None, route: list[dict] | None = None) -> None:
        code = {
            400: "invalid_request_error", 401: "authentication_error", 403: "permission_error",
            404: "not_found_error", 429: "rate_limit_error",
        }.get(error.status, "api_error")
        body = {"error": {"message": str(error), "type": code}}
        if api == "messages":
            body["type"] = "error"
        self.json_response(error.status, body, error.retry_after, route=route)

    def validate_local(self) -> None:
        port = self.server.server_port
        host = self.headers.get("Host", "").lower()
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            allowed.update({"127.0.0.1", "localhost"})
        origin = self.headers.get("Origin")
        if host not in allowed or (origin is not None and origin != f"http://{host}"):
            raise ProviderError("Utiliza la dirección local que muestra Demiurge.", 403)

    def authenticate(self) -> None:
        bearer = self.headers.get("Authorization", "")
        supplied = bearer[7:] if bearer.startswith("Bearer ") else self.headers.get("x-api-key", "")
        if not supplied and self.server.setup_only:
            cookies = SimpleCookie()
            try:
                cookies.load(self.headers.get("Cookie", ""))
            except CookieError:
                pass
            session = cookies.get("demiurge_session")
            supplied = session.value if session else ""
        if not hmac.compare_digest(supplied.encode("utf-8"), self.server.key):
            raise ProviderError("Proporciona la clave local DEMIURGE_PROXY_KEY.", 401)

    def get_payload(self) -> object:
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit() or len(lengths[0]) > 9:
            raise ProviderError("Content-Length inválido.", 400)
        size = int(lengths[0])
        if not 0 < size <= MAX_BODY or self.headers.get("Transfer-Encoding"):
            raise ProviderError("El cuerpo supera 256 KiB o usa un formato de transporte no admitido.", 413)
        if self.headers.get_content_type() != "application/json":
            raise ProviderError("Usa Content-Type application/json.", 415)
        try:
            return json.loads(self.rfile.read(size))
        except (ValueError, OSError):
            raise ProviderError("El cuerpo no contiene JSON válido.", 400) from None

    def do_GET(self) -> None:
        try:
            path = self.path.partition("?")[0]
            self.validate_local()
            if path == "/health":
                self.json_response(200, {
                    "app": PANEL_APP, "ok": True, "pid": os.getpid(),
                    "instance_id": self.server.instance_id,
                })
                return
            if path == "/":
                self.server.touch_activity()
                page = render_key_setup(advanced=not self.server.setup_only)
                data = page.encode("utf-8")
                cookie = (f"demiurge_session={self.server.key.decode('ascii')}; Path=/; HttpOnly; SameSite=Strict"
                          if self.server.setup_only else None)
                self.headers_for(200, "text/html; charset=utf-8", len(data), cookie=cookie)
                self.wfile.write(data)
                return
            if path == "/panel":
                if self.server.setup_only:
                    raise ProviderError("Abre el panel de práctica desde la aplicación Demiurge.", 404)
                self.server.touch_activity()
                data = render_page(practice=True).encode("utf-8")
                self.headers_for(200, "text/html; charset=utf-8", len(data))
                self.wfile.write(data)
                return
            if path == "/portable":
                from .continuation import portable_page

                self.server.touch_activity()
                data = portable_page(standalone=False).encode("utf-8")
                self.headers_for(200, "text/html; charset=utf-8", len(data))
                self.wfile.write(data)
                return
            if path in ASSETS:
                name, content_type = ASSETS[path]
                data = files("demiurge").joinpath("web", name).read_bytes()
                self.headers_for(200, content_type + "; charset=utf-8", len(data))
                self.wfile.write(data)
                return
            self.authenticate()
            if path not in PASSIVE_GET_PATHS:
                self.server.touch_activity()
            if self.server.setup_only and path not in {
                "/setup/status", "/setup/rehearsal", "/setup/models", "/setup/heartbeat", "/setup/session-link",
                "/setup/open-window",
            }:
                raise ProviderError("Esta ventana se usa para conectar proveedores.", 404)
            if path == "/setup/session-link":
                port = self.server.server_port
                key = self.server.key.decode("ascii")
                self.json_response(200, {"url": f"http://127.0.0.1:{port}/#access={key}"})
                return
            if path == "/setup/open-window":
                port = self.server.server_port
                key = self.server.key.decode("ascii")
                opened = open_setup_window(f"http://127.0.0.1:{port}/#access={key}")
                self.json_response(200 if opened else 503, {"opened": opened})
                return
            if path == "/setup/heartbeat":
                self.json_response(200, {"active": True})
                return
            if path == "/setup/rehearsal":
                exercise = parse_qs(urlsplit(self.path).query).get("exercise", ["limit"])[0]
                self.json_response(200, simulate_route(exercise))
                return
            if path == "/setup/mcp-config":
                client = parse_qs(urlsplit(self.path).query).get("client", [""])[0]
                if client not in CLIENTS:
                    raise ProviderError("Elige un cliente MCP de la lista.", 400)
                self.json_response(200, {"content": client_config(client)})
                return
            if path == "/setup/models":
                provider = parse_qs(urlsplit(self.path).query).get("provider", [""])[0]
                self.json_response(200, model_catalog(self.server.ledger, provider))
                return
            if path == "/setup/status":
                ledger = self.server.ledger
                usage = ledger.status()
                self.json_response(200, {
                    "profiles": [{"provider": p.provider, "name": PROVIDERS[p.provider].name,
                                  "model": p.model, "delegate": p.delegate,
                                  "reasoning": p.reasoning,
                                  "reasoning_options": model_reasoning_options(PROVIDERS[p.provider], p.model)
                                  if p.provider in MODEL_MENU_PROVIDERS else ()}
                                 for p in ledger.profiles().values()],
                    "paused": usage["paused"], "usage": usage["today"],
                })
                return
            if path == "/panel/activity":
                payload = self.server.ledger.activity()
                for item in payload["providers"]:
                    config = PROVIDERS.get(item["provider"])
                    item["name"] = config.name if config else item["provider"]
                for item in payload["recent"]:
                    config = PROVIDERS.get(item["provider"])
                    item["name"] = config.name if config else item["provider"]
                payload["connected"] = len(self.server.ledger.profiles())
                self.json_response(200, payload)
                return
            if path != "/v1/models":
                raise ProviderError("Ruta desconocida.", 404)
            profiles = delegated_profiles(self.server.ledger)
            ids = [*ALIASES, *(f"demiurge/{p.provider}" for p in profiles)] if profiles else []
            if self.server.ledger.profiles().get("amd") and "demiurge/amd" not in ids:
                ids.append("demiurge/amd")
            if len(profiles) >= 2:
                ids.extend(("demiurge/council", "demiurge/review"))
            self.json_response(200, {"object": "list", "data": [
                {"id": model, "object": "model", "owned_by": "demiurge", "created": 0} for model in ids
            ]})
        except ProviderError as exc:
            self.error_response(exc)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def do_POST(self) -> None:
        path = self.path.partition("?")[0]
        api = PATHS.get(path)
        route = []
        try:
            self.validate_local()
            self.authenticate()
            self.server.touch_activity()
            if path == "/setup/connect":
                self.json_response(200, connect_provider(self.server.ledger, self.get_payload()))
                return
            if path == "/setup/model":
                self.json_response(200, change_model(self.server.ledger, self.get_payload()))
                return
            if path == "/setup/amd-backup":
                payload = self.get_payload()
                enabled = payload.get("enabled") if isinstance(payload, dict) else None
                if not isinstance(enabled, bool):
                    raise ProviderError("Indica si quieres usar AMD como respaldo.", 400)
                if not self.server.ledger.set_delegation("amd", enabled):
                    raise ProviderError("Conecta AMD antes de guardar esta preferencia.", 409)
                self.json_response(200, {"enabled": enabled})
                return
            if path == "/setup/disconnect":
                payload = self.get_payload()
                provider = payload.get("provider") if isinstance(payload, dict) else None
                if not isinstance(provider, str) or provider not in self.server.ledger.profiles() or provider not in PROVIDERS:
                    raise ProviderError("Elige un proveedor conectado.", 400)
                from .credentials import forget_key

                self.server.ledger.disable(provider)
                forget_key(PROVIDERS[provider])
                self.json_response(200, {"removed": provider})
                return
            if api is None or self.server.setup_only:
                raise ProviderError("Ruta desconocida.", 404)
            query = parse_request(api, self.get_payload())
            ledger = self.server.ledger
            profiles = candidates(ledger, query)
            encoder = Encoder(api, query.model, query.stream_usage)
            if query.stream:
                profile = profiles[0]
                retry_token_lab(profile.provider, lambda: self.send_stream(encoder, query, profile))
            else:
                provider = None
                if query.model == "demiurge/council":
                    reply = run_council(ledger, profiles, query)
                elif query.model == "demiurge/review":
                    review = cross_review(ledger, query.messages, query.max_tokens)
                    provider = ",".join(result["provider"] for result in review if result["ok"])
                    output = "\n\n".join(
                        f"{result['phase'].capitalize()} · {PROVIDERS[result['provider']].name}\n"
                        + (result["text"] if result["ok"] else result["error"]) for result in review
                    )
                    totals = tuple(
                        sum(result[field] for result in review)
                        if all(result.get(field) is not None for result in review) else None
                        for field in ("input_tokens", "output_tokens")
                    )
                    reply = Reply(output, *totals)
                elif self.server.fallback and query.model in ALIASES:
                    selected, reply = run_auto(ledger, delegated_profiles(ledger), query, route)
                    provider = selected.provider
                else:
                    reply = run_chat(ledger, profiles[0], query)
                    provider = profiles[0].provider
                self.json_response(200, encoder.final_json(reply), provider=provider, route=route)
        except ProviderError as exc:
            self.error_response(exc, api, route)
        except sqlite3.Error:
            self.error_response(ProviderError("No se pudo acceder al registro local de Demiurge.", 503), api)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def write_event(self, event: tuple[str | None, object]) -> None:
        name, body = event
        prefix = f"event: {name}\n" if name else ""
        payload = body if body == "[DONE]" else json.dumps(body, ensure_ascii=False)
        self.wfile.write(f"{prefix}data: {payload}\n\n".encode("utf-8"))
        self.wfile.flush()

    def send_stream(self, encoder: Encoder, query: Request, profile: Profile) -> None:
        with profile_attempt(self.server.ledger, profile) as (provider, key, completed), provider_response(
            provider, profile.model, query.messages, query.max_tokens, key, stream=True, reasoning=profile.reasoning,
            on_quota=lambda seconds: self.server.ledger.note_quota_window(profile.provider, seconds),
        ) as response:
            deltas = stream_deltas(response, require_done=profile.provider == "nvidia")
            first = next(deltas, None)
            self.headers_for(200, "text/event-stream; charset=utf-8")
            text, finish, incoming, outgoing = [], "stop", None, None
            try:
                for event in encoder.start():
                    self.write_event(event)
                for delta in chain([first] if first is not None else [], deltas):
                    if delta.text:
                        text.append(delta.text)
                        self.write_event(encoder.delta(delta))
                    finish = delta.finish_reason or finish
                    incoming = delta.input_tokens if delta.input_tokens is not None else incoming
                    outgoing = delta.output_tokens if delta.output_tokens is not None else outgoing
                reply = Reply("".join(text), incoming, outgoing, finish)
                if not reply.text and finish == "stop":
                    raise ProviderError("El proveedor completó el flujo sin texto visible.")
                completed.append(reply)
                for event in encoder.finish(reply):
                    self.write_event(event)
            except ProviderError as exc:
                self.server.ledger.note_limit(profile.provider, exc)
                self.write_event(encoder.stream_error(str(exc)))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        # HTTPServer.server_bind calls socket.getfqdn(), which can block on
        # reverse DNS. The listener is loopback-only, so use the literal host.
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port

    def __init__(self, port: int, ledger: Ledger, key: str, *, fallback: bool = False, setup_only: bool = False,
                 clock: Callable[[], float] = time.monotonic, instance_id: str | None = None):
        self.key = checked_key(key)
        self.ledger = ledger
        self.fallback = fallback
        self.setup_only = setup_only
        self.instance_id = instance_id or secrets.token_hex(8)
        self.clock = clock
        self._activity_lock = Lock()
        self._last_activity = clock()
        try:
            super().__init__(("127.0.0.1", port), Handler)
        except OSError as error:
            raise local_bind_error(port, error) from None

    def touch_activity(self) -> None:
        with self._activity_lock:
            self._last_activity = self.clock()

    def inactive_for(self) -> float:
        with self._activity_lock:
            return self.clock() - self._last_activity


class SetupWindow:
    """Embedded setup server kept for tests and single-process use.

    Production opens the detached panel with :func:`ensure_panel_server`, so
    the address survives the MCP client and is shared by every entry point.
    """

    def __init__(self, ledger: Ledger, port: int | None = None, *,
                 idle_timeout: float = LOCAL_UI_IDLE_TIMEOUT, clock: Callable[[], float] = time.monotonic):
        self.ledger = ledger
        self.port = port or read_setup_port(ledger.path.parent)
        self.idle_timeout = idle_timeout
        self.clock = clock
        self.server: Server | None = None
        self.lock = Lock()
        self._idle_stop = Event()

    def _watch_idle(self, server: Server) -> None:
        interval = max(0.05, min(5.0, self.idle_timeout / 4))
        while not self._idle_stop.wait(interval):
            if server.inactive_for() < self.idle_timeout:
                continue
            with self.lock:
                if self.server is not server:
                    return
                server.shutdown()
                server.server_close()
                self.server = None
                self._idle_stop.set()
            return

    def open(self) -> bool:
        try:
            with self.lock:
                if self.server is None:
                    port = self.port or 0
                    server = Server(port, self.ledger, secrets.token_urlsafe(32), setup_only=True, clock=self.clock)
                    try:
                        Thread(target=server.serve_forever, daemon=True).start()
                    except RuntimeError:
                        server.server_close()
                        raise
                    self.server = server
                    self.port = server.server_port
                    self._idle_stop = Event()
                    Thread(target=self._watch_idle, args=(server,), daemon=True).start()
                    save_setup_port(self.server.server_port, self.ledger.path.parent)
                port = self.server.server_port
                key = self.server.key.decode("ascii")
            return open_setup_window(f"http://127.0.0.1:{port}/#access={key}")
        except (OSError, RuntimeError, webbrowser.Error):
            return False

    def close(self) -> None:
        with self.lock:
            server, self.server = self.server, None
            self._idle_stop.set()
            if server is not None:
                server.shutdown()
                server.server_close()


def browser_window_command(prog_id: str, open_command: str, address: str) -> list[str] | None:
    """Build a direct new-window command for the registered Windows browser."""
    import re

    match = re.match(r'\s*"([^\"]+\.exe)"|\s*([^\s]+\.exe)', open_command, re.IGNORECASE)
    if not match:
        return None
    executable = match.group(1) or match.group(2)
    browser = prog_id.casefold()
    name = Path(executable).name.casefold()
    if "firefox" in browser or name == "firefox.exe":
        return [executable, "-new-window", address]
    if any(marker in browser for marker in ("brave", "chrome", "edge")) or name in {
        "brave.exe", "chrome.exe", "msedge.exe",
    }:
        return [executable, "--new-window", address]
    return None


def open_setup_window(address: str) -> bool:
    """Open the local setup URL in a dedicated browser window where possible."""
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice") as key:
                prog_id, _ = winreg.QueryValueEx(key, "ProgId")
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id + r"\shell\open\command") as key:
                command, _ = winreg.QueryValueEx(key, None)
            argv = browser_window_command(prog_id, command, address)
            if argv:
                subprocess.Popen(argv, close_fds=True)
                return True
        except (OSError, ImportError, ValueError):
            pass
    return webbrowser.open(address, new=2)


def serve(port: int, *, fallback: bool = False) -> None:
    with Server(port, Ledger(), local_key(), fallback=fallback) as server:
        print(f"API local y práctica en http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


_PANEL_CHILDREN: list[subprocess.Popen] = []


def _reap_panel_children() -> None:
    _PANEL_CHILDREN[:] = [process for process in _PANEL_CHILDREN if process.poll() is None]


def _panel_endpoint(state: dict, reused: bool) -> PanelEndpoint:
    port = state["port"]
    token = state["token"]
    return PanelEndpoint(
        url=f"http://127.0.0.1:{port}/#access={token}",
        port=port,
        token=token,
        instance_id=state["instance_id"],
        reused=reused,
    )


def _live_panel(directory: Path, *, reused: bool = True) -> PanelEndpoint | None:
    """Return the running panel when its lock, state and health agree."""
    state = read_panel_state(directory)
    if state is None or not panel_is_locked(directory):
        return None
    health = probe_panel(state["port"])
    if health is None or health.get("instance_id") != state["instance_id"]:
        return None
    return _panel_endpoint(state, reused=reused)


def _wait_for_unlock(directory: Path, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not panel_is_locked(directory):
            return True
        time.sleep(0.05)
    return not panel_is_locked(directory)


def _wait_for_panel(directory: Path, process: subprocess.Popen | None = None) -> PanelEndpoint | None:
    deadline = time.monotonic() + PANEL_START_TIMEOUT
    while time.monotonic() < deadline:
        endpoint = _live_panel(directory, reused=False)
        if endpoint is not None:
            return endpoint
        if process is not None and process.poll() is not None:
            return None
        time.sleep(0.05)
    return None


def ensure_panel_server(directory: Path | None = None, *, open_browser: bool = True,
                        idle_timeout: float = LOCAL_UI_IDLE_TIMEOUT,
                        preferred_port: int | None = None,
                        strict_port: bool = False) -> tuple[PanelEndpoint, bool]:
    """Start the single local panel on demand or reuse the running one.

    The panel runs in its own detached process, so it survives the MCP client,
    is shared by every entry point and stops after the inactivity timeout.
    """
    directory = directory or Ledger.default_directory()
    _reap_panel_children()
    boot = acquire_file_lock(directory / PANEL_BOOT_LOCK_FILE, timeout=PANEL_START_TIMEOUT)
    if boot is None:
        raise ProviderError("El panel local está ocupado por otra instancia. Espera un momento y vuelve a intentarlo.", 503)
    try:
        endpoint = _live_panel(directory)
        if endpoint is not None:
            if strict_port and preferred_port and endpoint.port != preferred_port:
                raise ProviderError(
                    f"Ya hay un panel de Demiurge activo en el puerto {endpoint.port}. "
                    "Ciérralo o usa esa dirección.", 409,
                )
            opened = open_setup_window(endpoint.url) if open_browser else False
            return endpoint, opened
        if panel_is_locked(directory):
            _wait_for_unlock(directory)
            endpoint = _live_panel(directory)
            if endpoint is not None:
                if strict_port and preferred_port and endpoint.port != preferred_port:
                    raise ProviderError(
                        f"Ya hay un panel de Demiurge activo en el puerto {endpoint.port}. "
                        "Ciérralo o usa esa dirección.", 409,
                    )
                opened = open_setup_window(endpoint.url) if open_browser else False
                return endpoint, opened
        if panel_is_locked(directory):
            raise ProviderError("El panel local se está reiniciando. Espera un momento y vuelve a intentarlo.", 503)
        clear_panel_state(directory)
        requested = preferred_port or read_setup_port(directory) or 0
        if preferred_port:
            if strict_port:
                try:
                    with socket.create_server(("127.0.0.1", preferred_port)):
                        pass
                except OSError as error:
                    raise local_bind_error(preferred_port, error) from None
            save_setup_port(preferred_port, directory)
        command = [
            sys.executable, "-m", "demiurge", "panel-serve",
            "--port", str(requested), "--idle-timeout", str(float(idle_timeout)),
        ]
        if strict_port:
            command.append("--strict-port")
        options = {}
        flags = 0
        environment = os.environ.copy()
        environment["DEMIURGE_HOME"] = str(directory)
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            options["start_new_session"] = True
        log_path = directory / "panel.log"
        with log_path.open("wb") as log_handle:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=log_handle, stderr=log_handle,
                close_fds=True, creationflags=flags, env=environment, **options,
            )
        _PANEL_CHILDREN.append(process)
        endpoint = _wait_for_panel(directory, process)
        if endpoint is None:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
            try:
                detail = log_path.read_text(encoding="utf-8", errors="replace")[-4000:].strip()
            except OSError:
                detail = ""
            message = (
                "Demiurge no pudo iniciar el panel local. "
                "Ejecuta «demiurge panel-serve» en una terminal para ver el error."
            )
            if detail:
                message += f"\n{detail}"
            raise ProviderError(message, 503)
        opened = open_setup_window(endpoint.url) if open_browser else False
        return endpoint, opened
    finally:
        release_file_lock(boot)


def open_local_panel(directory: Path | None = None) -> str:
    """Open the local panel from an MCP tool and explain its lifecycle."""
    endpoint, opened = ensure_panel_server(directory, open_browser=True)
    if opened:
        return (
            "Se abrió el panel local de Demiurge. Puedes practicar sin clave o conectar una API. "
            "Queda disponible aunque cierres este chat y se detiene tras 20 minutos sin actividad. "
            "Si lo cierras, pide de nuevo «Abre la configuración de Demiurge»."
        )
    return (
        f"El panel local de Demiurge está activo en http://127.0.0.1:{endpoint.port}/, pero no se pudo abrir "
        "el navegador. Ejecuta «demiurge open-ui» en una terminal o abre esa dirección en tu navegador. "
        "Se detiene tras 20 minutos sin actividad."
    )


def _announce(message: str) -> None:
    """Print when the interpreter has a console, including pythonw."""
    try:
        print(message, flush=True)
    except (AttributeError, OSError, ValueError):
        pass


def serve_panel_process(port: int = 0, *, idle_timeout: float = LOCAL_UI_IDLE_TIMEOUT,
                        setup_only: bool = False, open_browser: bool = False,
                        directory: Path | None = None, stop: Event | None = None,
                        strict_port: bool = False) -> None:
    """Serve the detached panel process until it sits idle or is stopped."""
    directory = directory or Ledger.default_directory()
    _announce(f"panel-serve: inicio pid={os.getpid()} dir={directory} port={port}")
    lifetime = acquire_file_lock(panel_lock_path(directory), timeout=0.5)
    if lifetime is None:
        _announce("panel-serve: el candado de instancia no está disponible")
        state = read_panel_state(directory)
        if state is not None:
            _announce(f"El panel local de Demiurge ya está activo en http://127.0.0.1:{state['port']}/")
        return
    stop = stop or Event()
    key = secrets.token_urlsafe(32)
    instance_id = secrets.token_hex(8)
    requested = port or read_setup_port(directory) or 0
    ledger = Ledger(directory)
    _announce(f"panel-serve: creando servidor en {requested}")
    try:
        try:
            server = Server(requested, ledger, key, fallback=True, setup_only=setup_only, instance_id=instance_id)
        except ProviderError:
            if not requested or strict_port:
                raise
            server = Server(0, ledger, key, fallback=True, setup_only=setup_only, instance_id=instance_id)
        with server:
            save_setup_port(server.server_port, directory)
            write_panel_state({
                "app": PANEL_APP,
                "port": server.server_port,
                "pid": os.getpid(),
                "instance_id": instance_id,
                "token": key,
                "mode": "setup" if setup_only else "panel",
            }, directory)
            _announce(f"panel-serve: estado escrito y escuchando en {server.server_port}")
            url = f"http://127.0.0.1:{server.server_port}/#access={key}"
            _announce(f"Panel local de Demiurge en http://127.0.0.1:{server.server_port}/")
            _announce("El panel se detendrá tras 20 minutos sin actividad.")
            if open_browser and not open_setup_window(url):
                _announce(f"Abre {url} en el navegador de este equipo.")

            def retire() -> None:
                clear_panel_state(directory, instance_id)
                server.shutdown()

            def stop_server() -> None:
                stop.wait()
                retire()

            def close_when_idle() -> None:
                interval = max(0.05, min(5.0, idle_timeout / 4))
                while not stop.wait(interval):
                    if server.inactive_for() >= idle_timeout:
                        retire()
                        return

            Thread(target=stop_server, daemon=True).start()
            Thread(target=close_when_idle, daemon=True).start()
            try:
                server.serve_forever()
            finally:
                stop.set()
    finally:
        clear_panel_state(directory, instance_id)
        release_file_lock(lifetime)


def serve_setup_window(port: int = 0) -> None:
    """Open the single local panel on demand instead of keeping a server alive."""
    endpoint, opened = ensure_panel_server(open_browser=True, preferred_port=port or None, strict_port=bool(port))
    _announce(f"Panel local de Demiurge en http://127.0.0.1:{endpoint.port}/")
    _announce("El panel se detendrá tras 20 minutos sin actividad.")
    if not opened:
        _announce(f"Abre {endpoint.url} en el navegador de este equipo.")


def start_dashboard(port: int = 0) -> None:
    serve_setup_window(port)
