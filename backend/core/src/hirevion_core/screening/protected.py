"""Words about who a person is rather than what they can do (PRD §3.2(1)): what the AI writes in
that way is never shown, whatever the prompt said. Used on the evidence evaluation's reasoning
(C8-38); kept from the v1 assessment (SP-05), whose cases are tested in
`test_screening_blind_review`. The pattern itself lives in `hirevion_core.protected_topics`, which
the interviewer shares (ADR-0106)."""

from __future__ import annotations

from hirevion_core.protected_topics import about_the_person

__all__ = ["about_the_person"]
