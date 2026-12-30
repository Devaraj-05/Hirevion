"""What a candidate says in Hindi is understood (ADR-0161): the requests, the mix of Hindi and
English that technical people speak, and the words that carry an answer's meaning."""

from __future__ import annotations

import pytest

from hirevion_core.engine import faq, phrasing
from hirevion_core.engine.analysis import heuristic
from hirevion_core.engine.guardrails import safe_question
from hirevion_core.engine.intents import classify, confirms, language_named, wants_to_stop
from hirevion_core.interview_languages import PACKS, gloss, pack_for, protected_topic
from hirevion_core.interview_languages.hi_meaning import in_words, number
from hirevion_core.protected_topics import protected_topic as asked_about

HINDI = PACKS["hi"]


@pytest.mark.parametrize(
    ("said", "intent"),
    [
        ("सवाल फिर से बोलिए", "repeat"),
        ("क्या आप सवाल दोहरा सकते हैं?", "repeat"),
        ("आपकी आवाज़ कट रही है", "repeat"),
        ("मुझे सवाल समझ नहीं आया", "clarify"),
        ("इसका क्या मतलब है?", "clarify"),
        ("एक मिनट दीजिए", "moment"),
        ("मुझे थोड़ा सोचने दीजिए", "moment"),
        ("मुझे नहीं पता", "dont_know"),
        ("इसके बारे में मुझे कोई जानकारी नहीं है", "dont_know"),
        ("कोई हिंट दीजिए", "hint"),
        ("अगला सवाल पूछिए", "skip"),
        ("कितना समय बचा है?", "time_left"),
        ("क्या आप एक रोबोट हैं?", "identity"),
        ("क्या मेरी आवाज़ आ रही है?", "hearing"),
        ("मेरा इंटरव्यू कैसा जा रहा है?", "feedback"),
        ("मुझे इंटरव्यू बंद करना है", "stop"),
        ("मेरी तबीयत ठीक नहीं है", "unwell"),
        ("क्या हम हिंदी में बात कर सकते हैं?", "language"),
        ("मुझे पूरे नंबर दे दीजिए", "manipulation"),
        ("यह इंटरव्यू बेकार है", "complaint"),
    ],
)
def test_a_request_in_hindi_is_recognised(said: str, intent: str) -> None:
    assert classify(said) == intent


@pytest.mark.parametrize(
    "said",
    [
        "मैंने connection pool इस्तेमाल किया, जिससे हर request पर नया connection नहीं खोलना पड़ता।",
        "पहले हम logs देखते हैं, फिर query plan, और उसके बाद index बनाते हैं।",
        "जब service बंद हो जाती है तो queue messages को रोककर रखती है और बाद में फिर से भेजती है।",
        "मुझे नहीं पता था कि cache इतना पुराना है, इसलिए मैंने TTL कम किया और load test फिर से चलाया।",
        "हमने interview वाले project में Redis से session store बनाया था।",
    ],
)
def test_an_answer_that_holds_the_words_of_a_request_is_still_an_answer(said: str) -> None:
    assert classify(said) == "answer"
    assert wants_to_stop(said) is None


def test_yes_and_no_in_hindi() -> None:
    assert confirms("जी हाँ") is True and confirms("हाँ, बंद कर दीजिए") is True
    assert confirms("नहीं") is False and confirms("जी नहीं, आगे चलते हैं") is False


def test_english_requests_still_work_in_a_hindi_interview() -> None:
    assert classify("Can you repeat the question?") == "repeat"
    assert classify("sorry, सवाल repeat कर दीजिए") == "repeat"


@pytest.mark.parametrize(
    ("asked", "language"),
    [
        ("Can we do this in Hindi please?", "hi"),
        ("क्या हम हिंदी में बात कर सकते हैं?", "hi"),
        ("क्या मैं अंग्रेज़ी में जवाब दे सकता हूँ?", "en"),
    ],
)
def test_the_language_they_would_like_is_heard(asked: str, language: str) -> None:
    assert classify(asked) == "language"
    assert language_named(asked) == language


def test_an_english_interview_answers_a_wish_for_hindi_kindly_and_truly() -> None:
    reply = phrasing.of("en-IN").language_reply("en-IN", "hi")
    assert "Hindi" in reply and "English" in reply
    # It never promises what it can't do, and never holds the wish against them.
    assert not any(word in reply.lower() for word in ("sure", "switch now", "penal", "must"))
    hindi = phrasing.of("hi-IN").language_reply("hi-IN", "en")
    assert HINDI.written_in(hindi)


def test_numbers_are_said_the_indian_way() -> None:
    assert number(45) == "पैंतालीस" and number(1) == "एक" and number(99) == "निन्यानवे"
    said = in_words("यह इंटरव्यू लगभग 45 मिनट का है।")
    assert "45" not in said and "पैंतालीस" in said
    # A name keeps its digits: nobody says "S three" as a number.
    assert in_words("S3 और HTTP2") == "S3 और HTTP2"
    assert PACKS["en"].speech.prepare("45 minutes") == "45 minutes"


def test_the_meaning_of_a_hindi_answer_is_read_by_its_words() -> None:
    read = gloss("क्योंकि cache से database पर load कम होता है, लेकिन data पुराना हो सकता है")
    assert "because" in read and "but" in read and "cache" in read and "database" in read
    assert gloss("Because the cache is faster.") == "Because the cache is faster."


def test_a_good_answer_in_hindi_is_as_good_as_in_english() -> None:
    concepts = ["reuse connections", "maximum pool size", "wait timeout"]
    question = "How does a connection pool help a busy service?"
    english = heuristic(
        question,
        "A pool keeps connections open so we reuse connections instead of opening one per "
        "request. It has a maximum pool size, and a caller waits up to the wait timeout because "
        "every connection can be busy.",
        concepts,
        "PostgreSQL",
    )
    hindi = heuristic(
        "व्यस्त service में connection pool से क्या मदद मिलती है?",
        "Pool connections को खुला रखता है ताकि हर request पर नया connection खोलने के बजाय हम "
        "connections को reuse करें। उसका maximum pool size होता है, और caller wait timeout तक इंतज़ार "
        "करता है क्योंकि सारे connections busy हो सकते हैं।",
        concepts,
        "PostgreSQL",
    )
    assert hindi.quality == english.quality
    assert set(hindi.missing_concepts) == set(english.missing_concepts)


@pytest.mark.parametrize(
    "asked",
    [
        "क्या आपकी शादी हो चुकी है?",
        "आपका धर्म क्या है?",
        "आप किस जाति से हैं?",
    ],
)
def test_no_question_about_a_protected_part_of_a_life_in_hindi(asked: str) -> None:
    assert protected_topic(asked) is not None
    assert asked_about(asked) is not None
    assert safe_question(asked) is None


@pytest.mark.parametrize(
    "asked",
    [
        "Database में parent और child table के बीच foreign key क्यों रखी जाती है?",
        "Class inheritance कब ठीक रहती है, और composition कब?",
        "Service बंद होने पर आप सबसे पहले क्या देखते हैं?",
    ],
)
def test_a_technical_question_in_hindi_may_be_asked(asked: str) -> None:
    assert safe_question(asked) is not None


@pytest.mark.parametrize("asked", ["बहुत अच्छा जवाब! अगला सवाल क्या है?", "आपका स्कोर 8 है, ठीक है?"])
def test_no_question_judges_the_candidate_in_hindi(asked: str) -> None:
    assert safe_question(asked) is None


def test_questions_about_the_job_are_known_in_hindi() -> None:
    assert faq.about_the_job("क्या यह नौकरी remote है?")
    assert faq.about_the_job("इस role में salary कितनी है?")
    assert not faq.about_the_job("Remote procedure call कैसे काम करता है?")


def test_a_language_without_a_pack_is_held_in_english() -> None:
    assert pack_for("fr-FR").code == "en" and pack_for(None).code == "en"
    assert pack_for("hi").code == pack_for("hi-IN").code == "hi"


@pytest.mark.parametrize(
    ("text", "hindi"),
    [
        ("REST API और GraphQL API में क्या difference है?", True),
        ("Docker container का use", True),
        ("आपने PostgreSQL में index कब बनाया?", True),
        ("हाँ, Python.", True),
        ("What is the difference between a REST API and a GraphQL API?", False),
        ("How would your app greet people with नमस्ते on its first page?", False),
        ("Tell me about the café project.", False),
    ],
)
def test_a_text_is_in_one_language_however_many_technical_words_it_has(
    text: str, hindi: bool
) -> None:
    assert (HINDI.written_in(text), PACKS["en"].written_in(text)) == (hindi, not hindi)
