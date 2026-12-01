"""The ``context_lint`` tool and the ``/context-lint`` slash command (both read-only)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Optional

from .discover import discover, hermes_home, project_root
from .findings import SEVERITY_RANK, Finding, Report
from .references import reference_findings
from .secrets import secret_lines

MAX_BYTES = 1_000_000

_SCHEMA = {
    "name": "context_lint",
    "description": (
        "Check the project context files Hermes loads into every prompt (AGENTS.md, CLAUDE.md, .hermes.md, "
        ".cursorrules, .cursor/rules, SOUL.md) for credentials written into them (the text goes to the model "
        "provider on every turn) and for references to repository files that no longer exist. Read-only; a "
        "finding names the file and line and never repeats the secret. With no arguments it checks the current "
        "project; pass `path` to check one file or one folder."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "A context file, or a folder to search, instead of the current project."},
            "min_severity": {"type": "string", "enum": ["info", "warning", "error"],
                             "description": "Lowest severity to report (default from settings, normally 'warning')."},
            "limit": {"type": "integer", "description": "Maximum findings to return (1-1000).", "minimum": 1, "maximum": 1000},
        },
    },
}


def read_block_error(path: str) -> Optional[str]:
    """Hermes' own read denylist (credential stores, project .env files, ...), when running inside Hermes."""
    try:
        from agent.file_safety import get_read_block_error

        return get_read_block_error(path)
    except Exception:
        return None


def _read(path: Path, allowed_roots: list) -> Optional[str]:
    """Text of a regular file below one of ``allowed_roots``; symlinks that leave them are not followed."""
    try:
        resolved = path.resolve()
        if not any(resolved == root or root in resolved.parents for root in allowed_roots):
            return None
        if not resolved.is_file() or resolved.stat().st_size > MAX_BYTES:
            return None
        return resolved.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _label(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.name


_SKIP_DIRS = frozenset({
    "node_modules", "dist", "build", "venv", "__pycache__", "target", "coverage",
})
MAX_INDEXED_FILES = 100_000


class ProjectIndex:
    """Lazily built map of file name -> project-relative paths, for matching the tail of a referenced path."""

    def __init__(self, root: Path):
        self.root = root
        self._by_name: Optional[dict] = None

    def _build(self) -> dict:
        by_name: dict = {}
        count = 0
        for current, dirnames, filenames in os.walk(self.root, followlinks=False):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in _SKIP_DIRS]
            for name in filenames:
                by_name.setdefault(name, []).append((Path(current) / name).relative_to(self.root).as_posix())
                count += 1
            if count >= MAX_INDEXED_FILES:
                break
        return by_name

    def has_tail(self, path: str) -> bool:
        if self._by_name is None:
            self._by_name = self._build()
        name = path.rsplit("/", 1)[-1]
        return any(found == path or found.endswith("/" + path) for found in self._by_name.get(name, ()))


def lint_file(path: Path, root: Path, allowed_roots: list, index: Optional[ProjectIndex] = None) -> list:
    label = _label(path, root)
    if read_block_error(str(path)):
        return [Finding(label, "CL001", "info", "not read: Hermes' read denylist blocks this path")]
    text = _read(path, allowed_roots)
    if text is None:
        return [Finding(label, "CL001", "info", "could not be read (too large, not a regular file, or a symlink "
                        "that leaves the project)")]
    out = [
        Finding(label, "CL010", "error", "this line appears to contain a credential (an API key, token or password). "
                "Context files are sent to the model on every turn and are usually committed; keep secrets in the "
                "environment instead", line=number)
        for number in secret_lines(text)
    ]
    out.extend(reference_findings(text, path.parent, root, label, index.has_tail if index else None))
    return out


def normalise_options(min_severity: Any, max_findings: Any) -> tuple:
    severity = min_severity.strip().lower() if isinstance(min_severity, str) else "warning"
    if isinstance(max_findings, bool):
        limit = 100
    else:
        try:
            limit = max(1, min(1000, int(max_findings)))
        except (TypeError, ValueError):
            limit = 100
    return (severity if severity in SEVERITY_RANK else "warning"), limit


def lint_target(path: Optional[str], cwd: Optional[str], *, min_severity: Any = "warning",
                max_findings: Any = 100) -> Report:
    """Lint one file, one folder, or (with neither) the project around ``cwd``."""
    severity, limit = normalise_options(min_severity, max_findings)
    home = hermes_home()
    if path:
        target = Path(path).expanduser()
        blocked = read_block_error(str(target))
        if blocked:
            return Report(error=blocked)
        if target.is_file():
            root, files = project_root(target.parent), [target]
        elif target.is_dir():
            root, files = project_root(target), discover(target, include_soul=False)
        else:
            return Report(error=f"'{path}' is not a file or a folder.")
    else:
        if not cwd or not Path(cwd).is_dir():
            return Report(error="Could not determine the project folder; pass `path`.")
        root, files = project_root(Path(cwd)), discover(Path(cwd))
    allowed = [root.resolve()] + ([home.resolve()] if home is not None else [])
    report = Report(files_checked=len(files))
    floor = SEVERITY_RANK[severity]
    kept: list = []
    index = ProjectIndex(root)
    for file in files:
        for finding in lint_file(file, root, allowed, index):
            report.counts[finding.severity] += 1
            if SEVERITY_RANK[finding.severity] >= floor:
                kept.append(finding)
    kept.sort(key=lambda f: (-SEVERITY_RANK[f.severity], f.file, f.line or 0, f.rule))
    report.total_findings = len(kept)
    report.truncated = len(kept) > limit
    report.findings = kept[:limit]
    if not files:
        report.notes.append("No context files (AGENTS.md, CLAUDE.md, .hermes.md, .cursorrules, ...) were found.")
    return report


def _setting(get_config: Optional[Callable], key: str, default: Any) -> Any:
    if get_config is None:
        return default
    try:
        return get_config(key, default)
    except Exception:
        return default


def _session_cwd(session_cwd: Optional[Callable]) -> Optional[str]:
    if session_cwd is None:
        return None
    try:
        return (session_cwd() or "").strip() or None
    except Exception:
        return None


def run(get_config: Optional[Callable], session_cwd: Optional[Callable], *, path: Any = None,
        min_severity: Any = None, limit: Any = None) -> Report:
    configured_severity, configured_limit = normalise_options(
        _setting(get_config, "min_severity", "warning"), _setting(get_config, "max_findings", 100)
    )
    if path is not None and (not isinstance(path, str) or not path.strip()):
        return Report(error="`path` must be a non-empty string.")
    return lint_target(
        path.strip() if isinstance(path, str) else None, _session_cwd(session_cwd),
        min_severity=min_severity if min_severity is not None else configured_severity,
        max_findings=limit if limit is not None else configured_limit,
    )


def build_tool(get_config: Optional[Callable], session_cwd: Optional[Callable]) -> tuple:
    def handler(args: dict, **_kw: Any) -> str:
        try:
            report = run(get_config, session_cwd, path=args.get("path"), min_severity=args.get("min_severity"),
                         limit=args.get("limit"))
            return json.dumps(report.to_dict())
        except Exception as exc:  # never let a lint failure break the agent's turn
            return json.dumps({"error": f"context_lint failed: {exc}"})

    return _SCHEMA, handler


def format_report(report: Report) -> str:
    """The report as plain text for the slash command."""
    if report.error:
        return f"context-lint: {report.error}"
    counts = report.counts
    lines = [f"context-lint: {report.files_checked} file(s) checked: {counts['error']} error(s), "
             f"{counts['warning']} warning(s), {counts['info']} info"]
    for finding in report.findings:
        where = f"{finding.file}:{finding.line}" if finding.line else finding.file
        lines.append(f"  {finding.severity.upper():7} {finding.rule}  {where}  {finding.message}")
    if report.truncated:
        lines.append(f"  ... showing {len(report.findings)} of {report.total_findings} findings")
    elif not report.findings and report.files_checked:
        lines.append("  No findings at or above the configured severity.")
    lines.extend(f"  note: {note}" for note in report.notes)
    return "\n".join(lines)


def build_command(get_config: Optional[Callable], session_cwd: Optional[Callable]) -> Callable:
    def command(raw_args: str = "") -> str:
        argument = (raw_args or "").strip()
        return format_report(run(get_config, session_cwd, path=argument or None))

    return command
