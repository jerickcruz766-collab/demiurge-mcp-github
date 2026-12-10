"""Perfil local del proyecto: estructura, tecnologías, comandos y convenciones.

El perfil se construye leyendo solo archivos de texto seleccionados dentro del workspace.
No ejecuta comandos, no sigue enlaces y no guarda contenido de archivos: guarda hechos
agregados y rutas relativas. Se usa para que el subagente no invente tecnologías ni rutas.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
from pathlib import Path
from typing import Iterable

try:
    import tomllib
except ImportError:  # Python 3.10
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None

from .ledger import Ledger
from .workspace import Workspace

PROFILE_VERSION = 1
MAX_FILES = 800
MAX_TEXT_BYTES = 512 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024
MAX_TOP_LEVEL = 40
MAX_LIST = 20
PROFILE_MAX_AGE = 300

SKIP_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules", "dist", "build",
    "tmp", "temp", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".tox", ".nox", "coverage", "htmlcov", ".next", ".nuxt", ".svelte-kit", "target",
    "vendor", "Pods", "obj", ".idea", ".vscode", "logs", "log",
}
TEXT_EXTENSIONS = {
    ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".html", ".htm",
    ".css", ".scss", ".sass", ".less", ".md", ".mdx", ".json", ".jsonc", ".toml",
    ".yaml", ".yml", ".txt", ".cfg", ".ini", ".go", ".rs", ".java", ".kt", ".kts",
    ".cs", ".php", ".rb", ".swift", ".c", ".h", ".cpp", ".hpp", ".sql", ".sh",
    ".ps1", ".bat", ".cmake", ".gradle", ".xml", ".env.example",
}
ALLOWED_HIDDEN = {
    ".editorconfig", ".prettierrc", ".prettierrc.json", ".prettierrc.js",
    ".eslintrc", ".eslintrc.json", ".eslintrc.js", ".eslintrc.cjs", ".ruff.toml",
    ".gitignore", ".dockerignore", ".npmrc", ".nvmrc", ".python-version",
}
LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Cargo.lock", "go.sum"}
MANIFESTS = {
    "package.json": "node", "pyproject.toml": "python", "requirements.txt": "python",
    "setup.py": "python", "setup.cfg": "python", "Cargo.toml": "rust", "go.mod": "go",
    "composer.json": "php", "Gemfile": "ruby", "Makefile": "make",
    "docker-compose.yml": "docker", "docker-compose.yaml": "docker", "Dockerfile": "docker",
}
LANGUAGE_BY_EXT = {
    ".py": "Python", ".pyi": "Python", ".js": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    ".html": "HTML", ".htm": "HTML", ".css": "CSS", ".scss": "SCSS", ".sass": "Sass",
    ".less": "Less", ".md": "Markdown", ".mdx": "MDX", ".json": "JSON", ".jsonc": "JSONC",
    ".toml": "TOML", ".yaml": "YAML", ".yml": "YAML", ".go": "Go", ".rs": "Rust",
    ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".cs": "C#", ".php": "PHP",
    ".rb": "Ruby", ".swift": "Swift", ".c": "C", ".h": "C", ".cpp": "C++", ".hpp": "C++",
    ".sql": "SQL", ".sh": "Shell", ".ps1": "PowerShell", ".bat": "Batch",
}
SOURCE_DIRS = ("src", "app", "lib", "pkg", "internal", "cmd", "components", "pages", "api", "server", "client", "frontend", "backend", "packages")
TEST_DIRS = ("tests", "test", "spec", "__tests__", "e2e")
DOC_NAMES = ("README.md", "README.rst", "AGENTS.md", "CONTRIBUTING.md", "CHANGELOG.md", "docs")
COMPONENT_DIRS = ("components", "pages", "views", "ui", "layouts", "widgets")
ASSET_DIRS = ("public", "assets", "static", "images", "img", "media")
ENTRY_CANDIDATES = (
    "src/main.py", "main.py", "app.py", "manage.py", "server.py", "wsgi.py", "asgi.py",
    "src/index.ts", "src/index.tsx", "src/index.js", "src/index.jsx", "src/main.ts",
    "src/main.tsx", "src/main.js", "src/main.jsx", "index.ts", "index.js", "index.tsx",
    "src-tauri/src/main.rs", "src/main.rs",
)
FRAMEWORKS = {
    "fastapi": "FastAPI", "flask": "Flask", "django": "Django", "pytest": "pytest",
    "unittest": "unittest", "ruff": "Ruff", "black": "Black", "mypy": "mypy",
    "pydantic": "Pydantic", "sqlalchemy": "SQLAlchemy", "uvicorn": "Uvicorn",
    "streamlit": "Streamlit", "gradio": "Gradio", "react": "React", "react-dom": "React",
    "next": "Next.js", "vue": "Vue", "nuxt": "Nuxt", "svelte": "Svelte", "vite": "Vite",
    "astro": "Astro", "tailwindcss": "Tailwind CSS", "typescript": "TypeScript",
    "jest": "Jest", "vitest": "Vitest", "playwright": "Playwright", "eslint": "ESLint",
    "prettier": "Prettier", "express": "Express", "nestjs": "NestJS", "axum": "Axum",
    "actix-web": "Actix Web", "tokio": "Tokio", "serde": "Serde", "gin": "Gin",
    "echo": "Echo", "fiber": "Fiber", "xunit": "xUnit", "nunit": "NUnit",
}


SOURCE_LANGUAGES = {
    "Python", "JavaScript", "TypeScript", "Go", "Rust", "Java", "Kotlin", "C#", "PHP",
    "Ruby", "Swift", "C", "C++", "HTML", "CSS", "SCSS", "Sass", "Less", "SQL",
    "Shell", "PowerShell", "Batch",
}


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(profile: dict) -> str:
    """Digest of the stable project topology, not of file contents.

    Content changes are caught by ``base_sha256`` at write time. This digest changes when
    manifests, frameworks, structure, commands or conventions change.
    """
    design = profile.get("design", {})
    body = {
        "version": profile.get("version"),
        "manifests": profile.get("manifests"),
        "frameworks": profile.get("frameworks"),
        "package_manager": profile.get("package_manager"),
        "commands": profile.get("commands"),
        "structure": profile.get("structure"),
        "conventions": profile.get("conventions"),
        "design": {
            "css_files": design.get("css_files"),
            "tailwind": design.get("tailwind"),
            "asset_dirs": design.get("asset_dirs"),
        },
        "has_source": profile.get("has_source"),
        "source_files": profile.get("source_files"),
        "fingerprint": profile.get("fingerprint"),
        "truncated": profile.get("truncated"),
    }
    return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()


def fingerprint(workspace: Workspace) -> str:
    """Cheap fingerprint of manifests, configs and top-level entries; detects external edits."""
    root = workspace.root
    names = set(MANIFESTS) | ALLOWED_HIDDEN | {
        "tsconfig.json", "jsconfig.json", "tailwind.config.js", "tailwind.config.ts",
        "postcss.config.js", "vite.config.ts", "next.config.js", "next.config.mjs",
        "setup.cfg", "tox.ini", "pytest.ini", ".prettierrc.json", ".eslintrc.json",
    }
    parts: list[tuple[str, int, int]] = []
    for name in sorted(names):
        path = root / name
        try:
            if not path.is_file() or path.is_symlink():
                continue
            info = path.lstat()
            parts.append((name, info.st_size, info.st_mtime_ns))
        except OSError:
            continue
    try:
        entries = sorted(root.iterdir(), key=lambda item: item.name)[:MAX_TOP_LEVEL]
    except OSError:
        entries = []
    for entry in entries:
        if entry.name in SKIP_DIRS:
            continue
        try:
            info = entry.lstat()
            if stat.S_ISDIR(info.st_mode):
                # Directory timestamps change when a child file is edited; the top-level
                # listing is enough. File hashes are revalidated at confirm time.
                parts.append((entry.name + "/", -1, 0))
            else:
                parts.append((entry.name, info.st_size, info.st_mtime_ns))
        except OSError:
            continue
    return hashlib.sha256(_canonical(parts).encode("utf-8")).hexdigest()


def _text(path: Path) -> str | None:
    try:
        info = path.lstat()
        if info.st_size > MAX_TEXT_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def _inside(root: Path, path: Path) -> bool:
    try:
        return path.resolve().is_relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return False


def _walk(root: Path) -> tuple[list[tuple[str, Path, int]], bool]:
    files: list[tuple[str, Path, int]] = []
    truncated = False
    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(directory)
        dirnames[:] = sorted(name for name in dirnames if name not in SKIP_DIRS and not (current / name).is_symlink())
        for name in sorted(filenames):
            path = current / name
            if path.is_symlink() or not _inside(root, path):
                continue
            relative = path.relative_to(root)
            if any(part.startswith(".") and part not in ALLOWED_HIDDEN for part in relative.parts[:-1]):
                continue
            if name.startswith(".") and name not in ALLOWED_HIDDEN:
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            files.append((relative.as_posix(), path, size))
            if len(files) >= MAX_FILES:
                truncated = True
                return files, truncated
    return files, truncated


def _detect_language(name: str, path: Path) -> str | None:
    if name in MANIFESTS:
        return {
            "python": "Python", "node": "Node", "rust": "Rust", "go": "Go",
            "php": "PHP", "ruby": "Ruby", "docker": "Docker", "make": "Make",
        }.get(MANIFESTS[name], MANIFESTS[name])
    if name.endswith(".csproj") or name.endswith(".sln"):
        return "C#"
    return LANGUAGE_BY_EXT.get(path.suffix.lower())


def _package_json(text: str, profile: dict, frameworks: set[str]) -> None:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        profile["warnings"].append("package.json no se pudo interpretar.")
        return
    if not isinstance(data, dict):
        return
    if isinstance(data.get("name"), str):
        profile["name"] = data["name"][:120]
    dependencies: dict = {}
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        value = data.get(key)
        if isinstance(value, dict):
            dependencies.update(value)
    for dependency in dependencies:
        if dependency in FRAMEWORKS:
            frameworks.add(FRAMEWORKS[dependency])
    scripts = data.get("scripts")
    if isinstance(scripts, dict):
        for key in ("test", "lint", "build", "dev", "start"):
            value = scripts.get(key)
            if isinstance(value, str):
                profile["commands"][key] = value[:200]
    if "typescript" in dependencies:
        profile["conventions"]["typescript"] = True


def _pyproject(text: str, profile: dict, frameworks: set[str]) -> None:
    if tomllib is None:
        return
    try:
        data = tomllib.loads(text)
    except (ValueError, TypeError):
        profile["warnings"].append("pyproject.toml no se pudo interpretar.")
        return
    project = data.get("project") if isinstance(data, dict) else None
    if isinstance(project, dict):
        name = project.get("name")
        if isinstance(name, str):
            profile["name"] = name[:120]
        dependencies = project.get("dependencies")
        if isinstance(dependencies, list):
            for item in dependencies:
                if isinstance(item, str):
                    token = re.split(r"[<>=!~\[ ]", item, maxsplit=1)[0].lower()
                    if token in FRAMEWORKS:
                        frameworks.add(FRAMEWORKS[token])
        scripts = project.get("scripts")
        if isinstance(scripts, dict):
            for key in ("test", "lint", "build", "dev"):
                if key in scripts and isinstance(scripts[key], str):
                    profile["commands"][key] = scripts[key][:200]
    tool = data.get("tool") if isinstance(data, dict) else None
    if isinstance(tool, dict):
        for name in ("ruff", "black", "mypy", "pytest"):
            if name in tool:
                frameworks.add(FRAMEWORKS.get(name, name))
                profile["conventions"][f"{name}_configured"] = True


def _requirements(text: str, frameworks: set[str]) -> None:
    for line in text.splitlines()[:400]:
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        token = re.split(r"[<>=!~\[ ;]", line, maxsplit=1)[0].lower()
        if token in FRAMEWORKS:
            frameworks.add(FRAMEWORKS[token])


def _makefile(text: str, profile: dict) -> None:
    targets = re.findall(r"^([A-Za-z0-9_.-]+):", text, flags=re.MULTILINE)
    for target in targets:
        key = target.lower()
        if key in {"test", "tests", "lint", "build", "dev", "run"}:
            profile["commands"].setdefault("test" if key.startswith("test") else key, f"make {target}")


def _manifest(name: str, text: str, profile: dict, frameworks: set[str]) -> None:
    if name == "package.json":
        _package_json(text, profile, frameworks)
    elif name == "pyproject.toml":
        _pyproject(text, profile, frameworks)
    elif name == "requirements.txt":
        _requirements(text, frameworks)
    elif name == "Makefile":
        _makefile(text, profile)
    elif name == "Cargo.toml":
        if "axum" in text:
            frameworks.add("Axum")
        if "actix-web" in text:
            frameworks.add("Actix Web")
        profile["commands"].setdefault("test", "cargo test")
        profile["commands"].setdefault("build", "cargo build")
    elif name == "go.mod":
        profile["commands"].setdefault("test", "go test ./...")
        profile["commands"].setdefault("build", "go build ./...")
    elif name.endswith(".csproj"):
        if "Microsoft.NET.Sdk.Web" in text:
            frameworks.add("ASP.NET Core")


def _structure(root: Path, files: list[tuple[str, Path, int]], profile: dict) -> None:
    top = sorted({name.split("/", 1)[0] for name, _, _ in files})
    profile["structure"]["top_level"] = top[:MAX_TOP_LEVEL]
    present_dirs = {item for item in top if (root / item).is_dir()}
    profile["structure"]["source_dirs"] = [item for item in SOURCE_DIRS if item in present_dirs]
    profile["structure"]["test_dirs"] = [item for item in TEST_DIRS if item in present_dirs]
    profile["structure"]["docs"] = [item for item in DOC_NAMES if (root / item).exists()]
    profile["structure"]["entry_points"] = [item for item in ENTRY_CANDIDATES if (root / item).is_file()]
    profile["structure"]["components"] = [item for item in COMPONENT_DIRS if item in present_dirs]
    profile["design"]["asset_dirs"] = [item for item in ASSET_DIRS if item in present_dirs]


def _design(files: list[tuple[str, Path, int]], texts: dict[str, str], profile: dict) -> None:
    css = [name for name, path, _ in files if path.suffix.lower() in {".css", ".scss", ".sass", ".less"}]
    profile["design"]["css_files"] = css[:MAX_LIST]
    tokens: set[str] = set()
    for name in css[:10]:
        text = texts.get(name)
        if not text:
            continue
        tokens.update(re.findall(r"--[A-Za-z0-9_-]+\s*:", text)[:30])
    profile["design"]["tokens"] = sorted(tokens)[:30]
    profile["design"]["tailwind"] = "Tailwind CSS" in profile["frameworks"]
    if any(name.startswith("tailwind.config.") or name.startswith("postcss.config.") for name, _, _ in files):
        profile["design"]["tailwind"] = True


def _conventions(files: list[tuple[str, Path, int]], texts: dict[str, str], profile: dict) -> None:
    names = {name for name, _, _ in files}
    frameworks = set(profile["frameworks"])
    if "tsconfig.json" in names:
        profile["conventions"]["typescript"] = True
    if ".prettierrc" in names or ".prettierrc.json" in names or ".prettierrc.js" in names:
        profile["conventions"]["formatter"] = "Prettier"
    if ".eslintrc" in names or ".eslintrc.json" in names or ".eslintrc.js" in names or ".eslintrc.cjs" in names:
        profile["conventions"]["linter"] = "ESLint"
    if "ruff.toml" in names or ".ruff.toml" in names or profile["conventions"].get("ruff_configured"):
        profile["conventions"]["formatter"] = "Ruff"
        profile["conventions"]["linter"] = "Ruff"
    if profile["conventions"].get("black_configured"):
        profile["conventions"]["formatter"] = "Black"
    if profile["conventions"].get("mypy_configured"):
        profile["conventions"]["type_checker"] = "mypy"
    if "pytest" in frameworks:
        profile["conventions"]["test_framework"] = "pytest"
    elif "unittest" in frameworks:
        profile["conventions"]["test_framework"] = "unittest"
    elif any(name.startswith("tests/") or name.startswith("test/") for name in names):
        profile["conventions"]["test_framework"] = "pytest"
    if "Vitest" in frameworks or "Jest" in frameworks:
        profile["conventions"]["test_framework"] = "Vitest/Jest"
    if profile["design"]["tailwind"]:
        profile["conventions"]["style"] = "Tailwind CSS"
    elif profile["design"]["css_files"]:
        profile["conventions"]["style"] = "CSS"


def _package_manager(names: set[str], profile: dict) -> None:
    for file, manager in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), ("package-lock.json", "npm"),
                          ("uv.lock", "uv"), ("poetry.lock", "poetry"), ("Pipfile.lock", "pipenv"),
                          ("Cargo.lock", "cargo"), ("go.sum", "go")):
        if file in names:
            profile["package_manager"] = manager
            return
    if "package.json" in names:
        profile["package_manager"] = "npm"
    elif "pyproject.toml" in names or "requirements.txt" in names:
        profile["package_manager"] = "pip"


def scan_project(workspace: Workspace) -> dict:
    """Read a bounded project profile. It never executes commands or follows symlinks."""
    root = workspace.root
    files, truncated = _walk(root)
    profile: dict = {
        "version": PROFILE_VERSION,
        "project": workspace.identity,
        "name": root.name,
        "root_name": root.name,
        "languages": [],
        "manifests": [],
        "frameworks": [],
        "package_manager": None,
        "commands": {},
        "structure": {"top_level": [], "source_dirs": [], "test_dirs": [], "docs": [],
                      "entry_points": [], "components": []},
        "conventions": {},
        "design": {"css_files": [], "tokens": [], "tailwind": False, "asset_dirs": []},
        "docs": [],
        "warnings": [],
        "scanned_files": len(files),
        "truncated": truncated,
        "has_source": False,
        "source_files": 0,
        "fingerprint": "",
    }
    languages: dict[str, dict[str, int]] = {}
    texts: dict[str, str] = {}
    frameworks: set[str] = set()
    total = 0
    source_files = 0
    for name, path, size in files:
        language = _detect_language(path.name, path)
        if language:
            item = languages.setdefault(language, {"files": 0, "bytes": 0})
            item["files"] += 1
            item["bytes"] += size
            if language in SOURCE_LANGUAGES and path.name not in MANIFESTS:
                source_files += 1
        if path.name in MANIFESTS or path.name.endswith(".csproj"):
            profile["manifests"].append({"path": name, "kind": _detect_language(path.name, path) or "unknown"})
        if path.suffix.lower() not in TEXT_EXTENSIONS and path.name not in MANIFESTS and path.name not in ALLOWED_HIDDEN:
            continue
        if path.name in LOCKFILES:
            continue
        if total >= MAX_TOTAL_BYTES:
            profile["truncated"] = True
            break
        text = _text(path)
        if text is None:
            continue
        total += len(text.encode("utf-8"))
        texts[name] = text
        if path.name in MANIFESTS:
            _manifest(path.name, text, profile, frameworks)
        if name in {"README.md", "README.rst"}:
            first = next((line.strip("# ").strip() for line in text.splitlines() if line.strip()), "")
            if first:
                profile["docs"].append({"path": name, "title": first[:120]})
    profile["languages"] = [
        {"name": name, "files": value["files"], "bytes": value["bytes"]}
        for name, value in sorted(languages.items(), key=lambda item: (-item[1]["files"], item[0]))
    ][:MAX_LIST]
    profile["frameworks"] = sorted(frameworks)
    profile["has_source"] = source_files > 0
    profile["source_files"] = source_files
    _structure(root, files, profile)
    _design(files, texts, profile)
    _conventions(files, texts, profile)
    _package_manager({name for name, _, _ in files}, profile)
    if not profile["manifests"]:
        profile["warnings"].append("No se encontró un manifiesto de dependencias.")
    if not profile["structure"]["test_dirs"]:
        profile["warnings"].append("No se detectó una carpeta de pruebas.")
    if truncated:
        profile["warnings"].append("El proyecto supera el límite de archivos; el perfil está truncado.")
    profile["fingerprint"] = fingerprint(workspace)
    profile["digest"] = _digest(profile)
    profile["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return profile


def ensure(ledger: Ledger, workspace: Workspace, *, refresh: bool = False,
           max_age: int = PROFILE_MAX_AGE) -> dict:
    """Return the cached profile or scan and persist a fresh one."""
    stored = ledger.load_project_profile(workspace.identity)
    current = fingerprint(workspace)
    if (
        stored
        and not refresh
        and time.time() - float(stored["updated"]) <= max_age
        and stored["profile"].get("fingerprint") == current
    ):
        return {**stored["profile"], "cached": True}
    profile = scan_project(workspace)
    ledger.save_project_profile(workspace.identity, profile["digest"], profile, time.time())
    return {**profile, "cached": False}


def summary(profile: dict) -> dict:
    """Small profile for prompts and tool results."""
    return {
        "name": profile.get("name"),
        "digest": profile.get("digest"),
        "fingerprint": profile.get("fingerprint"),
        "languages": [item["name"] for item in profile.get("languages", [])[:6]],
        "frameworks": profile.get("frameworks", [])[:12],
        "package_manager": profile.get("package_manager"),
        "commands": profile.get("commands", {}),
        "structure": profile.get("structure", {}),
        "conventions": profile.get("conventions", {}),
        "design": profile.get("design", {}),
        "has_source": profile.get("has_source", False),
        "source_files": profile.get("source_files", 0),
        "warnings": profile.get("warnings", []),
        "scanned_files": profile.get("scanned_files"),
        "truncated": profile.get("truncated"),
    }


__all__ = ["PROFILE_MAX_AGE", "PROFILE_VERSION", "ensure", "fingerprint", "scan_project", "summary"]
