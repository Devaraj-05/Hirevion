"""The AI reads a coding question and stops listening until it closes (owner, 2026-12-02: a doubt
asked while coding ended the coding round)."""

from hirevion_interview_agent.listening import listens


def test_a_coding_question_is_not_listened_to() -> None:
    assert not listens({"question": {"workspace": "code"}})


def test_spoken_and_design_questions_are_listened_to() -> None:
    assert listens({"question": {"workspace": "none"}})
    # A design question is answered by voice, with the notes pad beside it.
    assert listens({"question": {"workspace": "whiteboard"}})
    assert listens({"question": None})
    assert listens({})
