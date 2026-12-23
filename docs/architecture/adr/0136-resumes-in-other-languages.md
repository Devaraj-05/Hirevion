# ADR-0136: A resume in another language is read in English, with its own words beside it

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 105
- **Request:** the product owner, 2026-12-22: "first complete all the 68 partially implemented".
- **Adds to:** [ADR-0094](0094-resume-intelligence.md) (what is worked out from a resume), [ADR-0096](0096-hybrid-matching.md) (quotes checked against the resume), [ADR-0125](0125-one-search-over-all-candidates.md) (search), [ADR-0132](0132-a-thousand-resumes-for-one-job.md) (a resume read half-way).

## Context

- The parser, the rules and the evidence check compared words. A Hindi or German resume lost its headings, its dates and most of its quotes, so it scored low. Nobody was told why.
- Personal details in Indian digits, and birthdays written in words, weren't masked before the AI call.
- Some PDFs in Indian scripts hold letters in the order they are drawn. Their text isn't what the page shows.

## Decision

- **The language is told by our own code,** from the script and from everyday words, before any AI call. Sixteen are tested: English, Hindi, Marathi, Tamil, Telugu, Kannada, Malayalam, Bengali, Gujarati, Punjabi, French, German, Spanish, Portuguese, Italian and Dutch.
- **An English resume is read exactly as before,** with the same prompt.
- **Any other gets a prompt of its own** (`resume-parse-translated-v1`). Values are answered in English. Every item has the resume's own line and its translation.
- **The resume's own line is what is checked.** An item whose line isn't in the resume is dropped, in every language. The translation is checked too: a number the line doesn't have, or a line left untranslated, is marked "may be wrong".
- **Rules, passages, scoring and the evidence check read the English.** They are the same code for everyone. The resume's own words are put back beside each quote at the end.
- **The recruiter sees both:** the English quote, the resume's own words under it, and the language on the resume list, the ranking and the evaluation. Questions planned from the resume show both too.
- **A language we haven't tested is read the same way,** and the evaluation says so and asks the recruiter to read the resume. This includes a language in Latin letters that we can't name, such as Polish.
- **Personal details are masked in every language:** Indian digits, labelled phone numbers, Aadhaar numbers and birthdays. In a blind screening the name is hidden in both scripts.
- **A PDF whose letters are in the wrong order is read from its picture** by the OCR, which keeps the page's language.
- **Search finds a resume by its own words and by the English ones.**

## Checks

- One made-up resume says the same thing in all sixteen languages. The tests read each as a PDF through the whole pipeline. Score, category, months, strengths and eligibility must equal the English one's.
- These tests use a scripted AI that translates perfectly. They prove our code treats languages alike. They don't measure how well a real AI model translates.

## Consequences

- The score can be only as good as the translation. A native speaker should read some real evaluations per language before a customer relies on it.
- A translated parse is longer, so it costs more than an English one.
- Resumes parsed before this stay as they were until they are read again.
- A skill named in another language is matched by its English name.
- **Rejected:** translating the whole resume first and reading only that (the quotes would no longer be the resume's words, and nothing could be checked); a model per language; refusing languages we haven't tested.
