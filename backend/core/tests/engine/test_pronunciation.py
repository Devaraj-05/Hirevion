"""What the voice is given for technical text (ADR-0114)."""

from __future__ import annotations

import itertools

import pytest

from hirevion_core.engine.pronunciation import Pronouncer, pronounce, terms


def test_the_list_respells_more_than_150_terms_and_none_twice() -> None:
    respelled = [term for term in terms() if term.spoken != term.written]
    assert len(respelled) >= 150
    written = [term.written for term in terms()]
    assert len(set(written)) == len(written)
    # Nothing a voice would read out as a symbol.
    assert not [term for term in respelled if set(term.spoken) & set("+#./_`&@()")]


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("Use PostgreSQL with SQL and Node.js.", "Use Postgres Q L with S Q L and Node J S."),
        ("postgresql and json", "Postgres Q L and Jason"),
        ("C++ and C#", "C plus plus and C sharp"),
        ("ASP.NET on .NET", "A S P dot net on dot net"),
        ("PL/SQL, CI/CD and TCP/IP", "P L S Q L, C I C D and T C P I P"),
        ("REST/GraphQL", "Rest/Graph Q L"),
        ("Compare JWTs and SLAs", "Compare J W T's and S L A's"),
        ("A tuple, two tuples", "A tupple, two tupples"),
        ("HTTP/2 or HTTPS?", "H T T P 2 or H T T P S?"),
        ("a B.Tech from an NIT", "a B Tech from an N I T"),
        ("L&T, TCS and PhonePe", "L and T, T C S and Phone Pay"),
    ],
)
def test_terms_are_said_the_way_people_say_them(written: str, spoken: str) -> None:
    assert pronounce(written) == spoken


@pytest.mark.parametrize(
    "text",
    [
        "MySQLdb",
        "Take a rest, then use soap.",
        "Go on, and go in C, R or Rust with Spring and Swift.",
        "It is a nit, and that is it.",
        "What is the base case?",
        "Tell me about AWS and its API.",
        "It waits 1.25 seconds, about 3.5 times as long. By 1.5 times.",
        "Tell me about Bengaluru.",
    ],
)
def test_ordinary_words_and_well_known_names_are_left_alone(text: str) -> None:
    assert pronounce(text) == text


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("O(1)", "O of 1"),
        ("O(n)", "O of N"),
        ("O(log n)", "O of log N"),
        ("O(n log n)", "O of N log N"),
        ("O(n^2) or O(n²)", "O of N squared or O of N squared"),
        ("O(2^n)", "O of 2 to the N"),
        ("O(V + E)", "O of V plus E"),
        ("Θ(n)", "theta of N"),
        ("Python 3.12 and v2.0", "Python 3 point 12 and version 2 point 0"),
        ("version 1.2.3.", "version 1 point 2 point 3."),
        ("What does `useEffect` do?", "What does use effect do?"),
        ("Raise max_connections.", "Raise max connections."),
        ("Python's __init__", "Python's dunder init"),
        (
            "Open package.json, main.py and .env.",
            "Open package dot Jason, main dot P Y and dot env.",
        ),
        ("Is it == or ===?", "Is it double equals or ===?"),
        ("Call toString() first", "Call to string first"),
    ],
)
def test_code_versions_and_complexity_are_read_as_a_person_would(written: str, spoken: str) -> None:
    assert pronounce(written) == spoken


def test_names_in_capitals_are_names() -> None:
    assert pronounce("Hello PRIYANKA, welcome.") == "Hello Priyanka, welcome."
    # Four letters could be an acronym, unless we know that it is this person.
    assert pronounce("Hello RAVI.") == "Hello RAVI."
    assert pronounce("Hello RAVI.", names=["RAVI KUMAR"]) == "Hello Ravi."
    assert pronounce("Hello S.", names=["S"]) == "Hello S."


LONG = (
    "Hello RAVI. With Python 3.12 and PostgreSQL, is a B+ tree lookup O(log n) or O(n log n)? "
    "Think of Spring Boot, Node.js, CI/CD and `max_connections` in package.json, then C++."
)


def test_a_term_cut_by_a_chunks_end_is_still_found() -> None:
    whole = pronounce(LONG, names=["RAVI"])
    assert "Python 3 point 12" in whole and "B plus tree" in whole
    for first, second in itertools.combinations(range(0, len(LONG) + 1, 3), 2):
        voice = Pronouncer(["RAVI"])
        parts = [LONG[:first], LONG[first:second], LONG[second:]]
        assert "".join([voice.feed(part) for part in parts] + [voice.finish()]) == whole
    voice = Pronouncer(["RAVI"])
    assert "".join([voice.feed(letter) for letter in LONG] + [voice.finish()]) == whole


def test_no_more_than_the_open_term_is_held_back() -> None:
    voice = Pronouncer()
    assert voice.feed("How does Post") == "How does "
    assert voice.feed("greSQL work ") == "Postgres Q L work "
    assert voice.feed("in O(n log ") == "in "
    assert voice.feed("n) time? Yes.") == "O of N log N time? "
    assert voice.finish() == "Yes."
    assert voice.finish() == ""
