"""References from a context file to repository files that do not exist (stale advice after a refactor)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Optional

from .findings import Finding

_EXTENSIONS = frozenset({
    "md", "mdx", "py", "ts", "tsx", "js", "jsx", "mjs", "cjs", "json", "yaml", "yml", "toml", "sh", "bash", "rs",
    "go", "java", "kt", "rb", "php", "c", "h", "cpp", "hpp", "cs", "swift", "sql", "txt", "cfg", "ini", "css",
    "html", "vue", "svelte", "lock", "gradle",
})
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")
_LINE_SUFFIX = re.compile(r":\d+(?:-\d+)?$")
# Folders that are normally generated, so a reference into them may simply not exist yet.
_GENERATED = frozenset({
    "node_modules", "dist", "build", ".venv", "venv", "__pycache__", "target", ".next", "coverage", ".git", ".tox",
    ".cache",
})
# Placeholders, globs, commands, and template names such as `tools/your_tool.py` or `examples/foo.py`.
_SKILL_WORD = re.compile(r"\bskills?\b", re.IGNORECASE)
_SKILL_FOLDERS = frozenset({"references", "scripts", "templates", "assets"})
_NOT_A_PATH =re.compile(r"[<>{}*$|\\\s]|\.\.\.|…|\b(?:your|my)[_-]|example", re.IGNORECASE)


def _candidate(text: str, allow_bare: bool) -> Optional[str]:
    """``text`` as a relative file path worth checking, else None."""
    text = _LINE_SUFFIX.sub("", text.strip())
    if not text or text.startswith(("/", "~", "#", "@")) or "://" in text or text.startswith("mailto:"):
        return None
    if _NOT_A_PATH.search(text):
        return None
    text = text.removeprefix("./")
    if "/" not in text and not allow_bare:
        return None  # a bare `config.yaml` in prose is too ambiguous to check
    name = text.rsplit("/", 1)[-1]
    if "." not in name or name.rsplit(".", 1)[-1].lower() not in _EXTENSIONS:
        return None
    if _GENERATED & set(Path(text).parts):
        return None
    return text


def _exists(path: str, file_dir: Path, root: Path, locate: Optional[Callable[[str], bool]]) -> bool:
    """True if ``path`` is found from the file's folder up to the project root, or ends a real project file."""
    root = root.resolve()
    directory = file_dir.resolve()
    while True:
        if (directory / path).exists():
            return True
        if directory == root or root not in directory.parents:
            break
        directory = directory.parent
    return bool(locate and locate(path))


def reference_findings(text: str, file_dir: Path, root: Path, label: str,
                       locate: Optional[Callable[[str], bool]] = None) -> list:
    """
    ``CL020`` for each referenced path that cannot be found.

    A path is found if it exists relative to the file's folder or any folder above it up to the project root,
    or (``locate``) if it is the tail of a real file anywhere in the project, as with `store/session.ts` for
    `apps/desktop/src/store/session.ts`. Only a name that matches nothing is reported.
    """
    out: list = []
    reported: set = set()
    marker: Optional[str] = None
    for number, line in enumerate(text.splitlines(), 1):
        fence = _FENCE.match(line)
        if marker is None and fence:
            marker = fence.group(1)[0]
            continue
        if marker is not None:
            if fence and fence.group(1)[0] == marker:
                marker = None
            continue
        candidates = [_candidate(m.group(1), allow_bare=False) for m in _INLINE_CODE.finditer(line)]
        candidates += [_candidate(m.group(1), allow_bare=True) for m in _LINK.finditer(line)]
        for path in candidates:
            if not path or path in reported:
                continue
            if _SKILL_WORD.search(line) and path.split("/", 1)[0] in _SKILL_FOLDERS:
                continue  # "references/x.md in the foo skill": a file in a skill, not in this project
            reported.add(path)
            if not _exists(path, file_dir, root, locate):
                out.append(Finding(label, "CL020", "warning", f"references `{path}`, which does not exist in the "
                                   "project (checked from this file's folder up to the project root, and as the "
                                   "tail of any project file)", line=number))
    return out
