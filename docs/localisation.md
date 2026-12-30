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

## A language to hold interviews in

This is a list of its own (ADR-0161): **English and Hindi** today. The website, the emails and the policies don't have to be in that language.

1. Write the pack beside `backend/core/src/hirevion_core/interview_languages/hi.py`: the sentences, what is recognised (`hi_hearing.py`), how it is written and counted and its word table (`hi_meaning.py`), the voices, the hearing and what the prompts are told. Choose vendors that really support the language, and write down where they say so.
2. Add it to `PACKS` in `interview_languages/__init__.py`, to `INTERVIEW_LOCALES` in `locales.py`, to `InterviewLanguage` in `backend/api/src/hirevion_api/interviews/schemas.py`, and to the check constraint on the template's language (a migration).
3. Translate the rules and the consent notice (`interview_session/packs/<locale>.json`) and the desktop app (`ai-interviewer-desktop/src/i18n/<locale>.json`, with a line in `i18n.tsx`).
4. Add its name to `INTERVIEW_LANGUAGES` in `recruitment-platform/src/interviews/assigned-api.ts` and to `portal.interviews.language` in the web texts.
5. Run `pytest backend/core/tests/languages`. Add the same answers in the new language to `test_same_standard.py`.
6. Make the native speaker's sheet (`python -m hirevion_core.interview_languages.sheet <code> docs/languages/<name>-review.md`), have it checked, and measure a real model with `hv eval-interviews --live`.
