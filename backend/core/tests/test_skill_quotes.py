"""The resume's own words for the skills a job matched (C8-32): one line that backs several
skills is quoted once."""

from hirevion_core.screening.engine import _skill_quotes


def test_a_line_backing_several_skills_is_quoted_once() -> None:
    line = "Languages: Python, TypeScript, JavaScript, SQL, Java"
    profile = {
        "skills": [
            {"name": "Python", "quote": line},
            {"name": "TypeScript", "quote": line},
            {"name": "SQL", "quote": line},
            {"name": "Django", "quote": "Built REST APIs with Django"},
        ]
    }
    assert _skill_quotes(profile, ["Python", "TypeScript", "SQL", "Django"]) == [
        line,
        "Built REST APIs with Django",
    ]


def test_at_most_five_different_quotes() -> None:
    profile = {"skills": [{"name": f"Skill{i}", "quote": f"Used Skill{i}"} for i in range(8)]}
    quotes = _skill_quotes(profile, [f"Skill{i}" for i in range(8)])
    assert quotes == [f"Used Skill{i}" for i in range(5)]
