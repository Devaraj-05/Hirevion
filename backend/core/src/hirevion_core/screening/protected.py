"""Words about who a person is rather than what they can do (PRD §3.2(1)): what the AI writes in
that way is never shown, whatever the prompt said. Used on the evidence evaluation's reasoning
(C8-38); kept from the v1 assessment (SP-05), whose cases are tested in
`test_screening_blind_review`."""

from __future__ import annotations

import re

_PROTECTED = re.compile(
    r"\b(?:male|female|woman|women|boy|girl|gender|sex|young|younger|youth|elderly|"
    r"man(?!-)|men(?!-)|old(?:er)?\s+(?:candidate|applicant|person|worker)|"
    r"(?:too|rather|fairly|quite)\s+old|(?:his|her|their|candidate'?s)\s+age|"
    r"age\s*:|ages?d?\s+\d+|\d+\s*(?:years?|yrs?)\s+old|"
    r"married|unmarried|marital|marriage|pregnan\w*|maternity|wife|husband|spouse|"
    r"(?:has|have|having|her|his|their|two|three|young|small)\s+(?:\w+\s+)?(?:children|kids)|"
    r"famil(?:y|ies)\s+(?:commitments?|responsibilit\w+)|religio\w*|hindu|muslim|christian|sikh|"
    r"jain|buddhist|caste|dalit|obc|nationality|ethnic\w*|disabilit\w*|"
    r"handicap\w*|health\s+(?:condition|issue)s?|"
    r"accent(?!-|\s+(?:insensitive|sensitive|folding|marks?|normali)))\b",
    re.IGNORECASE,
)


def about_the_person(text: str) -> bool:
    """Whether `text` speaks of who someone is (gender, age, family, religion, caste, health,
    accent, ...) rather than of their work."""
    return bool(_PROTECTED.search(text))
