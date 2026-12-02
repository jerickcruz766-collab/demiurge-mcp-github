"""Access API keys through the environment or a supported system vault."""

import os

from .catalog import Provider
from .client import ProviderError

SERVICE = "Demiurge MCP"
SYSTEM_BACKENDS = {
    "keyring.backends.Windows",
    "keyring.backends.macOS",
    "keyring.backends.SecretService",
    "keyring.backends.kwallet",
}


def system_vault():
    try:
        import keyring
    except ImportError:
        raise ProviderError("Para recordar claves, instala el extra secure con pip install '.[secure]'.") from None
    try:
        selected = keyring.get_keyring()
        available = getattr(selected, "backends", [selected])
        for backend in available:
            if type(backend).__module__ in SYSTEM_BACKENDS:
                return backend
    except Exception:
        pass
    raise ProviderError("No se encontró un almacén de claves del sistema compatible.")


def stored_key(provider: Provider, *, prefer_saved: bool = False) -> str | None:
    if provider.key_env is None:
        return None
    env_key = os.environ.get(provider.key_env, "").strip()
    if env_key and not prefer_saved:
        return env_key
    try:
        vault = system_vault()
        return vault.get_password(SERVICE, provider.key_env) or env_key or None
    except Exception:
        return env_key or None


def save_key(provider: Provider, key: str) -> None:
    if provider.key_env is None:
        return
    vault = system_vault()
    try:
        vault.set_password(SERVICE, provider.key_env, key)
    except Exception:
        raise ProviderError("El almacén del sistema no pudo guardar la clave.") from None


def forget_key(provider: Provider) -> None:
    if provider.key_env is None:
        return
    vault = system_vault()
    try:
        if vault.get_password(SERVICE, provider.key_env) is not None:
            vault.delete_password(SERVICE, provider.key_env)
    except Exception:
        raise ProviderError("El almacén del sistema no pudo eliminar la clave.") from None
