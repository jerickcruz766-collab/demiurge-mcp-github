"""One-time authorizations for a locally selected image."""

import base64
import hashlib
import secrets
import time
from pathlib import Path

from .catalog import PROVIDERS
from .client import ProviderError, Reply, complete, select_model
from .credentials import stored_key
from .ledger import Ledger

VISION_PROVIDERS = ("gemini", "ollama")
MAX_IMAGE = 2 * 1024 * 1024


def read_image(path: Path) -> tuple[bytes, str]:
    if not path.is_file():
        raise ProviderError("Elige un archivo de imagen local.", 400)
    with path.open("rb") as handle:
        data = handle.read(MAX_IMAGE + 1)
    if len(data) > MAX_IMAGE:
        raise ProviderError("La imagen supera 2 MiB.", 400)
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return data, "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return data, "image/jpeg"
    raise ProviderError("Usa una imagen PNG o JPEG.", 400)


def authorize_image(ledger: Ledger, provider_id: str, path: Path, model: str | None) -> str:
    provider = PROVIDERS[provider_id]
    profile = ledger.profiles().get(provider_id)
    if profile is None or not profile.delegate:
        raise ProviderError("Activa primero ese proveedor mediante demiurge setup.", 400)
    if provider_id == "ollama" and model is None:
        raise ProviderError("Indica con --model el nombre de un modelo visual descargado.", 400)
    selected = select_model(provider, model or profile.model)
    full_path = path.resolve(strict=True)
    data, _ = read_image(full_path)
    token = secrets.token_urlsafe(24)
    now = time.time()
    with ledger.connect() as db:
        db.execute("DELETE FROM image_shares WHERE expires <= ?", (now,))
        db.execute(
            "INSERT INTO image_shares VALUES (?, ?, ?, ?, ?, ?)",
            (hashlib.sha256(token.encode()).hexdigest(), provider_id, selected, str(full_path),
             hashlib.sha256(data).hexdigest(), now + 600),
        )
    return token


def inspect_image(ledger: Ledger, image_id: str, question: str) -> Reply:
    if not 1 <= len(question.strip()) <= 4000 or not 1 <= len(image_id) <= 64:
        raise ProviderError("Indica una autorización de imagen y una pregunta breve.", 400)
    signature = hashlib.sha256(image_id.encode()).hexdigest()
    with ledger.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT provider, model, path, digest FROM image_shares WHERE token=? AND expires > ?",
            (signature, time.time()),
        ).fetchone()
        if row is None:
            raise ProviderError("La autorización de imagen expiró o ya se usó.", 404)
        db.execute("DELETE FROM image_shares WHERE token=?", (signature,))
    provider_id, model, path, digest = row
    profile = ledger.profiles().get(provider_id)
    if profile is None or not profile.delegate:
        raise ProviderError("El proveedor autorizado ya no está activo.", 403)
    data, mime = read_image(Path(path))
    if hashlib.sha256(data).hexdigest() != digest:
        raise ProviderError("La imagen cambió. Genera una autorización nueva.", 400)
    provider = PROVIDERS[provider_id]
    key = stored_key(provider, prefer_saved=True)
    encoded = base64.b64encode(data).decode("ascii")
    messages = [{"role": "user", "content": [
        {"type": "text", "text": question},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}},
    ]}]
    attempt_id = ledger.reserve(provider_id, remote=provider.key_env is not None)
    reply = None
    try:
        reply = complete(provider, model, messages, 512, key)
        return reply
    finally:
        ledger.finish(attempt_id, reply)
