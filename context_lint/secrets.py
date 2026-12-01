"""
Credential detection for context files.

Detection uses Hermes' own redactor (``agent.redact.redact_sensitive_text``, a documented public name) with
``force=True`` so it works even when the user has turned redaction off. A built-in pattern set is used only
outside Hermes. Obvious documentation placeholders (``sk-...``, ``<your-password>``, ``your_api_key_here``)
are ignored. This module returns LINE NUMBERS only: the matched text is never returned, logged or printed.
"""

from __future__ import annotations

import re

try:
    from agent.redact import redact_sensitive_text as _core_redact
except Exception:  # standalone use and tests outside a Hermes checkout
    _core_redact = None

_FALLBACK = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{20,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bbearer\s+[A-Za-z0-9._~+/=-]{20,}", re.IGNORECASE),
    re.compile(r"(?:password|passwd|secret|api[_-]?key|token)\w*\s*[=:]\s*['\"]?[^\s'\"<>]{8,}", re.IGNORECASE),
)
_PLACEHOLDER = re.compile(
    r"(\.\.\.|…|<[^>\n]+>|\byour[_ -]|\bx{3,}|\*{3,}|changeme|placeholder|example|replace[_-]?me|redacted"
    r"|\$\{|\$\(|\$[A-Z_]{3,}\b|\bTODO\b)",
    re.IGNORECASE,
)
_LONG_TOKEN = re.compile(r"[A-Za-z0-9_\-]{20,}")
_MAX_LINE = 2000


def _flagged(line: str) -> bool:
    if _core_redact is not None:
        try:
            return _core_redact(line, force=True) != line
        except Exception:
            pass
    return any(pattern.search(line) for pattern in _FALLBACK)


def is_placeholder(line: str) -> bool:
    """True when a flagged line is documentation: it has a placeholder marker and no real-looking token."""
    if not _PLACEHOLDER.search(line):
        return False
    for token in _LONG_TOKEN.findall(line):
        # A long mixed letter/digit token with no placeholder marker of its own is still a credential.
        if not _PLACEHOLDER.search(token) and re.search(r"\d", token) and re.search(r"[A-Za-z]", token):
            return False
    return True


def secret_lines(text: str) -> list:
    """1-based numbers of the lines that look like they contain a credential."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        line = line[:_MAX_LINE]
        if _flagged(line) and not is_placeholder(line):
            found.append(number)
    return found
