"""Piloto local de medición para AMD Token Lab, inspirado en TokenEconomizer."""
import argparse
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import threading
import time
import uuid

# Importaciones del proxy original para mantener compatibilidad
try:
    from tokenlab_compat import (normalize_message_roles, sanitize_completion_payload,
                                _accumulate_tool_calls, _chunk_without_tool_calls,
                                _render_tool_calls_event, _sse_event)
except ImportError:
    # Fallback simple para desarrollo si no encuentra el módulo
    def normalize_message_roles(p): return False
    def sanitize_completion_payload(r): pass
    def _accumulate_tool_calls(s, d): pass
    def _chunk_without_tool_calls(c, t): return c
    def _render_tool_calls_event(s, m): return None
    def _sse_event(c): return f"data: {json.dumps(c)}\n\n"

HOST = "api.tokenlab.amd.com"
VERSION = "demiurge-economizer-amd-1"
RETRYABLE = {429, 502, 503, 504}

def retry_after(value):
    try:
        result = float(value)
    except (ValueError, TypeError):
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            result = (date - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return 0.0
    return max(0.0, result) if math.isfinite(result) else 0.0

class AdmissionTimeout(Exception):
    def __init__(self, seconds):
        self.seconds = max(1, math.ceil(seconds))

class RequestGate:
    def __init__(self, rpm=20, interval=3.05, state_file=None,
                 clock=time.time, sleep=time.sleep):
        self.rpm, self.interval = rpm, interval
        self.clock, self.sleep = clock, sleep
        self.state_file = Path(state_file) if state_file else None
        self.starts, self.not_before = deque(), 0.0
        self.lock = threading.Lock()
        self.attempts = 0
        if self.state_file and self.state_file.exists():
            try:
                state = json.loads(self.state_file.read_text(encoding="utf-8"))
                now = self.clock()
                self.starts = deque(sorted(float(t) for t in state["starts"] if t > now - 60))
                self.not_before = float(state.get("not_before", 0))
            except: pass

    def save(self):
        if self.state_file:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            temp = self.state_file.with_suffix(".tmp")
            temp.write_text(json.dumps({"starts": list(self.starts),
                                         "not_before": self.not_before}), encoding="utf-8")
            temp.replace(self.state_file)

    def defer(self, seconds):
        with self.lock:
            self.not_before = max(self.not_before, self.clock() + seconds)
            self.save()

    def admit(self, deadline):
        while True:
            with self.lock:
                now = self.clock()
                while self.starts and self.starts[0] <= now - 60:
                    self.starts.popleft()
                ready = max(now, self.not_before)
                if self.starts:
                    ready = max(ready, self.starts[-1] + self.interval)
                if len(self.starts) >= self.rpm:
                    ready = max(ready, self.starts[0] + 60)
                if ready >= deadline:
                    raise AdmissionTimeout(ready - now)
                if ready <= now:
                    self.starts.append(now)
                    self.attempts += 1
                    self.save()
                    return
                delay = ready - now
            self.sleep(min(delay, 1.0))

def load_settings(path):
    settings = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if settings["listen_host"] != "127.0.0.1":
        raise ValueError("Usa 127.0.0.1 para el piloto de AMD.")
    if settings["listen_port"] == 8789:
        raise ValueError("Elige un puerto de prueba distinto del proxy AMD compartido (8789).")
    return settings

class Proxy(ThreadingHTTPServer):
    daemon_threads = False
    allow_reuse_address = False

    def __init__(self, address, settings, state_file=None, log_file=None,
                 connection_factory=None, gate=None):
        self.settings = settings
        self.gate = gate or RequestGate(settings["requests_per_minute"],
                                        settings["minimum_interval_seconds"], state_file)
        self.log_file = Path(log_file) if log_file else None
        self.log_lock = threading.Lock()
        self.active = threading.BoundedSemaphore(1)
        self.activity_lock = threading.Lock()
        self.inflight = 0
        self.last_finished = time.monotonic()
        self.connection_factory = connection_factory or (
            lambda timeout: http.client.HTTPSConnection(HOST, timeout=timeout))
        super().__init__(address, Handler)

    def metric(self, values):
        if self.log_file:
            try:
                with self.log_lock:
                    self.log_file.parent.mkdir(parents=True, exist_ok=True)
                    with self.log_file.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(values, ensure_ascii=False) + "\n")
            except OSError:
                pass

    def idle(self, now=None):
        with self.activity_lock:
            return (self.inflight == 0 and (now if now is not None else time.monotonic())
                    - self.last_finished > self.settings["idle_timeout_seconds"])

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def log_message(self, *_args):
        pass

    def reply(self, status, payload, headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        for k, v in (headers or {}).items():
            self.send_header(k, str(v))
        self.end_headers()
        self.close_connection = True
        self.wfile.write(body)

    def error(self, status, message, headers=None, code="tokenlab_proxy_error"):
        self.reply(status, {"error": {"type": VERSION, "code": code, "message": message}}, headers)

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, {"proxy": VERSION, "rpm": self.server.gate.rpm,
                              "inflight": self.server.inflight,
                              "upstream_attempts": self.server.gate.attempts})
        elif self.path == "/v1/models":
            self.reply(200, {"object": "list", "data": [
                {"id": m, "object": "model", "owned_by": "amd"}
                for m in self.server.settings["models"]]})
        else:
            self.error(404, "Ruta no disponible.")

    def read_body(self):
        limit = self.server.settings["max_body_bytes"]
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= limit:
            raise ValueError("Cuerpo vacío o demasiado grande")
        body = self.rfile.read(size)
        if len(body) != size:
            raise ValueError("Cuerpo incompleto")
        return body

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.error(404, "Solo se admite /v1/chat/completions.")
            return
        auth = self.headers.get("Authorization") or ""
        api_key = self.headers.get("X-Api-Key")
        if not ((auth.startswith("Bearer ") and auth[7:].strip()) or api_key):
            self.error(401, "Falta la credencial de AMD.")
            return
        try:
            body = self.read_body()
            payload = json.loads(body)
            if not isinstance(payload, dict) or not isinstance(payload.get("messages"), list):
                raise ValueError("Falta messages")
            if not isinstance(payload.get("model"), str) or not payload["model"]:
                raise ValueError("Falta model")
            if normalize_message_roles(payload):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        except (ValueError, UnicodeError, OSError):
            self.error(400, "Solicitud JSON inválida.")
            return
        
        if not self.server.active.acquire(timeout=2):
            self.error(429, "Hay una petición activa.", {"Retry-After": "3"})
            return
        with self.server.activity_lock:
            self.server.inflight += 1
        
        simulated = self.server.settings.get("simulated_economy", False) is True
        metric = {"request_id": uuid.uuid4().hex[:12], "at": time.time(),
                  "model": payload["model"], "stream": payload.get("stream") is True,
                  "request_bytes": len(body), "max_tokens": payload.get("max_tokens"),
                  "attempts": 0, "finish_reasons": [], "outcome": "pending",
                  "simulated": simulated}
        
        started = time.monotonic()
        try:
            if simulated:
                self.simulate_response(payload)
                metric["outcome"] = "simulated"
            else:
                self.forward(body, auth, api_key, metric)
        except (OSError, http.client.HTTPException):
            metric["outcome"] = "client_disconnected"
            self.close_connection = True
        finally:
            metric["total_seconds"] = round(time.monotonic() - started, 3)
            try:
                self.server.metric(metric)
            finally:
                with self.server.activity_lock:
                    self.server.inflight -= 1
                    self.server.last_finished = time.monotonic()
                self.server.active.release()

    def simulate_response(self, payload):
        response_payload = {
            "id": f"sim-{uuid.uuid4().hex[:8]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": payload["model"],
            "choices": [{
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "Respuesta simulada para probar el proxy de AMD."
                },
                "finish_reason": "stop"
            }]
        }

        if payload.get("stream") is True:
            self.simulate_stream(response_payload["choices"][0]["message"])
        else:
            self.reply(200, response_payload)

    def simulate_stream(self, message):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        chunk = {"choices": [{"delta": message, "index": 0, "finish_reason": None}]}
        final_chunk = {"choices": [{"delta": {}, "index": 0, "finish_reason": "stop"}]}
        self.wfile.write(_sse_event(chunk).encode("utf-8"))
        self.wfile.write(_sse_event(final_chunk).encode("utf-8"))
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def forward(self, body, auth, api_key, metric):
        settings = self.server.settings
        deadline = self.server.gate.clock() + settings["retry_budget_seconds"]
        for attempt in range(settings["max_attempts"]):
            try:
                self.server.gate.admit(deadline)
            except AdmissionTimeout as exc:
                metric["outcome"] = "rate_wait_exceeds_budget"
                self.error(429, "La espera supera el presupuesto.", {"Retry-After": exc.seconds})
                return
            except OSError:
                metric["outcome"] = "quota_state_unavailable"
                self.error(503, "No se pudo conservar la cuota.")
                return
            
            metric["attempts"] += 1
            remaining = deadline - self.server.gate.clock()
            conn = self.server.connection_factory(min(settings["connection_timeout_seconds"], remaining))
            headers = {"Content-Type": "application/json", "Accept-Encoding": "identity",
                       "Accept": "application/json, text/event-stream", "User-Agent": VERSION}
            if auth: headers["Authorization"] = auth
            if api_key: headers["X-Api-Key"] = api_key
            
            attempt_started = time.monotonic()
            try:
                try:
                    conn.request("POST", "/v1/chat/completions", body=body, headers=headers)
                    response = conn.getresponse()
                except (OSError, http.client.HTTPException):
                    metric["outcome"] = "transport_error_not_replayed"
                    self.error(504, "No llegó respuesta de AMD.")
                    return
                
                metric["upstream_status"] = response.status
                metric["headers_seconds"] = round(time.monotonic() - attempt_started, 3)
                pause = retry_after(response.getheader("Retry-After"))
                if response.status == 429: pause = pause or 60.0
                if response.status in RETRYABLE:
                    pause = max(pause, 2.0)
                    self.server.gate.defer(pause)
                    if attempt + 1 < settings["max_attempts"] and self.server.gate.clock() + pause < deadline:
                        continue
                
                if response.status >= 400:
                    raw = response.read(settings["max_body_bytes"] + 1)
                    try: error = json.loads(raw)
                    except: error = {"error": {"message": "AMD HTTP %d" % response.status}}
                    metric["outcome"] = "upstream_http_error"
                    self.reply(response.status, error, {"Retry-After": math.ceil(pause)} if pause else None)
                    return
                
                if conn.sock is not None:
                    conn.sock.settimeout(settings["connection_timeout_seconds"])
                
                if "text/event-stream" in (response.getheader("Content-Type") or ""):
                    self.relay_stream(response, metric)
                else:
                    raw = response.read(settings["max_body_bytes"] + 1)
                    result = json.loads(raw)
                    sanitize_completion_payload(result)
                    self.inspect_chunk(result, metric, message=True)
                    self.reply(response.status, result)
                    metric["outcome"] = "complete"
                return
            except (ValueError, UnicodeError, OSError, http.client.HTTPException):
                metric["outcome"] = "invalid_or_interrupted_json"
                self.error(502, "Respuesta JSON inválida.")
                return
            finally:
                conn.close()

    def inspect_chunk(self, chunk, metric, message=False):
        usage = chunk.get("usage")
        if isinstance(usage, dict):
            metric["usage"] = {k: v for k, v in usage.items()
                                if k in {"prompt_tokens", "completion_tokens", "total_tokens",
                                         "completion_tokens_details", "prompt_tokens_details"}}
        for choice in chunk.get("choices", []):
            reason = choice.get("finish_reason")
            if reason and reason not in metric["finish_reasons"]:
                metric["finish_reasons"].append(reason)
            delta = choice.get("message" if message else "delta") or {}
            for field in ["content", "reasoning", "reasoning_content"]:
                value = delta.get(field)
                if isinstance(value, str) and value:
                    metric[field + "_chars"] = metric.get(field + "_chars", 0) + len(value)
                    metric.setdefault("first_content_seconds", round(time.time() - metric["at"], 3))

    def relay_stream(self, response, metric):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        store, meta = {}, {}

        def emit(chunk):
            self.wfile.write(chunk if isinstance(chunk, bytes) else _sse_event(chunk).encode("utf-8"))
            self.wfile.flush()

        def flush_tools():
            if store:
                event = _render_tool_calls_event(store, meta)
                if event: emit(event)
                store.clear()

        try:
            while True:
                data, event_bytes = [], 0
                while True:
                    line = response.readline(1024 * 1024 + 1)
                    if not line: raise EOFError("Stream sin DONE")
                    event_bytes += len(line)
                    if event_bytes > self.server.settings["max_body_bytes"]: raise ValueError("Evento SSE grande")
                    if line in (b"\\n", b"\\r\\n"): break
                    if line.startswith(b"data:"): data.append(line[5:].lstrip(b" ").rstrip(b"\\r\\n"))
                    elif line.startswith(b":"):
                        self.wfile.write(line)
                        self.wfile.flush()
                if not data: continue
                value = b"\\n".join(data)
                if value == b"[DONE]":
                    flush_tools()
                    self.wfile.write(b"data: [DONE]\\n\\n")
                    self.wfile.flush()
                    metric["outcome"] = "complete"
                    return
                chunk = json.loads(value)
                if "error" in chunk:
                    emit(chunk)
                    metric["outcome"] = "upstream_stream_error"
                    return
                self.inspect_chunk(chunk, metric)
                if not meta:
                    meta.update({k: chunk.get(k) for k in ["id", "created", "model"]})
                tool_delta = False
                finished = False
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta") or {}
                    if delta.get("tool_calls"):
                        _accumulate_tool_calls(store, delta)
                        tool_delta = True
                    finished = finished or bool(choice.get("finish_reason"))
                if finished: flush_tools()
                emit(_chunk_without_tool_calls(chunk) if tool_delta else chunk)
        except (OSError, http.client.HTTPException, EOFError, ValueError, UnicodeError):
            metric["outcome"] = "stream_interrupted"
            try:
                emit({"error": {"type": VERSION, "code": "stream_interrupted",
                                 "message": "La respuesta de AMD se interrumpió."}})
            except:
                metric["outcome"] = "client_disconnected"

def watchdog(server, stop):
    while not stop.wait(15):
        if server.idle():
            server.shutdown()
            return

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="Configuración local del piloto")
    args = parser.parse_args()
    settings = load_settings(args.config)
    directory = args.config.resolve().parent
    server = Proxy((settings["listen_host"], settings["listen_port"]), settings,
                    state_file=directory / "tokenlab_cuota_economizer.json",
                    log_file=directory / "tokenlab_metricas_economizer.jsonl")
    stop = threading.Event()
    threading.Thread(target=watchdog, args=(server, stop), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()

if __name__ == "__main__":
    main()
