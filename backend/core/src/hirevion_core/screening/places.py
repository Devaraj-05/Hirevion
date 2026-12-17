"""Places and languages the eligibility checks recognise (C8-37, ADR-0095): other spellings of a
place, the country of well-known cities, countries with their abbreviations, and language names.

A place that isn't listed still matches when it's written the same way. Anything these lists
can't settle goes to a recruiter, never to a failure."""

from __future__ import annotations

import re
from functools import lru_cache

from hirevion_core.jobs.taxonomy_data import fold

# Another spelling → the name used.
PLACE_ALIASES: dict[str, str] = {
    "bangalore": "bengaluru",
    "bombay": "mumbai",
    "madras": "chennai",
    "calcutta": "kolkata",
    "gurgaon": "gurugram",
    "trivandrum": "thiruvananthapuram",
    "cochin": "kochi",
    "mysore": "mysuru",
    "poona": "pune",
    "vizag": "visakhapatnam",
    "mangalore": "mangaluru",
    "baroda": "vadodara",
    "pondicherry": "puducherry",
    "new delhi": "delhi",
    "nyc": "new york",
    "new york city": "new york",
}

# A country's names and abbreviations → the name used.
COUNTRIES: dict[str, str] = {
    **{
        name: name
        for name in (
            "india",
            "united states",
            "united kingdom",
            "germany",
            "france",
            "netherlands",
            "ireland",
            "spain",
            "italy",
            "portugal",
            "switzerland",
            "sweden",
            "norway",
            "denmark",
            "finland",
            "poland",
            "belgium",
            "austria",
            "canada",
            "australia",
            "new zealand",
            "singapore",
            "malaysia",
            "japan",
            "china",
            "south korea",
            "philippines",
            "indonesia",
            "vietnam",
            "thailand",
            "united arab emirates",
            "saudi arabia",
            "qatar",
            "oman",
            "kuwait",
            "bahrain",
            "israel",
            "south africa",
            "nigeria",
            "kenya",
            "egypt",
            "brazil",
            "mexico",
            "sri lanka",
            "bangladesh",
            "nepal",
        )
    },
    "bharat": "india",
    "usa": "united states",
    "us": "united states",
    "united states of america": "united states",
    "uk": "united kingdom",
    "great britain": "united kingdom",
    "britain": "united kingdom",
    "england": "united kingdom",
    "scotland": "united kingdom",
    "wales": "united kingdom",
    "uae": "united arab emirates",
    "ksa": "saudi arabia",
    "korea": "south korea",
    "holland": "netherlands",
}

# Well-known cities → their country, so a job in India takes a candidate in Pune.
CITY_COUNTRIES: dict[str, str] = {
    **{
        city: "india"
        for city in (
            "bengaluru",
            "mumbai",
            "navi mumbai",
            "thane",
            "delhi",
            "gurugram",
            "noida",
            "greater noida",
            "ghaziabad",
            "faridabad",
            "hyderabad",
            "secunderabad",
            "chennai",
            "pune",
            "kolkata",
            "ahmedabad",
            "gandhinagar",
            "surat",
            "vadodara",
            "kochi",
            "thiruvananthapuram",
            "coimbatore",
            "madurai",
            "mysuru",
            "mangaluru",
            "hubli",
            "visakhapatnam",
            "vijayawada",
            "bhubaneswar",
            "nagpur",
            "nashik",
            "indore",
            "bhopal",
            "jaipur",
            "lucknow",
            "kanpur",
            "chandigarh",
            "mohali",
            "dehradun",
            "patna",
            "guwahati",
            "puducherry",
        )
    },
    **{
        city: "united states"
        for city in (
            "new york",
            "san francisco",
            "san jose",
            "seattle",
            "austin",
            "boston",
            "chicago",
            "los angeles",
            "atlanta",
            "dallas",
            "denver",
        )
    },
    **{
        city: "united kingdom"
        for city in ("london", "manchester", "edinburgh", "birmingham", "cambridge", "oxford")
    },
    **{city: "germany" for city in ("berlin", "munich", "frankfurt", "hamburg")},
    **{city: "canada" for city in ("toronto", "vancouver", "montreal")},
    **{city: "australia" for city in ("sydney", "melbourne")},
    **{city: "united arab emirates" for city in ("dubai", "abu dhabi")},
    "amsterdam": "netherlands",
    "dublin": "ireland",
    "paris": "france",
    "tokyo": "japan",
}

LANGUAGES: tuple[str, ...] = (
    "english",
    "hindi",
    "bengali",
    "bangla",
    "marathi",
    "telugu",
    "tamil",
    "gujarati",
    "urdu",
    "kannada",
    "odia",
    "malayalam",
    "punjabi",
    "assamese",
    "konkani",
    "sanskrit",
    "french",
    "german",
    "spanish",
    "portuguese",
    "italian",
    "dutch",
    "russian",
    "arabic",
    "japanese",
    "korean",
    "mandarin",
    "chinese",
    "cantonese",
    "turkish",
    "polish",
    "swedish",
    "norwegian",
    "danish",
    "finnish",
    "greek",
    "hebrew",
    "persian",
    "thai",
    "vietnamese",
    "indonesian",
    "malay",
    "tagalog",
    "swahili",
)

_DOTTED = re.compile(r"\b(?:[a-z]\.){2,}")
_PARTS = re.compile(r"[,/|;()]")


def squeeze(text: str) -> str:
    """`text` with dotted abbreviations closed up: "u.s.a." is "usa"."""
    return _DOTTED.sub(lambda found: found.group(0).replace(".", ""), text)


def canonical(place: str) -> str:
    """The name used for one place: "Bangalore" is "bengaluru", "U.K." is "united kingdom"."""
    name = " ".join(squeeze(fold(place)).strip(" .-").split())
    name = PLACE_ALIASES.get(name, name)
    return COUNTRIES.get(name, name)


def parts(value: str) -> list[str]:
    """A place as written ("Bangalore, Karnataka, India"), most specific first, each canonical."""
    return [name for name in (canonical(part) for part in _PARTS.split(value)) if name]


def country_of(place: str) -> str | None:
    """The country a canonical place is, or is in, when known."""
    if place in COUNTRIES.values():
        return place
    return CITY_COUNTRIES.get(place)


@lru_cache(maxsize=1)
def _country_patterns() -> tuple[tuple[re.Pattern[str], str], ...]:
    names = sorted(COUNTRIES, key=len, reverse=True)
    return tuple((re.compile(rf"\b{re.escape(name)}\b"), COUNTRIES[name]) for name in names)


def countries_in(text: str) -> set[str]:
    """The countries `text` names, by any of their names or abbreviations."""
    folded = squeeze(fold(text))
    return {country for pattern, country in _country_patterns() if pattern.search(folded)}


def language_in(text: str) -> str | None:
    """The first language `text` names."""
    folded = fold(text)
    found = [
        (match.start(), language)
        for language in LANGUAGES
        if (match := re.search(rf"\b{language}\b", folded))
    ]
    return min(found)[1] if found else None
