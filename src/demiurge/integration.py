"""Generate client configuration snippets and the local Desktop bundle."""

import json
import re
import sys
from importlib.metadata import distribution, version
from importlib.resources import files
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

CLIENTS = ("claude-desktop", "claude-code", "codex", "opencode", "opencode-v2", "gemini", "antigravity")


def client_config(client: str, python: str | None = None, *, project_root: Path | None = None) -> str:
    executable = python or sys.executable
    args = ["-m", "demiurge", "mcp"]
    if project_root is not None:
        args.extend(("--project-root", str(project_root.resolve(strict=True))))
    if client == "codex":
        return (
            "[mcp_servers.demiurge]\n"
            f"command = {json.dumps(executable, ensure_ascii=False)}\n"
            f"args = {json.dumps(args, ensure_ascii=False)}\n"
            "tool_timeout_sec = 200\n"
        )
    if client in {"opencode", "opencode-v2"}:
        server = {"type": "local", "command": [executable, *args]}
        if client == "opencode":
            mcp = {"demiurge": {**server, "enabled": True}}
        else:
            mcp = {"servers": {"demiurge": {**server, "codemode": False}}}
        return json.dumps({
            "$schema": "https://opencode.ai/config.json",
            "mcp": mcp,
        }, ensure_ascii=False, indent=2)
    return json.dumps(
        {"mcpServers": {"demiurge": {"command": executable, "args": args}}},
        ensure_ascii=False, indent=2,
    )


def prepare_work_plugin(project: Path) -> Path:
    project = project.resolve(strict=True)
    marketplace_path = project / ".agents" / "plugins" / "marketplace.json"
    plugin_path = project / "dist" / "chatgpt-work" / "demiurge-local"
    manifest = {
        "name": "demiurge-local",
        "version": version("demiurge-mcp").replace("b", "-beta.", 1),
        "description": "Demiurge MCP y tus proveedores configurados en este equipo.",
        "license": "MIT",
        "extensions": {"com.openai": {"interface": {"displayName": "Demiurge local"}}},
    }
    mcp = {"mcpServers": {"demiurge": {
        "type": "stdio", "command": sys.executable, "args": ["-m", "demiurge", "mcp"],
    }}}
    marketplace = {
        "name": "demiurge-development",
        "interface": {"displayName": "Demiurge · Desarrollo local"},
        "plugins": [{
            "name": manifest["name"],
            "source": {"source": "local", "path": "./" + plugin_path.relative_to(project).as_posix()},
            "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
            "category": "Productivity",
        }],
    }
    manifest_path = plugin_path / "plugin.json"
    artifacts = {manifest_path: manifest, plugin_path / "mcp.json": mcp, marketplace_path: marketplace}
    update_manifest = False
    for path, content in artifacts.items():
        if not path.exists():
            continue
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved != content:
            previous = saved.get("version") if isinstance(saved, dict) else None
            if (path == manifest_path and isinstance(previous, str)
                    and re.fullmatch(r"\d+\.\d+\.\d+(?:-beta\.\d+)?", previous)
                    and saved == {**manifest, "version": previous}):
                update_manifest = True
                continue
            raise FileExistsError(f"Ya existe una configuración distinta en {path}.")
    for path, content in artifacts.items():
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as handle:
                json.dump(content, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
    if update_manifest:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=plugin_path, delete=False) as handle:
            temporary = Path(handle.name)
        try:
            temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temporary.replace(manifest_path)
        finally:
            temporary.unlink(missing_ok=True)
    return marketplace_path


def pack_mcpb(output: Path) -> None:
    package = files("demiurge")
    release = version("demiurge-mcp")
    manifest = {
        "manifest_version": "0.4",
        "name": "demiurge-mcp",
        "display_name": "Demiurge MCP",
        "version": release.replace("b", "-beta.", 1),
        "description": "Inicio guiado en APIs y consultas técnicas con proveedores autorizados.",
        "long_description": (
            "Empieza en el chat con «Practiquemos con Demiurge sin clave». "
            "Para conectar una API, pide «Abre la configuración de Demiurge». "
            "El formulario local se abre automáticamente y conserva las claves en el almacén del sistema."
        ),
        "author": {"name": "Demiurge contributors"},
        "license": "MIT",
        "user_config": {"project_folder": {
            "type": "directory", "title": "Carpeta del proyecto",
            "description": "Vincula la memoria local a esta carpeta. Puedes dejarla vacía para usar el modo general.",
            "required": False, "default": "",
        }},
        "server": {
            "type": "uv",
            "entry_point": "server.py",
            "mcp_config": {
                "command": "uv",
                "args": ["run", "--directory", "${__dirname}", "server.py", "${user_config.project_folder}"],
            },
        },
    }
    project = """[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "demiurge-mcp"
version = "@release@"
requires-python = ">=3.10"
dependencies = ["mcp>=1.30,<2", "keyring>=25,<26", "tomli>=2.0; python_version < '3.11'"]

[tool.setuptools.packages.find]
where = ["src"]

[tool.setuptools.package-data]
demiurge = ["web/*", "skills/*/SKILL.md"]
"""
    with output.open("xb") as handle, ZipFile(handle, "w", ZIP_DEFLATED) as archive:
        def add(name: str, data: str | bytes) -> None:
            entry = ZipInfo(name)
            entry.create_system = 3
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)

        add("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        add("pyproject.toml", project.replace("@release@", release))
        add("server.py", "from pathlib import Path\nfrom sys import argv\nfrom demiurge.mcp_server import run\n\n"
                         "folder = Path(argv[1]) if len(argv) > 1 and argv[1] else None\n"
                         "run(folder if folder is not None and folder.is_absolute() else None)\n")
        for resource in sorted(package.iterdir(), key=lambda item: item.name):
            if resource.is_file() and resource.name.endswith(".py"):
                add("src/demiurge/" + resource.name, resource.read_bytes())
        for resource in sorted(package.joinpath("web").iterdir(), key=lambda item: item.name):
            if resource.is_file():
                add("src/demiurge/web/" + resource.name, resource.read_bytes())
        for directory in sorted(package.joinpath("skills").iterdir(), key=lambda item: item.name):
            document = directory.joinpath("SKILL.md")
            if document.is_file():
                add(f"src/demiurge/skills/{directory.name}/SKILL.md", document.read_bytes())
        for resource in sorted(distribution("demiurge-mcp").files or (), key=str):
            if resource.parent.name == "licenses" and resource.name in {"LICENSE", "THIRD_PARTY_NOTICES.md"}:
                add(resource.name, resource.read_binary())
