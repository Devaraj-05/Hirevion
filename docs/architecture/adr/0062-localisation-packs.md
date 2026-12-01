# ADR-0062: Localisation packs

- **Status:** Accepted
- **Date:** 2026-12-01
- **Sub-project:** D5-4d (SP-22: administration and governance)
- **Request:** the product owner, 2026-11-26: "implement D5".

## Context

- **What PRD §102 asks:** externalise UI strings, email templates, interview instructions and policy text. English comes first, other languages later.
- **What master plan §6.18 asks:** localisation packs, starting with en-IN and en-US.
- **What exists:**
  - The recruiter app, the portal and the desktop app had per-language message files.
  - Emails had per-language template folders.
  - **The gaps:**
    - the phone camera page's text was written in its code;
    - the interview instructions and the consent notice were Python constants;
    - the policies existed in one language only;
    - three modules each kept their own list of languages.

## Decision

- **One list of languages:** `hirevion_core.locales` (`LOCALES`, `DEFAULT_LOCALE`, `resolve_locale`). Users, organisations and emails read it.
- **The phone page's text** moves to `third-eye/src/i18n/<locale>.json`, with a small `t()` for lookups and `{name}` placeholders (no new dependency). The language is chosen from the phone's own languages, falling back to en-IN.
- **The interview instructions and the consent notice** move to `interview_session/packs/<locale>.json`, chosen by the interview's language. An organisation's own instructions still replace the pack's. `NOTICE_VERSION` still names the notice's meaning across languages.
- **Policies:** `docs/policies/<locale>/<key>.md` overrides the shared `docs/policies/<key>.md` for that language. Only shipped languages are read. The portal's notices page asks in the reader's language (`/portal/notices?locale=`).
- **A completeness test** (`test_locale_packs.py`) checks, for every shipped language:
  - each UI pack (web, desktop, phone) has the same keys as en-IN;
  - every email exists in subject, text and HTML;
  - the instructions and notice packs match, and cover every consent purpose;
  - the web app ships the same languages;
  - policy folders are shipped languages with known policy names.
- **The guide** is `docs/localisation.md`: where each pack lives and how to add a language.

## Consequences

- Adding a language is a translation task: copy the packs and translate them, and the test says what's missing.
- **en-IN and en-US are the same English** today. Separate packs exist so either can change without touching code.
- **The AI interviewer's spoken phrasing and prompts stay English.** Another language there needs translated prompts and an evaluation run first (ADR-0034).
- **Server-written details** on the platform's health page stay English (ADR-0061).
