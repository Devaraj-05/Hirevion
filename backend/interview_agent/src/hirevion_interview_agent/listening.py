"""Whether the interviewer listens (C8-14, owner 2026-12-02): a coding question is answered in
its console, so once the AI has read it, the candidate's voice isn't taken until the question
closes (Submit, its time limit or the interview's end). Every other question, a design question
with its notes pad included, is answered by voice."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def listens(state: Mapping[str, Any]) -> bool:
    """`state` is the `hv.state` message the agent publishes with what it says."""
    question = state.get("question") or {}
    return question.get("workspace") != "code"
