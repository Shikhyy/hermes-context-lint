"""
Hermes Agent plugin entrypoint: context-lint.

Registers one read-only tool (``context_lint``) and one slash command (``/context-lint``) that check the
project context files Hermes loads into every prompt. Nothing here touches the network or writes a file.
"""

from __future__ import annotations

from typing import Any

from .context_lint.tool import build_command, build_tool


def register(ctx: Any) -> None:
    """Called by the Hermes plugin loader."""
    get_config = getattr(ctx, "get_config", None)
    session_cwd = getattr(ctx, "session_cwd", None)

    schema, handler = build_tool(get_config, session_cwd)
    ctx.register_tool(name="context_lint", toolset="context-lint", schema=schema, handler=handler)

    ctx.register_command(
        "context-lint",
        build_command(get_config, session_cwd),
        description="Check AGENTS.md, CLAUDE.md and the other context files for credentials and dead references.",
        args_hint="[file-or-folder]",
    )
