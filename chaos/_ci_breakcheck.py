"""TEMPORARY. Break-verification of the CI gate itself (CONSTRAINTS #5).

This file is deliberately broken in two independent ways so that the new
workflow can be shown to FAIL, not merely to run. It is removed in the very
next commit. A gate that has only ever been seen green is not a gate.

  1. formatting violation  -> `ruff format --check` must fail
  2. return-type violation -> `mypy --strict` must fail
"""

from __future__ import annotations


def deliberately_misformatted(   a: int,b: int ) ->   int:
    x   =    a+b
    return   x


def wrong_return_type() -> int:
    return "this is a str, not an int"
