"""Single text requests to the catalog, with explicit destinations."""

import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .catalog import MODEL_REASONING, Provider

PRACTICE_PROMPT = "En una frase y en español, explica qué es una clave de API."
MAX_RESPONSE_BYTES = 1_048_576
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}")
QUOTA_DURATION = re.compile(r"(?:[0-9]+(?:\.[0-9]+)?(?:ms|h|m|s))+")
QUOTA_PART = re.compile(r"([0-9]+(?:\.[0-9]+)?)(ms|h|m|s)")
PROVIDER_READ_TIMEOUTS = {"NVIDIA_API_KEY": 180, "TOKENLAB_API_KEY": 180}
# External bridges we do not control: their local service must be running first.
LOCAL_BRIDGE_HINTS = {
    "Muse (Muse-Chat-MCP)": (
        "Arranca Muse-Chat-MCP con node muse-server.mjs y comprueba que "
        "http://127.0.0.1:8787/v1/models responde."
    ),
}
TOKEN_LAB_RETRY_STATUSES = {502, 503, 504}
TOKEN_LAB_RETRY_MIN_WAIT = 2


class ProviderError(ValueError):
    """A provider error that can be displayed without credentials or prompts."""

    def __init__(self, message: str, status: int = 502, retry_after: str | None = None,
                 *, upstream: bool = False, reason: str = "request_error"):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.upstream = upstream
        self.reason = reason


class RejectRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class Reply:
    text: str
    input_tokens: int | None
    output_tokens: int | None
    finish_reason: str = "stop"


@dataclass(frozen=True)
class Delta:
    text: str = ""
    finish_reason: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


def select_model(provider: Provider, model: str | None) -> str:
    selected = model or provider.model
    if selected is None or not MODEL_ID.fullmatch(selected):
        raise ProviderError("Indica un ID de modelo válido del catálogo con --model.")
    if provider.key_env == "OPENROUTER_API_KEY":
        if selected != "openrouter/free" and not selected.endswith(":free"):
            raise ProviderError("Para esta guía de OpenRouter elige openrouter/free o una variante :free.")
    if provider.key_env is None and provider.name == "Ollama" and (
        selected.casefold().endswith("-cloud") or "cloud" in selected.casefold().partition(":")[2]
    ):
        raise ProviderError("Elige un modelo que hayas descargado para usarlo en Ollama local.")
    return selected


def reasoning_arguments(provider: Provider, model: str, setting: str) -> dict:
    if setting in {"", "default"}:
        return {}
    mode, options = MODEL_REASONING.get((provider.key_env, model.casefold()), ("", ()))
    if setting not in options:
        raise ProviderError("El modelo elegido no admite ese ajuste de razonamiento.", 400)
    if mode == "thinking":
        template = {"enable_thinking": setting != "off"}
        if setting == "medium":
            template["medium_effort"] = True
        return {"chat_template_kwargs": template}
    return {"reasoning_effort": setting}


def reported_count(value: object) -> int | None:
    return value if type(value) is int and 0 <= value <= 2**31 - 1 else None


def ask(provider: Provider, model: str | None, prompt: str, max_tokens: int, key: str | None,
        *, on_quota: Callable[[float], None] | None = None, reasoning: str = "") -> Reply:
    if not prompt.strip() or len(prompt) > 32_000:
        raise ProviderError("Escribe una pregunta de entre 1 y 32 000 caracteres.", 400)
    return complete(provider, model, [{"role": "user", "content": prompt}], max_tokens, key,
                    on_quota=on_quota, reasoning=reasoning)


def groq_reset_when_empty(headers) -> float | None:
    """Groq reports these two headers for the requests-per-day window."""
    remaining = headers.get("x-ratelimit-remaining-requests", "").strip()
    delay = headers.get("x-ratelimit-reset-requests", "").strip()
    if remaining != "0" or len(delay) > 32 or not QUOTA_DURATION.fullmatch(delay):
        return None
    scale = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}
    seconds = sum(float(value) * scale[unit] for value, unit in QUOTA_PART.findall(delay))
    return max(1, seconds) if 0 <= seconds <= 172_800 else None


def retry_after_seconds(value: str | None, now: float) -> float | None:
    if value is None:
        return None
    value = value.strip()
    try:
        delay = max(0, int(value))
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            return max(0.0, date.timestamp() - now)
        except (ValueError, TypeError, OverflowError, OSError):
            return None
    latest = datetime.max.replace(microsecond=0, tzinfo=timezone.utc).timestamp()
    return delay if delay <= latest - now else None


@contextmanager
def provider_response(provider: Provider, model: str | None, messages: list[dict],
                      max_tokens: int, key: str | None, *, stream: bool,
                      on_quota: Callable[[float], None] | None = None, reasoning: str = ""):
    if provider.endpoint is None:
        raise ProviderError("Este proveedor tiene una guía informativa. Consulta su portal.", 400)
    selected = select_model(provider, model)
    if type(max_tokens) is not int or not 1 <= max_tokens <= 2048:
        raise ProviderError("El límite de salida debe estar entre 1 y 2048 tokens.", 400)

    headers = {"Content-Type": "application/json", "Accept": "text/event-stream" if stream else "application/json"}
    if provider.key_env:
        if not key or not key.isascii() or any(not (33 <= ord(char) <= 126) for char in key):
            raise ProviderError(f"Introduce una clave válida de {provider.name}.", 401)
        headers["Authorization"] = f"Bearer {key}"

    token_field = (
        "max_completion_tokens" if provider.key_env in {"GROQ_API_KEY", "OPENAI_API_KEY"} else "max_tokens"
    )
    body = {
        "model": selected,
        "messages": messages,
        token_field: max_tokens,
        "stream": stream,
        **reasoning_arguments(provider, selected, reasoning),
    }
    if stream and provider.key_env in {None, "OPENROUTER_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY"}:
        body["stream_options"] = {"include_usage": True}
    request = Request(provider.endpoint, data=json.dumps(body).encode(), headers=headers, method="POST")
    opener = build_opener(ProxyHandler({}), RejectRedirect())
    timeout = provider.timeout or PROVIDER_READ_TIMEOUTS.get(provider.key_env, 60)
    try:
        response = opener.open(request, timeout=timeout)
    except HTTPError as exc:
        code = exc.code
        retry_after = exc.headers.get("Retry-After")
        exc.close()
        hints = {
            400: "Revisa el modelo y los parámetros del ejemplo oficial.",
            401: "Comprueba que la clave se creó en el proveedor seleccionado.",
            402: "Revisa el plan y saldo en el portal del proveedor.",
            403: "Revisa el acceso al modelo, región y permisos de la clave.",
            404: "Comprueba el ID del modelo. En Ollama puedes ejecutar ollama list.",
            429: "Revisa los límites del proyecto y espera antes de probar otra vez.",
        }
        hint = hints.get(code, "Comprueba el estado del servicio y vuelve a intentarlo manualmente.")
        status = code if 400 <= code <= 599 else 502
        raise ProviderError(f"{provider.name} devolvió HTTP {code}. {hint}", status, retry_after,
                            upstream=True, reason="provider_http") from None
    except (URLError, OSError, HTTPException) as exc:
        if isinstance(getattr(exc, "reason", exc), TimeoutError):
            raise ProviderError(
                f"{provider.name} no empezó a responder tras {timeout} segundos. "
                "Revisa el estado del modelo en su portal antes de repetir la consulta.",
                504, reason="provider_timeout",
            ) from None
        hint = LOCAL_BRIDGE_HINTS.get(provider.name) or (
            "Abre Ollama y comprueba que está en ejecución." if not provider.key_env else (
                "Comprueba tu conexión y el estado del servicio."
            )
        )
        raise ProviderError(f"No se pudo completar la conexión con {provider.name}. {hint}",
                            reason="connection_error") from None
    with response:
        if on_quota and provider.key_env == "GROQ_API_KEY":
            delay = groq_reset_when_empty(response.headers)
            if delay is not None:
                on_quota(delay)
        yield response


def usage_counts(usage: object) -> tuple[int | None, int | None]:
    if not isinstance(usage, dict):
        return None, None
    return reported_count(usage.get("prompt_tokens")), reported_count(usage.get("completion_tokens"))


def normalize_finish(value: object) -> str:
    return value if value in ("stop", "length", "content_filter") else "stop"


def complete(provider: Provider, model: str | None, messages: list[dict],
             max_tokens: int, key: str | None, *, on_quota: Callable[[float], None] | None = None,
             reasoning: str = "") -> Reply:
    with provider_response(provider, model, messages, max_tokens, key, stream=False,
                           on_quota=on_quota, reasoning=reasoning) as response:
        try:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        except TimeoutError:
            raise ProviderError(
                f"{provider.name} empezó a responder, pero la respuesta tardó demasiado en completarse.",
                504, reason="provider_timeout",
            ) from None
        except (OSError, HTTPException):
            raise ProviderError("La conexión se interrumpió antes de completar la respuesta.") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ProviderError("La respuesta supera el tamaño esperado para una consulta de texto.")
    try:
        result = json.loads(raw)
        choice = result["choices"][0]
        text = choice["message"]["content"]
        input_tokens, output_tokens = usage_counts(result.get("usage"))
        finish = normalize_finish(choice.get("finish_reason"))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise ProviderError(f"{provider.name} devolvió un formato de respuesta inesperado.") from None
    if not isinstance(text, str) or not text.strip():
        raise ProviderError("El modelo terminó sin texto visible. Prueba con un mayor límite de salida.")
    return Reply(text, input_tokens, output_tokens, finish)


def sse_data(response) -> Iterator[bytes]:
    """Read complete SSE events and bound the entire upstream response."""
    total = 0
    data = []
    while line := response.readline(MAX_RESPONSE_BYTES + 1):
        total += len(line)
        if total > MAX_RESPONSE_BYTES:
            raise ProviderError("El flujo del proveedor supera el tamaño máximo esperado.")
        line = line.rstrip(b"\r\n")
        if not line and data:
            yield b"\n".join(data)
            data.clear()
        elif line.startswith(b"data:"):
            data.append(line[5:].removeprefix(b" "))


def stream_deltas(response, *, require_done: bool = False) -> Iterator[Delta]:
    ended = False
    try:
        if response.headers.get_content_type() != "text/event-stream":
            raise ProviderError("El proveedor no devolvió un flujo SSE.")
        for payload in sse_data(response):
            if payload == b"[DONE]":
                if not ended:
                    raise ProviderError("El proveedor cerró el flujo sin indicar el fin de la generación.")
                return
            event = json.loads(payload)
            if event.get("error"):
                raise ProviderError("El proveedor informó un error durante el flujo.")
            choices = event.get("choices") or []
            choice = choices[0] if choices else {}
            raw_text = (choice.get("delta") or {}).get("content") or ""
            reason = choice.get("finish_reason")
            finish = normalize_finish(reason) if reason is not None else None
            ended = ended or finish is not None
            input_tokens, output_tokens = usage_counts(event.get("usage"))
            if not isinstance(raw_text, str):
                raise ProviderError("El proveedor devolvió un fragmento de texto incompatible.")
            if raw_text or finish or input_tokens is not None or output_tokens is not None:
                yield Delta(raw_text, finish, input_tokens, output_tokens)
        if require_done or not ended:
            raise ProviderError("El proveedor interrumpió el flujo sin terminar la respuesta.",
                                reason="stream_interrupted")
    except TimeoutError:
        raise ProviderError(
            "Se agotó la espera entre fragmentos. La respuesta quedó incompleta.",
            504, reason="provider_timeout",
        ) from None
    except (OSError, HTTPException, KeyError, TypeError, AttributeError, ValueError) as exc:
        if isinstance(exc, ProviderError):
            raise
        raise ProviderError("El flujo del proveedor se interrumpió o no pudo interpretarse.") from None
