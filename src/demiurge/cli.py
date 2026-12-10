"""Command line for first-time setup and day-to-day use."""

import argparse
import getpass
import json
import secrets
import sqlite3
import sys
import warnings
from importlib.metadata import version
from pathlib import Path

from .catalog import PROVIDERS, guide, provider_for_request
from .client import PRACTICE_PROMPT, ProviderError, Reply, select_model
from .credentials import forget_key, save_key, stored_key, system_vault
from .ledger import Ledger, Profile
from .integration import CLIENTS
from .media import VISION_PROVIDERS
from .project_setup import PROJECT_CLIENTS
from .router import DELEGATION_ORDER, delegated_profiles, request, request_with_retries


def select_provider() -> str | None:
    print("Una API permite enviar preguntas a un modelo desde un programa.\n"
          "La clave de API funciona como una contraseña para ese servicio.\n"
          "Puedes completar la guía para un solo proveedor y añadir los demás después.\n")
    ids = list(PROVIDERS)
    for index, provider in enumerate(PROVIDERS.values(), 1):
        print(f"  {index}. {provider.name} · {provider.access}")
    while True:
        selection = input("\nElige un número o pulsa Enter para salir: ").strip()
        if not selection:
            return None
        if selection in tuple(str(index) for index in range(1, len(ids) + 1)):
            return ids[int(selection) - 1]
        print("Elige un número de la lista.")


def consent(question: str) -> bool:
    return input(f"{question} [s/N] ").strip().casefold() in {"s", "sí", "si"}


def read_key(provider_id: str) -> str | None:
    provider = PROVIDERS[provider_id]
    key = stored_key(provider)
    if key or provider.key_env is None:
        return key
    if not sys.stdin.isatty():
        raise ProviderError(f"Define {provider.key_env} o ejecuta demiurge setup en una terminal.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            key = getpass.getpass(f"Pega tu clave de {provider.name} (entrada oculta): ").strip()
    except getpass.GetPassWarning:
        raise ProviderError("La terminal no puede ocultar la entrada. Abre una terminal interactiva.") from None
    if not key:
        raise ProviderError("Se canceló la prueba. Puedes retomarla cuando tengas la clave.")
    return key


def show_reply(reply: Reply) -> None:
    text = "".join(char if char.isprintable() or char in "\n\t" else " " for char in reply.text)
    print(f"\n{text}\n")
    for label, count in (("entrada", reply.input_tokens), ("salida", reply.output_tokens)):
        print(f"Tokens de {label} reportados: {count if count is not None else 'sin dato'}")


def setup(args) -> None:
    if args.provider is None and not sys.stdin.isatty():
        raise ProviderError("Abre una terminal interactiva o usa setup PROVEEDOR --guide-only.")
    provider_id = args.provider or select_provider()
    if provider_id is None:
        return
    provider = PROVIDERS[provider_id]
    print(f"\n{guide(provider)}")
    if args.guide_only or provider.endpoint is None:
        return
    if not sys.stdin.isatty():
        raise ProviderError("Para completar el alta, abre una terminal interactiva.")
    provider = provider_for_request(provider_id)

    model = args.model
    if not model and not provider.model:
        model = input("\nCopia el ID del modelo que muestra tu portal, o Enter para salir: ").strip()
        if not model:
            return
    model = select_model(provider, model)
    print(f"\nDestino de la prueba {provider.endpoint}\nModelo {model}")
    if provider.experimental:
        print("Puente experimental: Demiurge no arranca ni controla este servicio. "
              "Comprueba antes que ya está en ejecución en tu equipo.")
    print(f"Pregunta de práctica «{PRACTICE_PROMPT}»")
    if provider.key_env:
        print("Es una sola petición. Si el proyecto tiene facturación, revisa antes sus condiciones.")
    elif provider.experimental:
        print("Es una sola petición al puente local. Revisa el ToS del sitio web que automatiza.")
    else:
        print("Elige un modelo local descargado y desactiva las funciones cloud en Ollama.")
    if not consent("¿Enviar ahora la pregunta de práctica?"):
        return
    key = read_key(provider_id)
    ledger = Ledger()
    reply = request(ledger, provider_id, model, PRACTICE_PROMPT, 512, key)
    show_reply(reply)
    print("\nPrueba completada. Los tokens son las unidades en que el modelo procesa el texto.")

    if provider_id in DELEGATION_ORDER:
        print(f"Al habilitar {provider.name} para MCP, las consultas delegadas se enviarán a este destino.")
        if key is not None:
            print("La clave se guardará en el almacén de credenciales del sistema.")
        if consent("¿Habilitarlo para futuras consultas desde tu asistente?"):
            automatic = provider_id != "amd" or consent("¿Usar también el saldo de AMD como respaldo automático?")
            if key is not None:
                save_key(provider, key)
            ledger.save_profile(Profile(provider_id, model, automatic))
            print("Proveedor habilitado. Ejecuta demiurge mcp-config para conectarlo a tu asistente.")


def ask_command(args) -> None:
    provider = PROVIDERS[args.provider]
    if provider.endpoint is None:
        raise ProviderError(guide(provider))
    if provider.key_env and not args.send:
        raise ProviderError(
            f"La consulta se enviaría a {provider.name}. Usa --send para autorizarla "
            "después de revisar el plan de tu cuenta y el contenido."
        )
    ledger = Ledger()
    profile = ledger.profiles().get(args.provider)
    model = select_model(provider, args.model or (profile.model if profile else None))
    prompt = args.prompt or PRACTICE_PROMPT
    if args.prompt_file:
        with args.prompt_file.open(encoding="utf-8-sig") as handle:
            prompt = handle.read(32_001)
    if not prompt.strip() or len(prompt) > 32_000:
        raise ProviderError("Escribe una pregunta de entre 1 y 32 000 caracteres.")
    show_reply(request_with_retries(
        ledger, args.provider, model, prompt, args.max_tokens, read_key(args.provider), args.retries,
    ))


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="demiurge", description="Primeros pasos con APIs de modelos y MCP")
    cli.add_argument("--version", action="version", version=f"%(prog)s {version('demiurge-mcp')}")
    commands = cli.add_subparsers(dest="command", required=True)
    wizard = commands.add_parser("setup", help="Inicia sesión, consigue una clave y prueba una API paso a paso")
    wizard.add_argument("provider", nargs="?", choices=PROVIDERS)
    wizard.add_argument("--guide-only", action="store_true", help="Muestra los pasos sin hacer peticiones")
    wizard.add_argument("--model", help="ID del modelo en el catálogo del proveedor")
    wizard.set_defaults(handler=setup)

    query = commands.add_parser("ask", help="Envía una pregunta a un proveedor concreto")
    query.add_argument("provider", choices=PROVIDERS)
    query.add_argument("--model")
    prompts = query.add_mutually_exclusive_group()
    prompts.add_argument("--prompt", help="Pregunta de texto. Por defecto usa una pregunta de práctica")
    prompts.add_argument("--prompt-file", type=Path, help="Lee una pregunta de un archivo UTF-8")
    query.add_argument("--max-tokens", type=token_limit, metavar="1..2048", default=512)
    query.add_argument("--send", action="store_true", help="Autoriza envío al proveedor en la nube seleccionado")
    query.add_argument("--retries", type=int, choices=(0, 1, 2), default=0,
                       help="Reintentos adicionales al mismo destino cuando el servicio devuelve errores transitorios")
    query.set_defaults(handler=ask_command)

    report = commands.add_parser("status", help="Muestra proveedores activos y consumo local")
    report.add_argument("--json", action="store_true", help="Muestra el informe como JSON")
    report.set_defaults(handler=status)
    disabled = commands.add_parser("disable", help="Desactiva un proveedor para consultas delegadas")
    disabled.add_argument("provider", choices=PROVIDERS)
    disabled.add_argument("--forget-key", action="store_true", help="Elimina también la clave del almacén de Demiurge")
    disabled.set_defaults(handler=disable)
    config = commands.add_parser("mcp-config", help="Genera la configuración stdio para un cliente")
    config.add_argument("client", nargs="?", choices=CLIENTS, default="claude-desktop")
    config.add_argument("--out", type=Path, help="Crea un archivo nuevo con la configuración")
    config.add_argument("--project-root", type=Path, help="Vincula la memoria a la carpeta del proyecto")
    config.set_defaults(handler=mcp_config)
    local = commands.add_parser("mcp", help="Inicia el servidor MCP local")
    local.add_argument("--project-root", type=Path)
    local.set_defaults(handler=mcp)
    project = commands.add_parser("install-project", help="Vincula Demiurge al proyecto y al cliente elegido")
    project.add_argument("--project-root", type=Path, default=Path.cwd())
    project.add_argument("--client", choices=PROJECT_CLIENTS, default="codex")
    project.add_argument("--skills", action="store_true", help="Añade las tres skills de planificación, verificación y continuidad")
    project.add_argument("--subagents", action="store_true", help="Incluye dos perfiles de revisión opcionales para Codex")
    project.set_defaults(handler=install_project)
    event = commands.add_parser("project-event", help="Procesa un evento de instalación por proyecto")
    event.add_argument("--project-root", type=Path, required=True)
    event.set_defaults(handler=project_event)
    agent = commands.add_parser("agent-check", help="Ejecuta las comprobaciones locales de un plan guardado")
    agent.add_argument("name", help="Nombre del plan guardado en Demiurge")
    agent.add_argument("--project-root", type=Path, default=Path.cwd())
    agent.add_argument("--revision", type=int, help="Revisión específica que se espera encontrar vigente")
    watch = agent.add_mutually_exclusive_group()
    watch.add_argument("--watch", type=int, metavar="SEGUNDOS", help="Espera cambios en los archivos del plan hasta 3600 segundos")
    watch.add_argument("--resume-watch", action="store_true", help="Retoma una espera guardada con el plazo original")
    agent.add_argument("--interval", type=int, default=5, help="Intervalo de seguimiento en segundos")
    agent.set_defaults(handler=agent_check_command)
    export = commands.add_parser("agent-export", help="Exporta la última revisión como cápsula para otro chat")
    export.add_argument("name")
    export.add_argument("--out", type=Path, required=True)
    export.add_argument("--project-root", type=Path, default=Path.cwd())
    export.set_defaults(handler=agent_export_command)
    portable = commands.add_parser("portable", help="Genera la página local de ida y vuelta para chats sin MCP")
    portable.add_argument("--out", type=Path, default=Path("Demiurge-Portatil.html"))
    portable.set_defaults(handler=portable_command)
    capsule = commands.add_parser("continue-capsule", help="Revisa una cápsula JSON o la guarda como un nuevo punto de control")
    capsule.add_argument("file", type=Path)
    capsule.add_argument("--name", help="Nombre nuevo del punto de control. Sin nombre, solo revisa.")
    capsule.add_argument("--project-root", type=Path, default=Path.cwd())
    capsule.set_defaults(handler=continue_capsule_command)
    remote = commands.add_parser("remote", help="Inicia MCP Streamable HTTP con clave local")
    remote.add_argument("--port", type=automatic_port, default=8000, help="Puerto local. Usa 0 para elegir uno libre.")
    remote.set_defaults(handler=remote_command)

    serve_cmd = commands.add_parser("serve", help="Alias de remote para iniciar el servidor MCP HTTP local")
    serve_cmd.add_argument("--port", type=automatic_port, default=8000, help="Puerto local. Usa 0 para elegir uno libre.")
    serve_cmd.add_argument("--host", choices=("127.0.0.1", "localhost"), default="127.0.0.1", help="Interfaz local")
    serve_cmd.add_argument("--daemon", action="store_true", help=argparse.SUPPRESS)
    serve_cmd.set_defaults(handler=remote_command)
    preview = commands.add_parser("chatgpt-preview", help="Prueba localmente las guías MCP para ChatGPT")
    preview.add_argument("--port", type=port_number, default=8001)
    preview.set_defaults(handler=chatgpt_preview_command)
    work = commands.add_parser("prepare-work", help="Prepara el catálogo de plugins local para Work de escritorio")
    work.add_argument("--project", type=Path, default=Path.cwd())
    work.set_defaults(handler=prepare_work_command)
    proxy = commands.add_parser("proxy", help="Abre el proxy de texto y la prueba en el navegador")
    proxy.add_argument("--port", type=port_number, default=8787)
    proxy.add_argument("--fallback", action="store_true", help="Permite reenviar solicitudes auto sin streaming a otro destino")
    proxy.set_defaults(handler=proxy_command)
    dashboard = commands.add_parser("start", help="Abre el panel web y activa el cambio automático de proveedor")
    dashboard.add_argument("--port", type=automatic_port, default=0, help="Puerto local. El 0 elige uno libre.")
    dashboard.set_defaults(handler=dashboard_command)
    setup_ui = commands.add_parser(
        "open-ui", help="Abre el panel local de Demiurge en su URL estable",
    )
    setup_ui.add_argument("--port", type=automatic_port, default=0,
                          help="Puerto local fijo. El 0 reutiliza el guardado y, si falta, elige uno libre.")
    setup_ui.set_defaults(handler=open_ui_command)
    panel = commands.add_parser("panel-serve", help=argparse.SUPPRESS)
    panel.add_argument("--port", type=automatic_port, default=0)
    panel.add_argument("--idle-timeout", type=positive_timeout, default=1200.0)
    panel.add_argument("--setup-only", action="store_true", help=argparse.SUPPRESS)
    panel.add_argument("--open", action="store_true", help=argparse.SUPPRESS)
    panel.add_argument("--strict-port", action="store_true", help=argparse.SUPPRESS)
    panel.set_defaults(handler=panel_serve_command)
    guide_web = commands.add_parser("guide-web", help="Genera la página de alta con enlaces oficiales")
    guide_web.add_argument("--out", type=Path, default=Path("activa-tus-apis.html"))
    guide_web.set_defaults(handler=guide_web_command)
    commands.add_parser("proxy-key", help="Genera una clave aleatoria para las APIs locales").set_defaults(
        handler=lambda _args: print(secrets.token_urlsafe(32)),
    )
    bundle = commands.add_parser("pack-mcpb", help="Crea un paquete para Claude Desktop")
    bundle.add_argument("--out", type=Path, default=Path("demiurge.mcpb"))
    bundle.set_defaults(handler=pack_command)
    image = commands.add_parser("share-image", help="Autoriza una imagen local para una sola consulta MCP")
    image.add_argument("provider", choices=VISION_PROVIDERS)
    image.add_argument("path", type=Path)
    image.add_argument("--model")
    image.add_argument("--send", action="store_true", help="Autoriza el envío de la imagen a Google AI Studio")
    image.set_defaults(handler=share_image_command)
    commands.add_parser("demo", help="Prueba una comparación simulada sin red ni cuentas").set_defaults(handler=demo)
    comparison = commands.add_parser("compare", help="Compara sesiones de Claude Code o Codex")
    comparison.add_argument("manifest", type=Path)
    comparison.set_defaults(handler=compare)
    return cli


def token_limit(value: str) -> int:
    try:
        count = int(value)
    except ValueError:
        count = 0
    if not 1 <= count <= 2048:
        raise argparse.ArgumentTypeError("elige un número entero entre 1 y 2048")
    return count


def port_number(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        port = 0
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("elige un puerto entre 1 y 65535")
    return port


def automatic_port(value: str) -> int:
    return 0 if value == "0" else port_number(value)


def positive_timeout(value: str) -> float:
    try:
        timeout = float(value)
    except ValueError:
        timeout = 0.0
    if not 0 < timeout <= 7 * 24 * 60 * 60 or timeout != timeout:
        raise argparse.ArgumentTypeError("elige un tiempo positivo en segundos")
    return timeout


def status(args) -> None:
    ledger = Ledger()
    output = ledger.status()
    output["enabled_for_mcp"] = [
        {"provider": profile.provider, "model": profile.model} for profile in delegated_profiles(ledger)
    ]
    if args.json:
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return
    print("Proveedores habilitados para MCP")
    if not output["enabled_for_mcp"]:
        print("  Elige un proveedor con demiurge setup para empezar.")
    for entry in output["enabled_for_mcp"]:
        print(f"  {PROVIDERS[entry['provider']].name} · {entry['model']}")
    print(f"\nUso local del {output['day_utc']} (UTC)")
    if not output["today"]:
        print("  Todavía no hay peticiones registradas.")
    for entry in output["today"]:
        provider_name = PROVIDERS[entry["provider"]].name
        print(f"  {provider_name} · {entry['attempts']} intentos · {entry['completed']} respuestas")
        for label in ("input", "output"):
            name = "entrada" if label == "input" else "salida"
            count = entry[f"reported_{label}_tokens"]
            samples = entry[f"{label}_samples"]
            print(f"    Tokens de {name}: {count if count is not None else 'sin dato'} ({samples} respuestas)")
    limits = output["local_remote_limits"]
    print(f"\nTope de esta instalación por servicio remoto: {limits['requests_per_minute']} "
          f"por minuto y {limits['requests_per_day']} al día.")


def disable(args) -> None:
    Ledger().disable(args.provider)
    print(f"{PROVIDERS[args.provider].name} desactivado para consultas delegadas.")
    if args.forget_key:
        forget_key(PROVIDERS[args.provider])


def mcp_config(args) -> None:
    from .integration import client_config

    config = client_config(args.client, project_root=args.project_root)
    if args.out:
        with args.out.open("x", encoding="utf-8") as handle:
            handle.write(config.rstrip() + "\n")
        print(f"Configuración guardada en {args.out.resolve()}")
    else:
        print(config.rstrip())


def mcp(args) -> None:
    try:
        from .mcp_server import run
    except ModuleNotFoundError as exc:
        if exc.name not in {"mcp", "mcp.server"}:
            raise
        raise ProviderError("Instala el extra MCP con python -m pip install '.[mcp,secure]'.") from None
    run(args.project_root)


def install_project(args) -> None:
    from .project_setup import install_client_project, install_codex_agents, install_project_skills
    from .workspace import Workspace

    workspace = Workspace.bind(args.project_root)
    if args.subagents and args.client != "codex":
        raise ValueError("Los perfiles --subagents se instalan con --client codex.")
    install_client_project(workspace, args.client)
    if args.skills:
        skills = install_project_skills(workspace, args.client)
        print("Skills del proyecto: " + ", ".join(path.parent.name for path in skills) + ".")
    if args.subagents:
        profiles = install_codex_agents(workspace)
        print("Perfiles de Codex disponibles: " + ", ".join(profile.stem for profile in profiles) + ".")
    print(f"Demiurge vinculado a {workspace.root.name} para {args.client}. Abre una sesión nueva en esa carpeta.")
    if args.client == "codex":
        print("Revisa los hooks del proyecto en Codex cuando los muestre.")


def project_event(args) -> None:
    from .project_setup import handle_project_event
    from .workspace import Workspace

    try:
        raw = sys.stdin.buffer.read(1_048_577)
        if len(raw) > 1_048_576:
            return
        result = handle_project_event(Workspace.bind(args.project_root), json.loads(raw))
    except (ValueError, OSError, RuntimeError, sqlite3.Error):
        # A missing or unknown hook event should not interrupt the user's normal work.
        return
    if result is not None:
        print(json.dumps(result, ensure_ascii=False))


def agent_check_command(args) -> None:
    from .agent import run_project_checks, watch_project_checks
    from .workspace import Workspace

    workspace = Workspace.bind(args.project_root)
    store = workspace.store()
    if args.watch is None and not args.resume_watch:
        result = run_project_checks(store, workspace, args.name, args.revision)
    else:
        result = watch_project_checks(store, workspace, args.name, args.revision, seconds=args.watch, interval=args.interval)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def portable_command(args) -> None:
    from .continuation import portable_page

    with args.out.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(portable_page())
    print(f"Abre esta página en el navegador: {args.out.resolve()}")


def agent_export_command(args) -> None:
    from .continuation import export_plan
    from .workspace import Workspace

    document = export_plan(Workspace.bind(args.project_root).store(), args.name)
    with args.out.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(document, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(f"Resumen preparado en {args.out.resolve()}")


def continue_capsule_command(args) -> None:
    from .continuation import CAPSULE_DIGEST_LIMIT, continue_capsule
    from .workspace import Workspace

    with args.file.open("rb") as handle:
        raw = handle.read(CAPSULE_DIGEST_LIMIT + 1)
    if len(raw) > CAPSULE_DIGEST_LIMIT:
        raise ValueError("Usa un archivo JSON de hasta 5 MiB.")
    body = raw.decode("utf-8-sig")
    store = Workspace.bind(args.project_root).store() if args.name else None
    result = continue_capsule(store, body, args.name)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def proxy_command(args) -> None:
    from .proxy import serve

    serve(args.port, fallback=args.fallback)


def dashboard_command(args) -> None:
    from .proxy import start_dashboard

    start_dashboard(args.port)


def open_ui_command(args) -> None:
    from .proxy import serve_setup_window

    serve_setup_window(args.port)


def panel_serve_command(args) -> None:
    from .proxy import serve_panel_process

    serve_panel_process(args.port, idle_timeout=args.idle_timeout, setup_only=args.setup_only,
                        open_browser=args.open, strict_port=args.strict_port)


def guide_web_command(args) -> None:
    from .web_ui import render_page

    with args.out.open("x", encoding="utf-8") as handle:
        handle.write(render_page())
    print(f"Abre esta página en tu navegador: {args.out.resolve()}")


def remote_command(args) -> None:
    try:
        from .mcp_server import run_http
    except ModuleNotFoundError as exc:
        if exc.name not in {"mcp", "mcp.server"}:
            raise
        raise ProviderError("Instala el extra MCP con python -m pip install '.[mcp,secure]'.") from None
    run_http(args.port)


def pack_command(args) -> None:
    from .integration import pack_mcpb

    pack_mcpb(args.out)
    print(f"Paquete creado en {args.out.resolve()}")


def chatgpt_preview_command(args) -> None:
    try:
        from .mcp_server import create_chatgpt_preview
    except ModuleNotFoundError as exc:
        if exc.name not in {"mcp", "mcp.server"}:
            raise
        raise ProviderError("Instala el extra MCP con python -m pip install '.[mcp]'.") from None
    create_chatgpt_preview(args.port).run(transport="streamable-http")


def prepare_work_command(args) -> None:
    from .integration import prepare_work_plugin

    print(f"Catálogo local disponible en {prepare_work_plugin(args.project)}")


def share_image_command(args) -> None:
    from .media import authorize_image

    if args.provider == "gemini" and not args.send:
        raise ProviderError("Usa --send para autorizar que Google AI Studio reciba la imagen.", 400)
    token = authorize_image(Ledger(), args.provider, args.path, args.model)
    print("Comparte este identificador con inspect_visual. Caduca en diez minutos y es de un solo uso.")
    print(token)


def demo(_args) -> None:
    from .evaluation import demo_report

    print("Demostración sin red ni claves. Todos los datos de esta pantalla son simulados.")
    print(f"\nPregunta de práctica «{PRACTICE_PROMPT}»")
    show_reply(Reply("Una clave de API autoriza a un programa a usar un servicio.", 16, 15))
    print("\nAsí se puede comparar el consumo de un agente entre varias tareas.\n")
    print(demo_report())


def compare(args) -> None:
    from .evaluation import compare_manifest

    print(compare_manifest(args.manifest))


def main() -> int:
    cli = parser()
    args = cli.parse_args()
    try:
        args.handler(args)
    except (EOFError, KeyboardInterrupt):
        print("\nOperación cancelada.", file=sys.stderr)
        return 130
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0
