"""D1 code review of blind screening (SP-05): what the AI is not shown. Each line below is a way
resumes really say these things; the resume the AI reads has none of them and keeps the work."""

from collections.abc import Sequence
from typing import Any

import pytest

from hirevion_core.screening.blind import blind_text
from hirevion_core.screening.protected import about_the_person

NAME = {"name": {"value": "Priya Nair"}}
WORK = "Skills\nPython, SQL\n\nExperience\nEngineer, Acme Payments (2020 - present)\n"


def blind(lines: str, profile: dict[str, Any] | None = None, extra: Sequence[str] = ()) -> str:
    return blind_text(f"{lines}\n\n{WORK}", NAME if profile is None else profile, extra)


@pytest.mark.parametrize(
    "line",
    [
        "Father\u2019s Name: Anil Sharma",  # a typographic apostrophe, as Word writes it
        "Mother's name - Sunita",
        "Husband\u2019s Name: Vikram Rao",
        "Sex: Female",
        "Gender - F",
        "Male, 28 years old",
        "28 years old",
        "Age: 28 | Nationality: Indian",
        "Category: SC",
        "Caste: OBC",
        "Religion: Hindu",
        "Citizenship: Indian",
        "Blood Group: B+",
        "Mother Tongue: Malayalam",
        "Marital Status: Married",
        "Married",
        "Date of Birth: 14/03/1996",
        "12, MG Road, Koramangala, Bangalore 560034",
        "Flat 4B, Green Heights, HSR Layout, Bengaluru - 560102, India",
        "Plot 12, Sector 5, Noida 201301.",
        "Permanent Address: 4 Gandhi Nagar, Chennai",
        "Pin Code: 600020",
        "Portfolio: rahuldev.dev",
        "LinkedIn: rahul-sharma-123",
        "GitHub - rahul-sharma",
        "Twitter: @rahul_s",
        "johndoe.com",
        "Aadhaar No: 2345 6789 0123",
        "Passport No: K1234567",
    ],
)
def test_these_ways_of_saying_who_someone_is_are_not_shown(line: str) -> None:
    shown = blind(f"Summary\nBackend engineer\n{line}\nBuilt payment APIs")
    assert line not in shown
    assert "Built payment APIs" in shown and "Python, SQL" in shown


def test_an_address_below_its_label_goes_with_it() -> None:
    shown = blind(
        "Permanent Address:\nFlat 4B, Green Heights\nKoramangala\nBangalore\n\nSummary\nEngineer"
    )
    for part in ("Green Heights", "Koramangala"):
        assert part not in shown
    assert "Engineer" in shown


def test_the_personal_details_block_ends_at_its_blank_line_not_at_a_heading_it_knows() -> None:
    text = (
        "Skills: Python\n\nPersonal Details\nHobbies: chess\nLanguages: Tamil\n\n"
        "Work History\nEngineer, Acme Payments\nInternships\nIntern, Globex\n"
    )
    shown = blind_text(text, NAME)
    assert "Skills: Python" in shown  # the line before the heading is not part of it
    for gone in ("Personal Details", "Hobbies", "Tamil"):
        assert gone not in shown
    for kept in ("Work History", "Engineer, Acme Payments", "Internships", "Intern, Globex"):
        assert kept in shown


def test_work_that_mentions_these_words_is_kept() -> None:
    shown = blind(
        "Projects\nGender bias detector for hiring data\nPan-India rollout of the payments app\n"
        "Passport verification service (OCR)\nBuilt on Socket.IO and ASP.NET\n"
        "Led a cross-functional team serving 250000 users\n"
        "Cut the block size and processed 250000 records a day\n"
        "Used Spring @Transactional and @Cacheable with Lombok @Data"
    )
    for kept in (
        "Gender bias detector",
        "Pan-India rollout",
        "Passport verification service",
        "Socket.IO and ASP.NET",
        "cross-functional team serving 250000 users",
        "processed 250000 records a day",
        "@Transactional and @Cacheable",
    ):
        assert kept in shown


def test_the_name_goes_in_every_form_even_when_the_parser_found_none() -> None:
    text = "Sharma led the team\nPriya Nair\nrao and Li Wu both reviewed it\nBuilt APIs"
    shown = blind_text(text, {"name": {"value": "Sharma, Rahul"}}, extra_names=["Li Wu"])
    assert shown == "Priya Nair\nBuilt APIs"  # (Priya Nair is not who this resume is about)
    unknown = blind_text(
        "Priya Nair, engineer\nBuilt APIs", {"name": None}, extra_names=["Priya Nair"]
    )
    assert unknown == "Built APIs"
    # A name made of short parts is matched whole, not word by word.
    assert blind_text("Wu is a common word\nLi Wu\nBuilt APIs", {}, extra_names=["Li Wu"]) == (
        "Wu is a common word\nBuilt APIs"
    )


# What the AI writes about a person is checked too: a line about who someone is (gender, age,
# family, religion, caste, health, accent) is never shown; work that only uses such a word is.


@pytest.mark.parametrize(
    "comment",
    [
        "Strong for a young female engineer",
        "Likely to leave after marriage",
        "Her age might be an issue",
        "Aged 45, so may be slow to learn",
        "Has two young children at home",
        "Strong accent, hard to follow",
        "Probably too old for this team",
    ],
)
def test_comments_about_who_someone_is_are_caught(comment: str) -> None:
    assert about_the_person(comment)


@pytest.mark.parametrize(
    "comment",
    [
        "Fixed a race condition in the payments queue",
        "Mentored five engineers",
        "Built React components that render children props",
        "Mitigated man-in-the-middle attacks on the payments gateway",
        "Modernised aged legacy systems",
        "Added accent-insensitive search",
        "Built age verification for the checkout",
    ],
)
def test_engineering_words_that_look_like_traits_are_not(comment: str) -> None:
    assert not about_the_person(comment)
