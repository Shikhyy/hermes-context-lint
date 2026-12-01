"""context-lint: a read-only linter for the context files Hermes loads into every prompt."""

from .findings import SEVERITIES, Finding, Report
from .tool import lint_target

__all__ = ["SEVERITIES", "Finding", "Report", "lint_target"]
