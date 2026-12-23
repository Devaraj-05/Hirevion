"""Resumes in other languages (audit Q105, ADR-0136): which language, its headings, its dates and
digits, and identity numbers in it. Every resume here is made up; one for each language says the
same as the English one."""

from __future__ import annotations

from datetime import date

import pytest

from hirevion_core.candidates.intelligence import parse_month
from hirevion_core.documents import pii
from hirevion_core.documents.languages import (
    NAMES,
    broken,
    detect_language,
    foreign,
    western_digits,
)
from hirevion_core.documents.quotes import verified
from hirevion_core.documents.sections import detect, normalise
from hirevion_core.documents.text import extract, needs_ocr

from .language_resumes import RESUMES, lines_of, pdf_of, text_of

TODAY = date(2026, 12, 23)


def test_there_is_a_resume_in_each_language() -> None:
    assert set(RESUMES) == set(NAMES)


@pytest.mark.parametrize("code", RESUMES)
def test_the_language_is_told(code: str) -> None:
    found = detect_language(text_of(code))
    assert found is not None and (found.code, found.known) == (code, True)


@pytest.mark.parametrize("code", RESUMES)
def test_its_headings_open_the_same_sections(code: str) -> None:
    names = [section.name for section in detect(text_of(code))]
    assert names == ["summary", "skills", "experience", "qualifications"]


@pytest.mark.parametrize("code", RESUMES)
def test_its_months_and_until_today(code: str) -> None:
    start, end = RESUMES[code]["dates"].split(" - ")
    began, ended = parse_month(start, as_of=TODAY), parse_month(end, as_of=TODAY)
    assert began == parse_month("2019-06", as_of=TODAY)
    assert ended == parse_month("2026-12", as_of=TODAY)


@pytest.mark.parametrize("code", RESUMES)
def test_its_letters_are_no_hidden_characters(code: str) -> None:
    text, hidden = normalise(text_of(code))
    assert hidden == 0
    assert RESUMES[code]["duty"] in text


def test_another_language_is_named_and_not_one_of_ours() -> None:
    for text, code in (
        ("Опыт работы: разработчик программного обеспечения, Москва", "ru"),
        ("工作经验 软件工程师 北京 开发支付系统", "zh"),
        ("تجربہ: سافٹ ویئر انجینئر، لاہور میں کام کیا ہے", "ur"),
    ):
        found = detect_language(text)
        assert found is not None and (found.code, found.known) == (code, False)


def test_a_few_words_say_nothing() -> None:
    for text in ("", "Python, Django, AWS", "12 / 2019", "John Smith\njohn@example.test"):
        assert detect_language(text) is None


def test_an_english_resume_with_words_of_another_language_stays_english() -> None:
    text = text_of("en") + "\nLanguages: English, हिन्दी, Français\nCafé Noir, São Paulo"
    found = detect_language(text)
    assert found is not None and found.code == "en"


def test_what_is_certainly_not_english() -> None:
    assert foreign("पाइथन में भुगतान एपीआई बनाए")
    assert foreign("Entwicklung von Zahlungs-APIs in Python, die von der Bank genutzt werden")
    assert not foreign("Python, Django, PostgreSQL")
    assert not foreign("Built payment APIs for the bank")


def test_a_joiner_hides_nothing_in_an_indian_script_and_does_elsewhere() -> None:
    kannada = "ಎಂಜಿನಿಯರ್\u200cಗಳ ತಂಡ"
    assert normalise(kannada) == (kannada, 0)
    assert normalise("Kuber\u200cnetes ex\u200dpert") == ("Kubernetes expert", 2)


def test_a_quote_is_found_however_its_script_is_typed() -> None:
    text = "जून २०१९ से पाइथन; ಎಂಜಿನಿಯರ್\u200cಗಳ ತಂಡ"
    assert verified("जून 2019 से पाइथन", text)
    assert verified("ಎಂಜಿನಿಯರ್ಗಳ ತಂಡ", text)
    assert not verified("जून 2018 से पाइथन", text)


def test_months_with_a_day_and_in_words() -> None:
    def month(value: str) -> tuple[int, int] | None:
        found = parse_month(value, as_of=TODAY)
        return None if found is None else (found.first, found.last)

    june = 2019 * 12 + 5
    assert month("15.06.2019") == (june, june)
    assert month("15/06/2019") == (june, june)
    assert month("04/05/2019") == (2019 * 12 + 3, 2019 * 12 + 4)  # April or May
    assert month("junio de 2019") == month("juin 2019") == month("giugno 2019") == (june, june)
    assert month("45/45/2019") is None


# Personal data in any script


def test_identity_numbers_in_other_digits_are_masked() -> None:
    """Checked numbers from the public test range; written in Hindi and Bengali digits."""
    number = "2341 2341 2346"
    assert [m.kind for m in pii.find(f"Aadhaar: {number}")] == ["aadhaar"]
    for zero in ("\u0966", "\u09e6", "\u0be6"):
        written = "".join(chr(ord(zero) + int(c)) if c.isdigit() else c for c in number)
        masked = pii.mask(f"आधार संख्या: {written}")
        assert masked.counts == {"aadhaar": 1}
        assert "2346" in western_digits(masked.text) and written not in masked.text


def test_a_birthday_and_a_phone_number_are_seen_in_each_language() -> None:
    for line in (
        "जन्म तिथि: १५ अगस्त १९९५",
        "Geburtsdatum: 15.08.1995",
        "Date de naissance : 15 août 1995",
        "Fecha de nacimiento: 15 de agosto de 1995",
        "பிறந்த தேதி: 15 ஆகஸ்ட் 1995",
    ):
        assert "dob" in [m.kind for m in pii.find(line)], line
    for line in ("Téléphone : 06 12 34 56 78", "Telefon: 030 1234 5678", "मोबाइल: ९८७६५४३२१०"):
        assert "phone" in [m.kind for m in pii.find(line)], line


# Files whose text came out broken


def test_letters_in_the_drawn_order_are_read_from_the_picture() -> None:
    whole = "हिन्दी में विकास किया और टीम का नेतृत्व किया " * 3
    drawn = " िहन्दी में िवकास िकया और टीम का नेतृत्व िकया" * 3
    assert not broken(whole) and broken(drawn)
    assert broken("(cid:12)(cid:7)(cid:3) " * 10)
    assert needs_ocr([whole, drawn, "Built payment APIs in Python for the bank", ""]) == [2, 4]


@pytest.mark.parametrize("code", RESUMES)
def test_a_pdf_keeps_every_letter(code: str) -> None:
    read = extract(pdf_of(lines_of(code)), "pdf")
    assert normalise(read.text)[0] == text_of(code)
    assert needs_ocr(read.page_texts) == []


POLISH = """Zofia Nowak
Inżynier oprogramowania z doświadczeniem w systemach płatności, pracuje w Krakowie.
Umiejętności: Python, Django, PostgreSQL
Tworzyłam interfejsy płatności, z których korzysta dwanaście zespołów w naszej firmie.
Kierowałam zespołem pięciu inżynierów i odpowiadałam za wdrożenia oraz jakość kodu.
Uniwersytet Jagielloński, informatyka, studia magisterskie, 2012 - 2016"""
INDONESIAN = """Dewi Lestari
Insinyur perangkat lunak yang bekerja pada sistem pembayaran di Jakarta sejak tahun 2019.
Keahlian: Python, Django, PostgreSQL
Membangun layanan pembayaran yang digunakan oleh dua belas tim di seluruh perusahaan kami.
Memimpin tim beranggotakan lima insinyur serta bertanggung jawab atas mutu kode setiap rilis.
Universitas Indonesia, ilmu komputer, sarjana, 2012 - 2016"""


@pytest.mark.parametrize("text", [POLISH, INDONESIAN], ids=["pl", "id"])
def test_a_language_we_cannot_name_is_still_not_english(text: str) -> None:
    found = detect_language(text)
    assert found is not None and not found.known
    assert (found.code, found.name) == ("und", "another language")


def test_a_list_of_names_and_a_few_words_is_not_another_language() -> None:
    assert detect_language("José Núñez\nPython, Django, PostgreSQL") is None
    listed = "Python Java Go Rust Kafka Redis Docker Kubernetes Terraform Ansible Jenkins " * 5
    found = detect_language(f"Skills\n{listed}\nBuilt and ran the platform")
    assert found is None or found.code == "en"
