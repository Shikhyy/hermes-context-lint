"""Find the context files Hermes can load for a working directory. Read-only: nothing here writes anything."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

# The names Hermes loads (agent/prompt_builder.py). Which one wins is core's business (its /context
# command reports loaded and shadowed files); this plugin checks every file that is present.
CONTEXT_NAMES = (
    "AGENTS.override.md", "AGENTS.md", "agents.md", ".hermes.md", "HERMES.md", "CLAUDE.md", "claude.md",
    ".cursorrules",
)
MAX_FILES = 60


def project_root(start: Path) -> Path:
    """The nearest ancestor of ``start`` that holds a ``.git`` entry, else ``start`` itself."""
    start = start.resolve()
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
    return start


def hermes_home() -> Optional[Path]:
    try:
        from hermes_constants import get_hermes_home

        return Path(get_hermes_home())
    except Exception:
        return None


def discover(cwd: Path, include_soul: bool = True) -> list:
    """Context files that exist from the project root down to ``cwd`` (plus SOUL.md in HERMES_HOME)."""
    cwd = cwd.resolve()
    root = project_root(cwd)
    chain = [root]
    if cwd != root and root in cwd.parents:
        parts = cwd.relative_to(root).parts
        chain += [root.joinpath(*parts[: i + 1]) for i in range(len(parts))]
    found: list = []
    seen: set = set()

    def identity(path: Path) -> tuple:
        # On a case-insensitive filesystem (macOS, Windows) AGENTS.md and agents.md are one file: key by inode.
        info = path.stat()
        return (info.st_dev, info.st_ino) if info.st_ino else (os.path.normcase(str(path.resolve())),)

    def add(path: Path) -> None:
        if not path.is_file() or len(found) >= MAX_FILES:
            return
        key = identity(path)
        if key not in seen:
            seen.add(key)
            found.append(path)

    for directory in chain:
        for name in CONTEXT_NAMES:
            add(directory / name)
    rules = cwd / ".cursor" / "rules"
    if rules.is_dir():
        for path in sorted(rules.glob("*.mdc")):
            add(path)
    if include_soul:
        home = hermes_home()
        if home is not None:
            add(home / "SOUL.md")
    return found
