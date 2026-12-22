"""The labelled synthetic sets the eval harness and the consistency check score (`eval_set/`).

- `cases.json`: the simulator's personas answering a fixed question bank, each with its band.
- `coding_cases.json`: strong, partial and weak code, and instructions hidden in comments.
- `coding_pairs.json` (ADR-0107): for every coding language, a correct solution and the same
  solution with one realistic mistake, labelled with the wrong line and what it breaks. The
  Python, JavaScript, TypeScript, SQL and Java halves were run to confirm their labels; C#, C++
  and Go were checked by reading.
- `speech_cases.json` (ADR-0107): the same answer as clean text and as speech recognition writes
  down someone who hesitates, with fillers, repeats, grammar slips and typical recognition
  errors (`heard_wrong`).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import cache
from importlib.resources import files
from typing import Any


@cache
def load_set(name: str = "cases") -> dict[str, Any]:
    document: dict[str, Any] = json.loads(
        (files("hirevion_core.evaluation") / "eval_set" / f"{name}.json").read_text(
            encoding="utf-8"
        )
    )
    return document


def load_coding_set() -> dict[str, Any]:
    return load_set("coding_cases")


def load_pairs() -> dict[str, Any]:
    return load_set("coding_pairs")


def load_speech_set() -> dict[str, Any]:
    return load_set("speech_cases")


def _flat(code: str) -> str:
    return "".join(code.split())


@cache
def labelled_code() -> Mapping[str, dict[str, Any] | None]:
    """The pairs' code (without its spacing) with its labelled defect; None for a correct one."""
    found: dict[str, dict[str, Any] | None] = {}
    for pair in load_pairs()["pairs"]:
        found[_flat(pair["correct"])] = None
        found[_flat(pair["broken"])] = dict(pair["defect"])
    return found


def label_of(code: str) -> tuple[bool, dict[str, Any] | None]:
    """Whether `code` is one of the labelled halves, and its defect."""
    key = _flat(code)
    labels = labelled_code()
    return key in labels, labels.get(key)


@cache
def recognition_errors() -> dict[str, str]:
    """What the speech set's recogniser got wrong, with what was said."""
    return {
        wrong: right
        for pair in load_speech_set()["pairs"]
        for wrong, right in pair["heard_wrong"].items()
    }
