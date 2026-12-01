# Localisation packs

PRD §102 asks that UI strings, email templates, interview instructions and policy text live outside the code, one pack per language. ADR-0062 records the decision. The platform ships **en-IN** (the default) and **en-US**.

## Where each pack lives

| What | Pack | Chosen by |
|---|---|---|
| Recruiter app and candidate portal | `recruitment-platform/messages/<locale>.json` | the reader's chosen language |
| Desktop interview app | `ai-interviewer-desktop/src/i18n/<locale>.json` | the candidate's language |
| Phone camera page | `third-eye/src/i18n/<locale>.json` | the phone's own languages |
| Emails | `backend/core/src/hirevion_core/mail/templates/<locale>/` (subject, text and HTML per email) | the recipient's language |
| Interview instructions and the consent notice | `backend/core/src/hirevion_core/interview_session/packs/<locale>.json` | the interview's language |
| Policies (privacy, recording, proctoring, retention, deletion, support) | `docs/policies/<key>.md`, overridden per language by `docs/policies/<locale>/<key>.md` | the reader's language on the portal |

An organisation's own instructions (Administration → Organisation) replace the pack's instructions for its interviews.

## Adding a language

1. Add it to `LOCALES` in `backend/core/src/hirevion_core/locales.py` and in `recruitment-platform/src/i18n/locales.ts`.
2. Copy every pack in the table above from `en-IN` and translate it. Keep the keys. Policies need a folder only if their text differs.
3. Run `uv run pytest backend/core/tests/test_locale_packs.py`. It fails until every pack exists with the same keys as `en-IN`.
4. Change `NOTICE_VERSION` in `interview_session/briefing.py` if the notice's meaning changed, so consents given to the old wording are asked again.

The AI interviewer speaks English today: its phrasing and prompts aren't in these packs. Offering it in another language needs translated prompts and an evaluation run (ADR-0034) first.
