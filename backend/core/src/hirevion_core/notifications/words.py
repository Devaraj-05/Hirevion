"""A notification in words, for the emails. The web app has its own in its message catalogues
(`notifications.kinds`); both are read by people, so neither says more than its reader may see."""

from __future__ import annotations

from hirevion_core.notifications.service import Shown

REQUESTS = {
    "reschedule": "another interview time",
    "support": "help",
    "accommodation": "an adjustment to the interview",
    "alternative_process": "another way to be interviewed",
    "data_access": "a copy of their data",
    "data_correction": "a correction of their data",
    "data_erasure": "their data to be deleted",
    "grievance": "a complaint to be looked at",
    "nomination": "somebody to act for them",
    "consent_withdrawal": "to withdraw their consent",
}
_NOBODY = "A candidate"


def _count(count: int, one: str, many: str) -> str:
    return one if count == 1 else f"{count} {many}"


def sentence(shown: Shown) -> str:
    """One line, without a full stop: it is a subject as well."""
    row, data = shown.row, shown.row.data
    who = " ".join((shown.candidate_name or _NOBODY).split())
    job = " ".join((shown.job_title or "").split())
    at = f": {job}" if job else ""
    many = row.count > 1
    match row.kind:
        case "help_requested":
            return f"{who} asked for help{at}"
        case "problem_reported":
            return f"{who} reported a technical problem{at}"
        case "no_time_suits":
            return f"None of the interview times suits {who}{at}"
        case "evaluation_ready":
            return (
                f"{row.count} interview reports are ready{at}"
                if many
                else f"The interview report of {who} is ready{at}"
            )
        case "decision_needed":
            waits = _count(row.count, "1 candidate waits", "candidates wait")
            return f"{waits} for your decision{at}"
        case "resumes_screened":
            return f"{_count(row.count, '1 resume', 'resumes')} screened{at}"
        case "interview_scheduled":
            return (
                f"{row.count} interviews scheduled{at}"
                if many
                else f"An interview with {who} was scheduled{at}"
            )
        case "interview_booked":
            return f"{who} chose an interview time{at}"
        case "interview_completed":
            return (
                f"{row.count} interviews finished{at}"
                if many
                else f"{who} finished the interview{at}"
            )
        case "interview_missed":
            if many:
                return f"{row.count} interviews didn't take place or stopped early{at}"
            if data.get("how") == "abandoned":
                return f"The interview of {who} stopped early{at}"
            return f"{who} didn't take the interview in time{at}"
        case "request_received":
            return f"{who} asks for {REQUESTS.get(str(data.get('request')), 'something')}"
        case "request_due":
            asked = REQUESTS.get(str(data.get("request")), "something")
            return f"Answer {who} by {data.get('due')}: they asked for {asked}"
        case "email_bounced":
            return f"Email to {who} can't be delivered{at}"
        case "connection_failing":
            if data.get("what") == "webhook":
                return f'The webhook "{data.get("name")}" was turned off'
            return f'The connection "{data.get("name")}" stopped working'
        case "budget_warning":
            return f"{data.get('percent')}% of this month's AI budget is used"
        case "new_sign_in":
            place = " on ".join(str(p) for p in (data.get("browser"), data.get("system")) if p)
            return f"New sign-in to your account from {place or 'an unknown browser'}"
    return "Something happened"
