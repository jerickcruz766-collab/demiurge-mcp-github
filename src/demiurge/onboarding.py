"""Activate a provider from the loopback dashboard."""

import json
from dataclasses import asdict
from urllib.request import ProxyHandler, Request, build_opener

from .catalog import MODEL_MENU_PROVIDERS, PROVIDERS, Provider, model_reasoning_options
from .client import MODEL_ID, PRACTICE_PROMPT, ProviderError, RejectRedirect, reasoning_arguments, select_model
from .credentials import save_key, stored_key, system_vault
from .ledger import Ledger, Profile
from .router import DELEGATION_ORDER, request, retry_token_lab


def read_model_catalog(provider: Provider, key: str) -> tuple[str, ...]:
    if not provider.endpoint:
        return ()
    catalog_request = Request(
        provider.endpoint.removesuffix("/chat/completions") + "/models",
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
    )
    opener = build_opener(ProxyHandler({}), RejectRedirect())
    try:
        with opener.open(catalog_request, timeout=5) as response:
            catalog = json.loads(response.read(256 * 1024))
    except (OSError, ValueError):
        return ()
    if not isinstance(catalog, dict) or not isinstance(catalog.get("data"), list):
        return ()
    ids = []
    for entry in catalog["data"]:
        if not isinstance(entry, dict):
            continue
        model = entry.get("id")
        if not isinstance(model, str) or model == key or not MODEL_ID.fullmatch(model):
            continue
        kind = entry.get("type")
        endpoints = entry.get("supported_endpoints")
        if isinstance(kind, str) and kind.lower() in {"embedding", "rerank", "image", "audio", "guardrail"}:
            continue
        if isinstance(endpoints, list) and endpoints and not any(
            isinstance(path, str) and "chat/completions" in path for path in endpoints
        ):
            continue
        ids.append(model)
    return tuple(dict.fromkeys(ids))


def discover_amd_model(provider: Provider, key: str) -> str | None:
    ids = read_model_catalog(provider, key)
    for prefix in ("qwen3.8-27b", "gemma-4-31b-it", "deepseek-v4.1-flash"):
        for candidate in ids:
            if candidate.casefold().startswith(prefix):
                return candidate
    return provider.model


def linked_model_provider(ledger: Ledger, provider_id: object) -> tuple[Profile, Provider, str]:
    if provider_id not in MODEL_MENU_PROVIDERS:
        raise ProviderError("Elige NVIDIA o AMD para configurar su modelo.", 400)
    profile = ledger.profiles().get(provider_id)
    provider = PROVIDERS[provider_id]
    key = stored_key(provider, prefer_saved=True) if profile else None
    if not key:
        raise ProviderError("Conecta el proveedor antes de consultar o cambiar su modelo.", 409)
    return profile, provider, key


def model_catalog(ledger: Ledger, provider_id: str) -> dict:
    profile, provider, key = linked_model_provider(ledger, provider_id)
    live = read_model_catalog(provider, key)
    models = live or provider.models
    return {
        "source": "provider" if live else "suggested",
        "models": [{"id": model, "reasoning": model_reasoning_options(provider, model)}
                   for model in dict.fromkeys((profile.model, *models))],
    }


def change_model(ledger: Ledger, payload: object) -> dict:
    if not isinstance(payload, dict):
        raise ProviderError("Elige el modelo en el formulario.", 400)
    previous, provider, key = linked_model_provider(ledger, payload.get("provider"))
    model, reasoning = payload.get("model"), payload.get("reasoning")
    if not isinstance(model, str) or not model or not isinstance(reasoning, str):
        raise ProviderError("Elige el modelo y su ajuste de razonamiento.", 400)
    model = select_model(provider, model)
    reasoning_arguments(provider, model, reasoning)
    reasoning = "" if reasoning == "default" else reasoning
    if (model, reasoning) != (previous.model, previous.reasoning):
        # The button authorizes one inference attempt. Keep the saved settings if it fails.
        request(ledger, previous.provider, model, "Responde solo con OK.", 1536 if reasoning else 128, key,
                reconnect=True, reasoning=reasoning)
        if not ledger.set_model(previous, model, reasoning):
            raise ProviderError("La configuración cambió en otra ventana. Recárgala antes de volver a intentar.", 409)
    return {"model": model, "reasoning": reasoning}


def connect_provider(ledger: Ledger, payload: object) -> dict:
    if not isinstance(payload, dict):
        raise ProviderError("Envía la clave en el formulario del proveedor.", 400)
    provider_id = payload.get("provider")
    if provider_id not in DELEGATION_ORDER:
        raise ProviderError("Elige un proveedor disponible para esta conexión.", 400)
    provider = PROVIDERS[provider_id]
    key = payload.get("key")
    model = payload.get("model")
    if model is not None and (not isinstance(model, str) or len(model) > 200):
        raise ProviderError("Usa el ID exacto del modelo del portal.", 400)
    if provider.key_env:
        if not isinstance(key, str) or not 1 <= len(key) <= 512 or not all(32 < ord(c) < 127 for c in key):
            raise ProviderError("Pega la clave de API creada en ese portal.", 400)
        system_vault()
    else:
        key = None

    if provider_id == "amd" and not model:
        model = discover_amd_model(provider, key)
    selected = select_model(provider, model or None)
    previous = ledger.profiles().get(provider_id)
    reasoning = previous.reasoning if previous and selected == previous.model else ""
    automatic = provider_id != "amd" or payload.get("automatic") is True
    prompt, output_limit = ("Responde solo con OK.", 96) if provider_id == "amd" else (PRACTICE_PROMPT, 256)
    reply = retry_token_lab(
        provider_id, lambda: request(ledger, provider_id, selected, prompt, 1536 if reasoning else output_limit, key,
                                     reconnect=True, reasoning=reasoning),
    )
    if key is not None:
        save_key(provider, key)
    profile = Profile(provider_id, selected, automatic, reasoning)
    ledger.save_profile(profile)
    return {"profile": asdict(profile), "usage": {"input": reply.input_tokens, "output": reply.output_tokens}}
