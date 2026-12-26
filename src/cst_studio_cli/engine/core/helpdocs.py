from __future__ import annotations

import hashlib
import json
import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from ..settings import CstSettings

_HELP_DIRS = (
    "Python",
    "PythonTutorial",
    "mergedProjects/VBA_3D",
    "mergedProjects/VBA_DES",
)
_HELP_SKIP_PARTS = {"whgdata", "whxdata", "_static", "_sources", "_images", "_plantuml"}
_HELP_SKIP_NAMES = {"search.html", "genindex.html", "py-modindex.html"}
_HELP_INDEX_VERSION = 1
_INDEX_CACHE: dict[str, list[dict]] = {}


class _TextOnly(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.skip = 0
        self.parts: list[str] = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list) -> None:  # noqa: ARG002
        if tag in {"script", "style"}:
            self.skip += 1
        if tag == "title":
            self._in_title = True
        if tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "dt", "dd"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self.skip = max(0, self.skip - 1)
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
            return
        if not self.skip:
            self.parts.append(data)


def _html_to_text(raw: str) -> tuple[str, str]:
    parser = _TextOnly()
    parser.feed(raw)
    parser.close()
    text = re.sub(r"[ \t\r\f\v\xa0]+", " ", "".join(parser.parts))
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return parser.title.strip(), text


def _help_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for directory in _HELP_DIRS:
        base = root / directory
        if not base.is_dir():
            continue
        for path in base.rglob("*.htm*"):
            rel_parts = path.relative_to(root).parts
            if _HELP_SKIP_PARTS.intersection(part.lower() for part in rel_parts):
                continue
            if (
                path.name.lower() in _HELP_SKIP_NAMES
                or path.suffix.lower() not in {".htm", ".html"}
            ):
                continue
            files.append(path)
    return sorted(files)


def _help_signature(root: Path, files: list[Path]) -> str:
    digest = hashlib.sha1(
        f"{_HELP_INDEX_VERSION}|{root}".encode("utf-8"), usedforsecurity=False
    )
    for path in files:
        try:
            stat = path.stat()
        except OSError:
            continue
        rel = path.relative_to(root).as_posix()
        digest.update(f"{rel}|{stat.st_size}|{int(stat.st_mtime)}".encode("utf-8"))
    return digest.hexdigest()


def _cache_path(signature: str) -> Path:
    cache_dir = Path(tempfile.gettempdir()) / "cst-studio-cli-cache"
    return cache_dir / f"help_index_{signature[:16]}.json"


def help_index(root: Path) -> list[dict]:
    key = str(root)
    cached = _INDEX_CACHE.get(key)
    if cached is not None:
        return cached
    files = _help_files(root)
    signature = _help_signature(root, files)
    cache_file = _cache_path(signature)
    try:
        if cache_file.is_file():
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            if data.get("signature") == signature and isinstance(
                data.get("entries"), list
            ):
                _INDEX_CACHE[key] = data["entries"]
                return data["entries"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    entries: list[dict] = []
    for path in files:
        try:
            title, text = _html_to_text(path.read_text(encoding="utf-8", errors="replace"))
        except Exception:  # noqa: BLE001 - one broken page must not kill search
            continue
        try:
            topic = path.relative_to(root).as_posix()
        except ValueError:
            topic = path.name
        entries.append({"topic": topic, "title": title, "text": text})
    _INDEX_CACHE[key] = entries
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_file.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"signature": signature, "entries": entries}),
            encoding="utf-8",
        )
        tmp.replace(cache_file)
    except OSError:
        pass
    return entries


def _snippet(text: str, words: list[str], width: int = 110) -> str:
    low = text.lower()
    found = [(low.find(word), len(word)) for word in words if word in low]
    if not found:
        return re.sub(r"\s+", " ", text[: 2 * width]).strip()
    anchor = max(found, key=lambda item: item[1])[0]
    start, end = max(0, anchor - width), min(len(text), anchor + width)
    snippet = re.sub(r"\s+", " ", text[start:end]).strip()
    return ("..." if start else "") + snippet + ("..." if end < len(text) else "")


def _search_index(index: list[dict], words: list[str], query: str) -> list[dict]:
    phrase = re.sub(r"\s+", " ", query.strip().lower())
    scored: list[tuple[tuple, dict]] = []
    for entry in index:
        head = (entry["topic"] + " " + entry["title"]).lower()
        body = entry["text"].lower()
        in_head = [word in head for word in words]
        if not all(hit or (word in body) for word, hit in zip(words, in_head)):
            continue
        head_hits = sum(in_head)
        tier = 0 if all(in_head) else (1 if head_hits else 2)
        body_count = sum(body.count(word) for word in words)
        phrase_hit = len(words) > 1 and phrase in body
        key = (
            tier,
            -head_hits,
            not phrase_hit,
            -body_count,
            len(entry["topic"]),
            entry["topic"],
        )
        scored.append(
            (
                key,
                {
                    "topic": entry["topic"],
                    "title": entry["title"],
                    "match": "title" if tier == 0 else ("title+body" if tier == 1 else "body"),
                    "body_hits": body_count,
                    "snippet": _snippet(entry["text"], words),
                },
            )
        )
    scored.sort(key=lambda item: item[0])
    return [item[1] for item in scored]


def resolve_help_root() -> Path:
    settings = CstSettings()
    if settings.help_root is not None:
        root = settings.help_root.expanduser()
    elif settings.install_root is not None:
        root = settings.install_root.expanduser() / "Online Help"
    else:
        found = None
        try:
            from . import install

            found, _source = install.discover_root()
        except Exception:  # noqa: BLE001
            found = None
        if found is None:
            raise FileNotFoundError(
                "CST installation not found; set CST_INSTALL_ROOT or CST_HELP_ROOT"
            )
        root = Path(found).expanduser() / "Online Help"
    if not root.is_dir():
        raise FileNotFoundError(f"CST Online Help directory not found: {root}")
    return root.resolve()


def search_help(
    query: str, limit: int = 15, root: Path | None = None
) -> dict:
    help_root = Path(root).resolve() if root is not None else resolve_help_root()
    words = re.findall(r"[a-z0-9_]+", str(query).lower())
    if not words:
        raise ValueError("Enter a Python/VBA topic name")
    index = help_index(help_root)
    results = _search_index(index, words, query)
    selected = results[:limit]
    return {
        "installation": str(help_root.parent),
        "help_root": str(help_root),
        "query_words": words,
        "indexed_topics": len(index),
        "count": len(results),
        "topics": [result["topic"] for result in selected],
        "results": selected,
    }


def read_help(
    topic: str,
    offset: int = 0,
    max_chars: int = 10000,
    root: Path | None = None,
) -> dict:
    help_root = Path(root).resolve() if root is not None else resolve_help_root()
    path = (help_root / topic).resolve()
    if not path.is_relative_to(help_root) or path.suffix.lower() not in {
        ".htm",
        ".html",
    }:
        raise ValueError(
            "Topic must be an HTML file inside the installed Online Help directory"
        )
    if not path.is_file():
        raise FileNotFoundError(f"Help topic not found: {topic}")
    if offset < 0:
        raise ValueError("offset must be non-negative")
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    parser = _TextOnly()
    parser.feed(path.read_text(encoding="utf-8", errors="replace"))
    parser.close()
    text = re.sub(r"[ \t]+", " ", "".join(parser.parts))
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    end = offset + max_chars
    return {
        "source": str(path),
        "topic": topic,
        "offset": offset,
        "text": text[offset:end],
        "total_chars": len(text),
        "next_offset": end if end < len(text) else None,
    }


_VBA_REFERENCE_CACHE: dict[str, dict[str, dict[str, dict]]] = {}
_OBJECT_TITLE_RE = re.compile(r"^(?P<name>.+?) Object$")
_VBA_NO_ARG_METHODS = frozenset(
    {
        "Reset", "Create", "Delete", "Start", "Execute", "Apply", "Update",
        "Write", "Read", "Store", "Close", "Open", "WriteAll", "WriteSelectedSolids",
    }
)
_VBA_METHOD_ARGS_RE = re.compile(
    r"^(?P<name>[A-Z][A-Za-z0-9_]*)\s*\((?P<args>[^)]*)\)\s*(?P<ret>[A-Za-z][A-Za-z0-9_]*)?\s*$"
)
_VBA_METHOD_RET_RE = re.compile(
    r"^(?P<name>[A-Z][A-Za-z0-9_]*)\s+(?P<ret>int|double|string|bool|name|enum(?:\s+\{[^}]*\})?)$"
)


def _vba_category(topic: str, name: str) -> str:
    low = topic.lower()
    lowered = name.lower()
    if lowered in {"boundary", "background", "symmetry"} or "boundary_object" in low:
        return "boundary"
    if "vbamesh" in low:
        return "mesh"
    if "vbamonitor" in low:
        return "monitor"
    if any(k in low for k in ("vbaport", "discreteport", "floquet", "planewave", "fieldsource")):
        return "excitation"
    if "vbalayer" in low or "material" in lowered:
        return "material"
    if any(k in low for k in ("postproc", "result", "asciiexport", "colourmap", "farfieldplot", "plot")):
        return "postprocessing"
    if any(k in low for k in ("optim", "sweep", "parameter")):
        return "optimization"
    if any(
        k in low
        for k in ("vbacurves", "vbafaces", "vbabasic", "vbasolido", "loft", "imp_exp", "vbaimpexp", "curve", "face")
    ):
        return "geometry"
    if any(
        k in lowered
        for k in ("brick", "cylinder", "cone", "sphere", "torus", "wire", "solid", "extrude", "polygon", "rectangle", "curve", "face")
    ):
        return "geometry"
    if "vbasolver" in low or "solver" in low:
        return "solver"
    if any(k in low for k in ("vbaapp", "settings", "units", "project")):
        return "settings"
    if any(k in low for k in ("interaction", "pick")):
        return "interaction"
    return "other"


def _parse_vba_object_page(text: str) -> tuple[str, list[dict]]:
    lines = [line.strip() for line in text.splitlines()]
    start = 1 if lines and lines[0].endswith(" Object") else 0
    description_parts: list[str] = []
    for line in lines[start:]:
        if not line:
            if description_parts:
                break
            continue
        if not line.endswith("."):
            break
        description_parts.append(line)
    if not description_parts:
        for line in lines[start:]:
            if line:
                description_parts.append(line)
                break
    methods: list[dict] = []
    seen: set[str] = set()
    for line in lines:
        match = _VBA_METHOD_ARGS_RE.match(line) or _VBA_METHOD_RET_RE.match(line)
        if match:
            name = match.group("name")
            args = match.groupdict().get("args") or ""
            if name not in seen:
                seen.add(name)
                methods.append({"name": name, "args": args.strip()})
            continue
        if line in _VBA_NO_ARG_METHODS and line not in seen:
            seen.add(line)
            methods.append({"name": line, "args": ""})
    return " ".join(description_parts)[:1000], methods


def vba_object_reference(root: Path | None = None) -> dict[str, dict[str, dict]]:
    help_root = Path(root).resolve() if root is not None else resolve_help_root()
    key = str(help_root)
    cached = _VBA_REFERENCE_CACHE.get(key)
    if cached is not None:
        return cached
    grouped: dict[str, dict[str, dict]] = {}
    seen: set[str] = set()
    for entry in help_index(help_root):
        topic = entry.get("topic", "")
        if not topic.startswith("mergedProjects/VBA_3D/"):
            continue
        match = _OBJECT_TITLE_RE.match(entry.get("title", "").strip())
        if not match:
            continue
        name = match.group("name").strip()
        if not name or name.lower() in seen:
            continue
        description, methods = _parse_vba_object_page(entry.get("text", ""))
        category = _vba_category(topic, name)
        seen.add(name.lower())
        grouped.setdefault(category, {})[name] = {
            "category": category,
            "description": description,
            "methods": methods,
            "topic": topic,
        }
    _VBA_REFERENCE_CACHE[key] = grouped
    return grouped


__all__ = [
    "help_index",
    "read_help",
    "resolve_help_root",
    "search_help",
    "vba_object_reference",
]
