"""Provider onboarding and explicitly enabled inference destinations."""

import os
import re
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Provider:
    """A destination offered by the catalog.

    ``experimental`` marks bridges that depend on an external service we do not
    control (a browser MCP or a local shim). They are documented here, stay out
    of the setup cards and are only used when the user connects them explicitly.
    ``timeout`` overrides the default read timeout in seconds.
    """

    name: str
    access: str
    site: str
    reference: str
    steps: tuple[str, ...]
    endpoint: str | None = None
    key_env: str | None = None
    model: str | None = None
    models: tuple[str, ...] = ()
    experimental: bool = False
    timeout: int | None = None


PROVIDERS = {
    "openrouter": Provider(
        "OpenRouter",
        "Modelos gratuitos con límite de uso",
        "https://openrouter.ai/settings/keys",
        "https://openrouter.ai/openrouter/free",
        (
            "Abre la página de claves e inicia sesión o crea una cuenta.",
            "En API Keys, crea una clave, ponle un nombre y cópiala para la prueba.",
            "Usa openrouter/free para practicar con los modelos gratuitos.",
        ),
        "https://openrouter.ai/api/v1/chat/completions",
        "OPENROUTER_API_KEY",
        "openrouter/free",
    ),
    "groq": Provider(
        "GroqCloud",
        "Plan Free con límites por modelo y organización",
        "https://console.groq.com/keys",
        "https://console.groq.com/docs/rate-limits",
        (
            "Crea una cuenta o inicia sesión en Groq Console.",
            "Elige tu proyecto y verifica que tu organización usa el plan Free.",
            "En API Keys, crea una clave para ese proyecto y cópiala.",
        ),
        "https://api.groq.com/openai/v1/chat/completions",
        "GROQ_API_KEY",
        "openai/gpt-oss-20b",
    ),
    "gemini": Provider(
        "Google AI Studio",
        "Nivel gratuito en proyectos y modelos elegibles",
        "https://aistudio.google.com/api-keys",
        "https://ai.google.dev/gemini-api/docs/pricing",
        (
            "Inicia sesión con tu cuenta de Google y abre API Keys.",
            "Usa un proyecto de AI Studio sin facturación habilitada y copia su clave Gemini.",
            "Para practicar, usa texto de ejemplo. Revisa las condiciones de datos del plan gratuito.",
        ),
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "GEMINI_API_KEY",
        "gemini-3.8-flash",
    ),
    "nvidia": Provider(
        "NVIDIA NIM",
        "Acceso para prototipos mediante NVIDIA Developer, según el modelo",
        "https://build.nvidia.com/explore/discover?modal=api-key",
        "https://docs.api.nvidia.com/nim/docs/api-quickstart",
        (
            "Inicia sesión en NVIDIA Build y únete al programa NVIDIA Developer si se solicita.",
            "Pulsa Get API Key y luego Generate Key si todavía no tienes clave de NVIDIA Build.",
            "Copia la clave al formulario local. Puedes cambiar el modelo después de conectar.",
            "Comprueba en el catálogo que el endpoint está disponible para tu cuenta.",
        ),
        "https://integrate.api.nvidia.com/v1/chat/completions",
        "NVIDIA_API_KEY",
        "google/gemma-4-31b-it",
        models=(
            "google/gemma-4-31b-it",
            "meta/llama-3.1-405b-instruct",
            "meta/llama-3.1-70b-instruct",
            "meta/llama-3.1-8b-instruct",
            "microsoft/phi-3.5-mini-instruct",
            "nvidia/nemotron-3-ultra-550b-a55b",
        ),
    ),
    "amd": Provider(
        "AMD Token Lab",
        "Acceso y saldo sujetos al programa de AMD",
        "https://notebooks.amd.com/tokenlab",
        "https://developer.amd.com/ai-developer-program/",
        (
            "Únete al AMD AI Developer Program desde la referencia oficial.",
            "Abre Token Lab y selecciona AMD AI Developer Program (Global) Login.",
            "En Token Lab, genera tu clave de API si tu cuenta tiene acceso y pégala en el formulario local.",
            "Comprueba el saldo y la vigencia en el portal. La prueba de conexión puede consumir una parte del saldo.",
        ),
        "https://api.tokenlab.amd.com/v1/chat/completions",
        "TOKENLAB_API_KEY",
        "Qwen3.8-27B",
        models=(
            "Qwen3.8-27B",
            "DeepSeek-V4.1-Flash",
            "Gemma-4-31B-IT",
            "Llama-3.1-70B",
            "Llama-3.1-8B",
        ),
    ),
    "ollama": Provider(
        "Ollama",
        "Modelo en tu equipo, sin cuenta ni clave para inferencia local",
        "https://ollama.com/download",
        "https://docs.ollama.com/faq",
        (
            "Instala Ollama desde su sitio oficial y abre la aplicación.",
            "Activa el modo local en ajustes o define OLLAMA_NO_CLOUD=1 y reinicia el servicio.",
            "Descarga un modelo pequeño, por ejemplo con ollama pull qwen2.5:1.5b.",
            "Confirma el nombre exacto con ollama list y úsalo en la prueba.",
        ),
        "http://127.0.0.1:11434/v1/chat/completions",
        model="qwen2.5:1.5b",
    ),
    "muse": Provider(
        "Muse (Muse-Chat-MCP)",
        "Experimental. Meta Muse con tu sesión de Chrome mediante un shim local. Sin clave.",
        "https://github.com/duclm1x1/Muse-Chat-MCP",
        "https://github.com/duclm1x1/Muse-Chat-MCP#use-the-openai-compatible-shim",
        (
            "Instala Node.js 18 o superior y clona Muse-Chat-MCP en una carpeta propia.",
            "Ejecuta npm install y después npm run selftest para iniciar sesión una vez en tu cuenta de Meta.",
            "Arranca el servidor con node muse-server.mjs. El shim OpenAI-compatible escucha en 127.0.0.1:8787.",
            "Comprueba con curl http://127.0.0.1:8787/v1/models que el shim responde antes de conectar.",
            "Demiurge solo habla con el shim local; la sesión del navegador y el ToS de Muse son tuyos.",
        ),
        "http://127.0.0.1:8787/v1/chat/completions",
        model="muse-spark-1.3",
        models=(
            "muse-spark-1.3",
            "muse",
        ),
        experimental=True,
        timeout=240,
    ),
    "agentify": Provider(
        "Agentify Desktop",
        "Experimental. MCP externo para ChatGPT, Claude, Gemini, AI Studio, Perplexity y Grok. Sin clave.",
        "https://github.com/agentify-sh/desktop",
        "https://github.com/agentify-sh/desktop#mcp-server",
        (
            "Instala Node.js 20 o superior y arranca Agentify con npx @agentify/desktop.",
            "En el centro de control, abre una pestaña del sitio web e inicia sesión con tu cuenta.",
            "Registra el servidor MCP con npx @agentify/desktop mcp en tu cliente MCP.",
            "Demiurge no puede usar este proveedor por HTTP: Agentify expone tools MCP agentify_*, no Chat Completions.",
            "Se documenta para delegar desde el cliente MCP. Para Demiurge, usa Muse o un proveedor con API.",
        ),
        experimental=True,
    ),
    "github": Provider(
        "GitHub Models",
        "Servicio retirado el 30 de julio de 2026",
        "https://docs.github.com/en/github-models",
        "https://docs.github.com/en/github-models",
        (
            "GitHub retiró la API de inferencia. Para esta práctica puedes elegir Groq u OpenRouter.",
        ),
    ),
    "opencode": Provider(
        "OpenCode",
        "Los modelos gratuitos se usan desde el cliente OpenCode",
        "https://opencode.ai/download",
        "https://opencode.ai/docs/console/api/inference/",
        (
            "Instala y abre OpenCode desde su sitio oficial.",
            "Abre el selector de modelos y elige uno que OpenCode identifique como gratuito.",
            "También puedes conectar el servidor MCP de Demiurge a OpenCode para usar los proveedores activados aquí.",
        ),
    ),
    "vertex": Provider(
        "Google Cloud Vertex AI",
        "Google Cloud con facturación o créditos propios. Uso directo.",
        "https://console.cloud.google.com/vertex-ai",
        "https://docs.cloud.google.com/vertex-ai/generative-ai/docs/migrate/openai/overview",
        (
            "Entra a Google Cloud, selecciona un proyecto y habilita Vertex AI según la guía oficial.",
            "Usa gcloud auth login. Asigna el ID del proyecto a DEMIURGE_VERTEX_PROJECT.",
            "Asigna la salida de gcloud auth print-access-token a GOOGLE_CLOUD_ACCESS_TOKEN.",
            "Copia un ID de modelo compatible de Vertex AI. Verifica el coste antes de enviar.",
        ),
        "https://aiplatform.googleapis.com",
        "GOOGLE_CLOUD_ACCESS_TOKEN",
    ),
    "openai": Provider(
        "OpenAI API",
        "Saldo o facturación propios. Uso directo.",
        "https://platform.openai.com/api-keys",
        "https://developers.openai.com/api/docs/quickstart",
        (
            "Inicia sesión en la plataforma de OpenAI y elige tu proyecto.",
            "Comprueba el saldo y los límites. Crea una clave en API Keys y guárdala en un lugar seguro.",
            "Elige el ID de un modelo disponible mediante Chat Completions y revisa su tarifa.",
        ),
        "https://api.openai.com/v1/chat/completions",
        "OPENAI_API_KEY",
    ),
}

MODEL_MENU_PROVIDERS = ("nvidia", "amd")

# Configure concrete API fields for the models with a known Chat Completions contract.
MODEL_REASONING = {
    ("NVIDIA_API_KEY", "google/gemma-4-31b-it"): ("thinking", ("off", "on")),
    ("NVIDIA_API_KEY", "nvidia/nemotron-3-ultra-550b-a55b"): ("thinking", ("off", "medium", "on")),
    ("NVIDIA_API_KEY", "nvidia/nemotron-3-ultra"): ("thinking", ("off", "medium", "on")),
    ("NVIDIA_API_KEY", "moonshotai/kimi-k3.1-pro"): ("effort", ("low", "high", "max")),
    ("TOKENLAB_API_KEY", "deepseek-v4.1-flash"): ("effort", ("low", "high")),
    ("TOKENLAB_API_KEY", "gemma-4-31b-it"): ("thinking", ("off", "on")),
}


def model_reasoning_options(provider: Provider, model: str) -> tuple[str, ...]:
    return MODEL_REASONING.get((provider.key_env, model.casefold()), ("", ()))[1]


def guide(provider: Provider) -> str:
    lines = [provider.name, provider.access, f"Abre en tu navegador {provider.site}", ""]
    lines.extend(f"{index}. {step}" for index, step in enumerate(provider.steps, 1))
    lines.append(f"Referencia oficial {provider.reference}")
    return "\n".join(lines)


def provider_for_request(provider_id: str) -> Provider:
    provider = PROVIDERS[provider_id]
    if provider_id != "vertex":
        return provider
    project = os.environ.get("DEMIURGE_VERTEX_PROJECT", "")
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,20}", project):
        raise ValueError("Define DEMIURGE_VERTEX_PROJECT con el ID o número de tu proyecto Google Cloud.")
    return replace(
        provider,
        endpoint=f"https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/endpoints/openapi/chat/completions",
    )
