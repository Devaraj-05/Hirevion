"""The error counts, against cases worked out by hand (ADR-0114)."""

from __future__ import annotations

import pytest

from hirevion_voice_bench.wer import Count, compare, interval, words_of


@pytest.mark.parametrize(
    ("said", "heard"),
    [
        ("I've used Node.js for twenty five services.", "i have used node js for 25 services"),
        ("NodeJS", "Node JS"),
        ("PostgreSQL and MongoDB", "postgres QL and mongo DB"),
        ("Um, we do CI/CD with, uh, GitHub.", "We do C I C D with git hub"),
        ("One hundred and twenty requests", "120 requests"),
        ("Python three point one two", "Python 3.12"),
        ("Two lakh users, three point five crores", "200000 users 3.5 crores"),
        ("It's organised; it won't fail", "it is organized. It will not fail!"),
        ("99.9% uptime", "ninety nine point nine percent uptime"),
        ("C++, C# and .NET", "C plus plus, C sharp, and dotnet"),
        ("the pod's memory", "the pods memory"),
        ("AWS EC2 and S3", "A W S EC two and S three"),
        ("1,000 rows", "one thousand rows"),
        ("Kubernetes", "k8s"),
    ],
)
def test_how_it_is_written_is_no_error(said: str, heard: str) -> None:
    count = compare(said, heard, named=["S3"])
    assert (count.wer, count.confusions) == (0, [])


def test_numbers_and_letters() -> None:
    assert words_of("nineteen ninety nine") == ["19", "99"]
    assert words_of("two thousand and five hundred") == ["2500"]
    assert words_of("one or two, a point") == ["1", "or", "2", "a", "point"]
    assert words_of("twenty eleven") == ["20", "11"]
    assert words_of("I a") == ["i", "a"]


def test_a_hand_worked_case() -> None:
    # said:  we use KAFKA for the event queue and REDIS for caching      (11 words)
    # heard: we use CAFE  for the event queue and       for caching fast
    # one wrong, one missed, one invented: 3 / 11; of the 2 terms one is wrong and one missed.
    count = compare(
        "We use Kafka for the event queue and Redis for caching.",
        "we use cafe for the event queue and for caching fast",
        named=["Kafka", "Redis"],
    )
    assert (count.words, count.wrong, count.missed, count.invented) == (11, 1, 1, 1)
    assert count.wer == pytest.approx(3 / 11)
    assert (count.terms, count.terms_wrong, count.terms_missed) == (2, 1, 1)
    assert count.term_errors == 1.0 and count.terms_invented == 0


def test_a_term_is_one_word_and_one_error() -> None:
    count = compare("I know PostgreSQL well", "I know post grey sequel well")
    assert (count.words, count.terms, count.terms_wrong) == (4, 1, 1)
    assert (count.wrong, count.invented) == (1, 2)


def test_a_term_nobody_said_is_invented() -> None:
    count = compare("My son Jason has a rest", "My son JSON has REST", named=["REST"])
    assert (count.terms, count.terms_invented) == (1, 1)
    # Without the job naming it, `rest` is an ordinary word.
    assert compare("Take a rest", "Take a rest").terms == 0


def test_the_recognisers_homophones_are_errors() -> None:
    assert compare("Vue", "view", named=["Vue"]).terms_wrong == 1
    assert compare("JSON", "Jason").terms_wrong == 1


def test_nothing_said_and_nothing_heard() -> None:
    assert compare("", "").wer is None
    assert compare("one two", "").wer == 1.0
    assert compare("", "hello").invented == 1


def test_the_interval_is_drawn_over_speakers() -> None:
    def rate(count: Count) -> float | None:
        return count.wer

    good, bad = Count(words=100, wrong=0), Count(words=100, wrong=20)
    assert interval([[good, good]], rate) is None
    low, high = interval([[good, good], [bad, bad]], rate) or (None, None)
    # Two speakers: every draw is both good, one of each, or both bad.
    assert (low, high) == (0.0, 0.2)
    same = interval([[bad], [bad], [bad]], rate)
    assert same == (0.2, 0.2)
