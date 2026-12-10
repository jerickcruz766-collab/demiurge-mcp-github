"""Render the same provider links in the public guide and the local proxy."""

from html import escape
from importlib.metadata import PackageNotFoundError, version as package_version
from importlib.resources import files

from .catalog import MODEL_MENU_PROVIDERS, PROVIDERS, model_reasoning_options

SIGNUP_PROVIDERS = ("openrouter", "groq", "gemini", "nvidia", "amd", "ollama", "opencode")
_PREFERRED_KEY_PROVIDERS = ("nvidia", "amd", "gemini", "vertex", "openai", "openrouter", "groq")
KEY_PROVIDERS = tuple(
    provider for provider in _PREFERRED_KEY_PROVIDERS
    if provider in PROVIDERS and PROVIDERS[provider].key_env and PROVIDERS[provider].endpoint is not None
)
KEY_PROVIDERS += tuple(
    provider for provider, config in PROVIDERS.items()
    if config.key_env and config.endpoint is not None and provider not in KEY_PROVIDERS
)
# Local models need no key, so they belong to the same front door as the APIs.
SETUP_PROVIDERS = KEY_PROVIDERS + (("ollama",) if PROVIDERS.get("ollama") and PROVIDERS["ollama"].endpoint else ())
LOCAL_ASSETS = '<link rel="stylesheet" href="/style.css">\n  <script src="/app.js" defer></script>'
CALL_TO_ACTION = {
    "nvidia": "Crear clave en NVIDIA Build",
    "amd": "Iniciar sesión en AMD Token Lab",
    "ollama": "Descargar Ollama",
    "opencode": "Abrir la descarga de OpenCode",
}


def release_label() -> str:
    """Return the installed release in the form shown to people."""
    try:
        installed = package_version("demiurge-mcp")
    except PackageNotFoundError:
        return ""
    return installed.replace("b", "-beta.", 1)


def connection_form(provider_id: str, *, expanded: bool = False) -> str:
    provider = PROVIDERS[provider_id]
    if provider.endpoint is None or provider.experimental:
        # External bridges are connected from the CLI only; the local dashboard
        # never asks for a bridge key or silently probes an external process.
        return ""
    name = escape(provider.name)
    key = (
        f"""<label for="api-key-{provider_id}">Clave de API de {name}</label>
            <input id="api-key-{provider_id}" name="key" type="password" placeholder="Pega tu clave de API"
                   required maxlength="512" autocomplete="off" spellcheck="false"
                   aria-describedby="key-hint-{provider_id}">
            <p class="key-hint" id="key-hint-{provider_id}" role="status"></p>
            <button class="secondary" type="button" data-move-key hidden></button>"""
        if provider.key_env else ""
    )
    optional_fallback = (
        '<label class="check"><input name="automatic" type="checkbox"> Usar mi saldo de AMD como respaldo automático</label>'
        '<button class="secondary" type="button" data-save-backup hidden>Guardar preferencia de respaldo</button>'
        if provider_id == "amd" else ""
    )
    # Model selection dropdown
    model_options = ""
    if provider.models:
        model_options = "".join(
            f'<option value="{escape(m)}" data-reasoning="{escape(",".join(model_reasoning_options(provider, m)))}"'
            f'{" selected" if m == provider.model else ""}>{escape(m)}</option>'
            for m in provider.models
        )
    model_tools = ""
    if provider_id in MODEL_MENU_PROVIDERS:
        model_tools = f"""
            <div class="model-actions" data-model-actions hidden>
              <p data-saved-model></p>
              <button class="secondary" type="button" data-refresh-models>Consultar catálogo</button>
              <div data-reasoning hidden>
                <label for="reasoning-{provider_id}" data-reasoning-label>Razonamiento</label>
                <select id="reasoning-{provider_id}" name="reasoning"></select>
              </div>
              <p>Probar un cambio usa una consulta breve del proveedor.</p>
              <button class="secondary" type="button" data-save-model>Probar y guardar modelo</button>
              <p class="provider-status" role="status" data-model-status></p>
            </div>"""
    model_select = (
        f"""<details class="model-options">
                <summary>Elegir modelo</summary>
                <label for="model-{provider_id}">Modelo de {name}</label>
                <select id="model-{provider_id}" name="model" required>
                  {model_options}
                </select>
                {model_tools}
              </details>"""
        if provider.models else
        f"""<details class="model-options">
                <summary>Elegir otro modelo</summary>
                <label for="model-{provider_id}">ID de modelo de {name}</label>
                <input id="model-{provider_id}" name="model" maxlength="200" placeholder="{escape(provider.model or '')}">
              </details>"""
    )
    return f"""
          <details class="activate"{' open' if expanded else ''}>
            <summary>{'Conectar mi clave' if key else f'Conectar {name}'}</summary>
            <form class="provider-form" method="post" action="/setup/connect" autocomplete="off" data-provider="{provider_id}">
              {key}
              {model_select}
              {optional_fallback}
              <p class="credential-note">{'Demiurge verifica la clave con ese proveedor y la guarda en el almacén de este equipo.' if key else f'Comprueba que {name} está en ejecución en este equipo antes de conectar.'}</p>
              <div class="provider-actions">
                <button type="submit" disabled>Conectar y probar</button>
                <button class="secondary" type="button" data-disconnect hidden>Desconectar</button>
              </div>
              <p class="provider-status" role="status"></p>
            </form>
          </details>"""


def provider_cards(providers: tuple[str, ...] = SIGNUP_PROVIDERS, *, interactive: bool = False,
                   expanded_forms: bool = False) -> str:
    cards = []
    for provider_id in providers:
        provider = PROVIDERS[provider_id]
        action = CALL_TO_ACTION.get(provider_id, f"Crear mi clave en {provider.name}")
        steps = "".join(f"<li>{escape(step)}</li>" for step in provider.steps)
        official_reference = escape(provider.reference)
        signup = {
            "amd": (official_reference, "Unirme al programa de AMD"),
            "nvidia": ("https://developer.nvidia.com/developer-program", "Unirme al programa de NVIDIA"),
        }.get(provider_id)
        signup_link = (f'<a href="{signup[0]}" target="_blank" rel="noopener noreferrer">{signup[1]}</a>'
                       if signup else "")
        reference = (
            "" if provider_id == "amd" else
            f'<a href="{official_reference}" target="_blank" rel="noopener noreferrer">Consultar la documentación</a>'
        )
        cards.append(f"""
        <article class="provider" id="proveedor-{provider_id}">
          <h3>{escape(provider.name)}</h3>
          {'<p class="provider-flag">Recomendado para empezar</p>' if provider_id == 'nvidia' else ''}
          <p>{escape(provider.access)}</p>
          <div class="provider-links">
            <a class="portal" href="{escape(provider.site)}" target="_blank" rel="noopener noreferrer">
              {escape(action)}
            </a>
            {signup_link}
          </div>
          <details>
            <summary>Ver pasos en {escape(provider.name)}</summary>
            <ol>{steps}</ol>
            {reference}
          </details>
          {connection_form(provider_id, expanded=expanded_forms) if interactive else ""}
        </article>""")
    return "\n".join(cards)


def render_page(*, practice: bool = False) -> str:
    web = files("demiurge").joinpath("web")
    if practice:
        styles = LOCAL_ASSETS
        extra = web.joinpath("practice.html").read_text(encoding="utf-8")
        rehearsal = web.joinpath("rehearsal.html").read_text(encoding="utf-8")
        back = '<a class="panel-back" href="/" data-panel-home>← Configuración y proveedores</a>'
        heading = "Panel de Demiurge"
        lead = ("Consulta la actividad local, prueba una consulta con la clave del proxy y copia la configuración "
                "de tu asistente.")
        activity = web.joinpath("activity.html").read_text(encoding="utf-8")
        next_step = ("Pega la clave local del proxy para probar una consulta o vuelve a la configuración "
                     "para conectar un proveedor.")
        title = "Panel de Demiurge"
    else:
        styles = (
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; '
            'base-uri \'none\'; form-action \'none\'">\n  <style>'
            + web.joinpath("style.css").read_text(encoding="utf-8") + "</style>"
        )
        extra = ""
        rehearsal = ""
        back = ""
        heading = "Activa tus APIs de modelos"
        lead = ("Elige un proveedor y abre su portal oficial. Inicia sesión allí y crea tu propia clave "
                "de API, que funciona como contraseña para tus programas.")
        next_step = "Para pegar y conectar tu clave, abre la aplicación Demiurge y elige la ficha del proveedor."
        title = "Activa tus APIs con Demiurge"
        activity = ""
    template = web.joinpath("index.html").read_text(encoding="utf-8")
    return (template.replace("<!-- assets -->", styles)
            .replace("<!-- title -->", title)
            .replace("<!-- back -->", back)
            .replace("<!-- heading -->", heading)
            .replace("<!-- lead -->", lead)
            .replace("<!-- activity -->", activity)
            .replace("<!-- rehearsal -->", rehearsal)
            .replace("<!-- providers -->", provider_cards(interactive=practice))
            .replace("<!-- next-step -->", next_step)
            .replace("<!-- practice -->", extra))


def render_key_setup(*, advanced: bool = False) -> str:
    web = files("demiurge").joinpath("web")
    template = web.joinpath("setup.html").read_text(encoding="utf-8")
    panel = ('<a class="portable-link" href="/panel" data-panel-link>'
             'Abrir panel <span aria-hidden="true">→</span></a>'
             if advanced else "")
    return (template.replace("<!-- assets -->", LOCAL_ASSETS)
            .replace("<!-- rehearsal -->", web.joinpath("rehearsal.html").read_text(encoding="utf-8"))
            .replace("<!-- advanced -->", panel)
            .replace("<!-- origin -->", "panel" if advanced else "chat")
            .replace("<!-- version -->", escape(release_label()))
            .replace("<!-- providers -->", provider_cards(SETUP_PROVIDERS, interactive=True, expanded_forms=True)))
