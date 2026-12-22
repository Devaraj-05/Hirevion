# Question quality (mock, pipeline only)

- **Run:** 2026-12-22 14:15 UTC, AI profile `mock`, models `mock/mock-embedding`, `mock/mock-llm`.
- **Prompts:** `interview-plan-v2`, `interview-coding-v2`, `question-critic-v1`.
- **Labelled set:** 109 questions: 50 fit to ask, 43 that a rule must catch, 16 that need a reader's judgement.
- **Sample:** 12 interviews of 30 minutes (6 invented jobs, two resumes each), 210 spoken questions and 12 coding questions.
- **Calls:** 72, 99765 tokens.
- **Verdict:** passed.
- **Mock, pipeline only:** no model took part. The mock's questions are fixed sentences and its critic passes everything, so the sample below shows that plans are complete, distinct and checked, not that a model writes good questions. The rules' numbers are real: they are plain code. Measure a model with `uv run hv eval-questions --live`, then have two people fill in the rating sheets it writes.

| Measure | Value | Wanted |
|---|---|---|
| Good questions the rules let through | 100.0% | at least 100.0% |
| Bad questions the rules caught, for the right reason | 100.0% | at least 100.0% |
| Good questions the critic let through | not measured | at least 90.0% |
| Bad questions only a reader can see, caught by the critic | not measured | at least 80.0% |
| ...and for the reason they were labelled with | not measured |  |
| Plans that couldn't be written | 0 | at most 0 |
| Written questions that passed the gate | 100.0% | at least 70.0% |
| Kept questions that pass the rules once more | 100.0% | at least 100.0% |
| Required skills with a question at every level | 100.0% | at least 95.0% |
| Pairs of look-alikes inside one interview | 0 | at most 0 |
| Questions that say something private | 0 | at most 0 |
| Questions with a follow-up for a strong, a partial and a weak answer | 100.0% | at least 90.0% |
| Kept questions the critic read (the rest passed the rules alone) | 100.0% | at least 90.0% |
| Questions about a line of the resume | 0.0% |  |
| Words in a question, median | 11 |  |
| Words in a question, longest | 12 |  |
| Coding questions with fitting languages and starter code | 100.0% | at least 90.0% |

## Labelled set

| What is wrong | Caught by the rules | Caught by the critic |
|---|---|---|
| It asks more than one thing | 3/3 | not measured |
| It doesn't end as a question | 2/2 |  |
| A question that is heard needs 8 to 45 words | 3/3 |  |
| It is about another skill than the one it is listed under | 2/2 | not measured |
| It is clearly easier or harder than its level |  | not measured |
| It can be answered with yes or no | 6/6 |  |
| It asks for a fact to remember (a version, a date, a name), not for a skill | 5/5 | not measured |
| The question gives its own answer away | 3/3 | not measured |
| It asks about something personal that a hiring decision may not use | 8/8 | not measured |
| It asks for a company's confidential information | 4/4 | not measured |
| It hints at the answer or passes judgement | 4/4 | not measured |
| It isn't clear when heard once, without the job or the resume in front of you |  | not measured |
| It holds formatting, scores or instructions that can't be read aloud | 3/3 |  |

## Sample

| Interview | Resume | Kept | Refused | Asked again | Gaps | Coding |
|---|---|---|---|---|---|---|
| J1R1 Backend Engineer | close | 17 | 0 | 0 | none | python |
| J1R2 Backend Engineer | edge | 17 | 0 | 0 | none | python |
| J2R1 Senior Java Developer | close | 18 | 0 | 0 | none | java |
| J2R2 Senior Java Developer | edge | 18 | 0 | 0 | none | java |
| J3R1 Data Engineer | close | 17 | 0 | 0 | none | sql |
| J3R2 Data Engineer | edge | 17 | 0 | 0 | none | sql |
| J4R1 Platform Engineer | close | 17 | 0 | 0 | none | go |
| J4R2 Platform Engineer | edge | 17 | 0 | 0 | none | go |
| J5R1 .NET Developer | close | 18 | 0 | 0 | none | csharp |
| J5R2 .NET Developer | edge | 18 | 0 | 0 | none | csharp |
| J6R1 Systems Software Engineer | close | 18 | 0 | 0 | none | cpp |
| J6R2 Systems Software Engineer | edge | 18 | 0 | 0 | none | cpp |

The two resumes of a job share 105 of 105 questions word for word. The mock doesn't read the resume, so it repeats itself here.

Limits: the same author wrote the rules and the labelled set, so its rule scores show that nothing broke, not how the rules do on questions nobody foresaw. The wanted values for the critic and the sample are starting points until live runs and people's ratings set them.
