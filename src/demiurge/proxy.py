"""Authenticated loopback API for the three text protocols."""

import errno
import hmac
import json
import os
import secrets
import sqlite3
import subprocess
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from itertools import chain
from pathlib import Path
from threading import Event, Lock, Thread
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
        self.server.touch_activity()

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
            self.validate_local()
            path = self.path.partition("?")[0]
            if path == "/":
                page = render_key_setup() if self.server.setup_only else render_page(practice=True)
                data = page.encode("utf-8")
                cookie = (f"demiurge_session={self.server.key.decode('ascii')}; Path=/; HttpOnly; SameSite=Strict"
                          if self.server.setup_only else None)
                self.headers_for(200, "text/html; charset=utf-8", len(data), cookie=cookie)
                self.wfile.write(data)
                return
            if path == "/portable":
                from .continuation import portable_page

                data = portable_page(standalone=False).encode("utf-8")
                self.headers_for(200, "text/html; charset=utf-8", len(data))
                self.wfile.write(data)
                return
            assets = {"/app.js": ("app.js", "text/javascript"),
                      "/style.css": ("style.css", "text/css"),
                      "/portable.css": ("portable.css", "text/css"),
                      "/portable.js": ("portable.js", "text/javascript")}
            if path in assets:
                name, content_type = assets[path]
                data = files("demiurge").joinpath("web", name).read_bytes()
                self.headers_for(200, content_type + "; charset=utf-8", len(data))
                self.wfile.write(data)
                return
            self.authenticate()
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
                    "profiles": [{"provider": p.provider, "model": p.model, "delegate": p.delegate,
                                  "reasoning": p.reasoning,
                                  "reasoning_options": model_reasoning_options(PROVIDERS[p.provider], p.model)
                                  if p.provider in MODEL_MENU_PROVIDERS else ()}
                                 for p in ledger.profiles().values()],
                    "paused": usage["paused"], "usage": usage["today"],
                })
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

    def __init__(self, port: int, ledger: Ledger, key: str, *, fallback: bool = False, setup_only: bool = False):
        self.key = checked_key(key)
        self.ledger = ledger
        self.fallback = fallback
        self.setup_only = setup_only
        self._activity_lock = Lock()
        self._last_activity = time.monotonic()
        try:
            super().__init__(("127.0.0.1", port), Handler)
        except OSError as error:
            raise local_bind_error(port, error) from None

    def touch_activity(self) -> None:
        with self._activity_lock:
            self._last_activity = time.monotonic()

    def inactive_for(self) -> float:
        with self._activity_lock:
            return time.monotonic() - self._last_activity


class SetupWindow:
    """Keep one setup address available for the lifetime of its MCP client."""

    def __init__(self, ledger: Ledger, port: int | None = None):
        self.ledger = ledger
        self.port = port or read_setup_port(ledger.path.parent)
        self.server: Server | None = None
        self.lock = Lock()

    def open(self) -> bool:
        try:
            with self.lock:
                if self.server is None:
                    port = self.port or 0
                    server = Server(port, self.ledger, secrets.token_urlsafe(32), setup_only=True)
                    try:
                        Thread(target=server.serve_forever, daemon=True).start()
                    except RuntimeError:
                        server.server_close()
                        raise
                    self.server = server
                    save_setup_port(self.server.server_port, self.ledger.path.parent)
                port = self.server.server_port
                key = self.server.key.decode("ascii")
            return open_setup_window(f"http://127.0.0.1:{port}/#access={key}")
        except (OSError, RuntimeError, webbrowser.Error):
            return False

    def close(self) -> None:
        with self.lock:
            server, self.server = self.server, None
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


def serve_setup_window(port: int = 0) -> None:
    """Serve the key form on a fixed, saved address until it sits idle.

    The chosen port is stored next to the ledger so the MCP and the CLI keep
    using the same URL. The window stops after the inactivity timeout; the
    next launch starts again at the same address.
    """
    directory = Ledger.default_directory()
    if port == 0:
        port = read_setup_port(directory) or 0
    key = secrets.token_urlsafe(32)
    with Server(port, Ledger(), key, setup_only=True) as server:
        save_setup_port(server.server_port, directory)
        base = f"http://127.0.0.1:{server.server_port}/#access={key}"
        print(f"Configuración local de Demiurge en {base}", flush=True)
        print("Demiurge se detendrá tras 20 minutos sin actividad en la configuración.", flush=True)
        if not open_setup_window(base):
            print(f"Abre {base} en el navegador de este equipo.", flush=True)
        stop = Event()

        def close_when_idle() -> None:
            while not stop.wait(min(5.0, LOCAL_UI_IDLE_TIMEOUT / 4)):
                if server.inactive_for() >= LOCAL_UI_IDLE_TIMEOUT:
                    server.shutdown()
                    return

        Thread(target=close_when_idle, daemon=True).start()
        try:
            server.serve_forever()
        finally:
            stop.set()


def start_dashboard(port: int = 0) -> None:
    key = secrets.token_urlsafe(32)
    with Server(port, Ledger(), key, fallback=True) as server:
        base = f"http://127.0.0.1:{server.server_port}/"
        print("Demiurge se detendrá tras 20 minutos sin actividad en el panel.", flush=True)
        address = base + "#access=" + key
        if not webbrowser.open(address):
            print(f"Abre {address} en el navegador de este equipo.", flush=True)
        stop = Event()

        def close_when_idle() -> None:
            while not stop.wait(min(5.0, LOCAL_UI_IDLE_TIMEOUT / 4)):
                if server.inactive_for() >= LOCAL_UI_IDLE_TIMEOUT:
                    server.shutdown()
                    return

        Thread(target=close_when_idle, daemon=True).start()
        try:
            server.serve_forever()
        finally:
            stop.set()
