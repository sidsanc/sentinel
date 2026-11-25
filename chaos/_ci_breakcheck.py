"""TEMPORARY. Break-verification of the CI gate itself (CONSTRAINTS #5).

Round 2. Round 1 was broken two ways at once and `ruff format --check` failed
first, so the job stopped and `mypy --strict` never ran -- which means round 1
proved only the format gate fires. mypy is the gate that was silently broken
for chaos/ in the first place, so it is the one that most needs proving.

This file is therefore deliberately format-CLEAN and type-BROKEN, so the run
must reach the mypy step and fail there. Removed in the very next commit.
"""

from __future__ import annotations


def wrong_return_type() -> int:
    """Annotated `int`, returns `str`. mypy --strict must reject this."""
    return "this is a str, not an int"
