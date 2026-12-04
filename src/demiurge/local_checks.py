"""Bounded, read-only checks of explicitly selected project files."""

import json
import ntpath
import stat
from dataclasses import dataclass
from hashlib import sha256
from html.parser import HTMLParser
from os import stat_result
from pathlib import Path, PureWindowsPath
from typing import Literal, get_args
from urllib.parse import unquote

from .ledger import Ledger

MAX_BYTES = 1024 * 1024
CheckKind = Literal["file_exists", "json_object", "contains_text", "html_links", "html_editorial"]
CHECK_KINDS = get_args(CheckKind)
Outcome = Literal["passed", "failed", "blocked"]
CHECK_VERSION = 1
windows_reserved = getattr(ntpath, "isreserved", lambda value: PureWindowsPath(value).is_reserved())


@dataclass(frozen=True)
class LocalCheck:
    kind: CheckKind
    path: str
    text: str | None = None


@dataclass(frozen=True)
class Artifact:
    data: bytes | None = None
    digest: str | None = None
    problem: tuple[Outcome, str] | None = None


@dataclass(frozen=True)
class Inspection:
    outcome: Outcome
    evidence: str
    artifact_sha256: str | None = None
    reused: bool = False


def relative_check_path(value: str) -> Path:
    path = PureWindowsPath(value)
    parts = value.replace("\\", "/").split("/")
    if not value or len(value) > 200 or value != value.strip() or path.anchor or any(
        not part or part.startswith(".") or part != part.rstrip(" .") or set(part).intersection('<>:"|?*')
        or windows_reserved(part) or any(ord(char) < 32 for char in part)
        for part in parts
    ):
        raise ValueError("Indica una ruta relativa a un archivo visible de la carpeta del proyecto.")
    return Path(*parts)


def file_metadata(root: Path, relative: Path) -> tuple[Path, stat_result]:
    path = root
    for component in relative.parts:
        path /= component
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise LinkedPathError()
    return path, info


class LinkedPathError(OSError):
    pass


def read_artifact(root: Path, name: str, *, read_content: bool = True) -> Artifact:
    relative = relative_check_path(name)
    try:
        path, info = file_metadata(root, relative)
        if not stat.S_ISREG(info.st_mode):
            return Artifact(problem=("failed", "la ruta existe pero no corresponde a un archivo regular."))
        if not read_content:
            return Artifact()
        if info.st_size > MAX_BYTES:
            return Artifact(problem=("blocked", "supera el límite de 1 MiB para comprobar su contenido."))
        with path.open("rb") as handle:
            data = handle.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return Artifact(problem=("blocked", "supera el límite de 1 MiB para comprobar su contenido."))
        return Artifact(data, sha256(data).hexdigest())
    except (FileNotFoundError, NotADirectoryError):
        return Artifact(problem=("failed", "no se encontró el archivo."))
    except LinkedPathError:
        return Artifact(problem=("blocked", "la ruta contiene un enlace. Selecciona un archivo dentro del proyecto."))
    except OSError:
        return Artifact(problem=("blocked", "no se pudo leer. Revisa el acceso al archivo."))


def inspect_file(check: LocalCheck, artifact: Artifact, ledger: Ledger) -> Inspection:
    if artifact.problem:
        outcome, explanation = artifact.problem
        return Inspection(outcome, f"{check.path}: {explanation}")
    if check.kind == "file_exists":
        return Inspection("passed", f"{check.path}: existe como archivo regular.")

    key = sha256(json.dumps([CHECK_VERSION, check.kind, check.text, artifact.digest]).encode()).hexdigest()
    cached = ledger.read_file_check(key)
    if cached is not None:
        outcome, explanation = cached
        return Inspection(outcome, f"{check.path}: {explanation}", artifact.digest, reused=True)
    try:
        outcome, explanation = check_content(check, artifact.data.decode("utf-8-sig"))
    except UnicodeDecodeError:
        outcome, explanation = "failed", "el archivo no está codificado en UTF-8."
    ledger.save_file_check(key, outcome, explanation)
    return Inspection(outcome, f"{check.path}: {explanation}", artifact.digest)


def check_content(check: LocalCheck, content: str) -> tuple[Outcome, str]:
    if check.kind in {"html_links", "html_editorial"}:
        return check_html(content, links=check.kind == "html_links")

    if check.kind == "contains_text":
        if check.text is not None and check.text in content:
            return "passed", "contiene el texto esperado."
        return "failed", "falta el texto esperado."
    try:
        value = json.loads(content, parse_constant=invalid_json_constant)
    except (ValueError, RecursionError):
        return "failed", "no contiene JSON válido."
    if isinstance(value, dict):
        return "passed", "contiene un objeto JSON válido."
    return "failed", "el JSON no comienza con un objeto."


class PageFacts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.language = ""
        self.targets: set[str] = set()
        self.links: list[str] = []
        self.texts: dict[str, list[list[str]]] = {"title": [], "h1": []}
        self.active_text: str | None = None
        self.raw_tag: str | None = None
        self.template_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag == "template":
            self.template_depth += 1
        if self.template_depth:
            return
        attributes = dict(attrs)
        if tag == "html":
            self.language = (attributes.get("lang") or "").strip().lower()
        if target := attributes.get("id"):
            self.targets.add(target)
        if tag == "a":
            if target := attributes.get("name"):
                self.targets.add(target)
            href = (attributes.get("href") or "").strip()
            if href.startswith("#") and len(href) > 1:
                self.links.append(unquote(href[1:]))
        if tag in {"script", "style"}:
            self.raw_tag = tag
        if tag in self.texts:
            self.texts[tag].append([])
            self.active_text = tag

    def handle_endtag(self, tag):
        if tag == self.raw_tag:
            self.raw_tag = None
        if tag == "template" and self.template_depth:
            self.template_depth -= 1
        if not self.template_depth and tag == self.active_text:
            self.active_text = None

    def handle_data(self, data):
        if self.active_text and not self.raw_tag and not self.template_depth:
            self.texts[self.active_text][-1].append(data)


def check_html(content: str, *, links: bool) -> tuple[Outcome, str]:
    facts = PageFacts()
    try:
        facts.feed(content)
        facts.close()
    except (ValueError, AssertionError):
        return "failed", "el marcado HTML no se pudo analizar."
    if links:
        matched = sum(target in facts.targets for target in facts.links)
        total = len(facts.links)
        return ("passed" if 0 < matched == total else "failed", f"{matched}/{total} enlaces de fragmento con destino.")

    titles = [" ".join("".join(parts).split()) for parts in facts.texts["title"]]
    headings = [" ".join("".join(parts).split()) for parts in facts.texts["h1"]]
    title_ok = len(titles) == 1 and bool(titles[0])
    heading_ok = len(headings) == 1 and bool(headings[0])
    conditions = (facts.language.split("-")[0] == "es", title_ok, heading_ok,
                  title_ok and heading_ok and titles[0] == headings[0])
    count = sum(conditions)
    return ("passed" if count == 4 else "failed", f"{count}/4 controles editoriales (idioma, título, H1 y coincidencia).")


def invalid_json_constant(value: str) -> None:
    raise ValueError(f"Constante fuera de JSON: {value}")
