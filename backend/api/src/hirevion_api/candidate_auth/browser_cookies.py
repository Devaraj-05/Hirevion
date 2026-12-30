"""The browser interview's cookies (ADR-0164), named apart from the portal's and the recruiter's.

The refresh token is what keeps a sign-in for eight hours, so a script on the page never sees it:
it lives in an `HttpOnly` cookie of the candidate's own host, and is worth nothing without the
device key beside it. `Strict`, because nothing outside the page ever has a reason to send it.
"""

from __future__ import annotations

from fastapi import Response

INTERVIEW_REFRESH_COOKIE = "__Host-hv_interview_refresh"
# Readable by the page, which repeats it in X-CSRF-Token (double submit) and learns from it that
# there is a sign-in to restore.
INTERVIEW_CSRF_COOKIE = "__Host-hv_interview_csrf"


def set_interview_cookies(
    response: Response, refresh_token: str, csrf_token: str, *, seconds: int
) -> None:
    # They outlive the browser's window: a browser that crashed comes back to its interview.
    response.set_cookie(
        INTERVIEW_REFRESH_COOKIE,
        refresh_token,
        max_age=seconds,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        INTERVIEW_CSRF_COOKIE,
        csrf_token,
        max_age=seconds,
        httponly=False,
        secure=True,
        samesite="strict",
        path="/",
    )


def clear_interview_cookies(response: Response) -> None:
    response.delete_cookie(
        INTERVIEW_REFRESH_COOKIE, path="/", secure=True, httponly=True, samesite="strict"
    )
    response.delete_cookie(INTERVIEW_CSRF_COOKIE, path="/", secure=True, samesite="strict")
