# ADR-0107: Fair and explained scores: silence never wins, too little gives no score, and people can check the AI

- **Status:** Accepted (C9); amends [ADR-0031](0031-evaluation-and-governance.md) (the arithmetic, the gate, calibration), [ADR-0033](0033-coding-answers-without-execution.md) (how code is reviewed and shown) and [ADR-0023](0023-reports-review-and-hiring-workflow.md) (the review queue and the candidate-visible report)
- **Date:** 2026-12-22
- **Sub-project:** C9 (the product audit of 2026-12-22: Q12, Q16, Q24, Q70, Q73, Q75, Q76, Q77 and Q83)

## Context

What the audit found about the scores:

- A question that got no answer was left out. Eight out of ten on one of four skills beat 8, 2, 2 and 2, so staying silent beat trying. Nothing said how little an overall score rested on.
- Coding was scored from 0 to 10 beside the overall score and never counted. The criteria's weights were hidden, so nobody could see where a result came from.
- The code reviewer gave scores first and reasons after. The gate had no code that looks right and isn't.
- An answer the live interview judged with its backup rules was marked, but nothing said it had been judged properly afterwards.
- Nobody knew whether the same interview scores the same twice, or whether people agree with the AI: reviewers' own scores were given after, or beside, the AI's.
- The communication score could reward an accent. Speech recognition gave a confidence that nothing used.

## Decision

New versions: `evaluation-v2` (the arithmetic), `dimensions-v2`, `evaluation-synthesis-v2` and `evaluation-coding-v3`. The old ones stay, and a pinned re-run of an old evaluation still gives its old result.

### Missing answers and coverage (Q70)

1. **A question put to the candidate and not answered counts 0** in its skill and shows as "not answered": its time ran out, it met silence, or the candidate asked to skip it. "I don't know" is an answer and is judged as one.
2. **It is excused, and not counted**, when the interview ended while it was open, after the last answer when a technical failure or illness ended the interview, when it was asked in the last 60 seconds, or when our side lost the words. A follow-up to a question that already counts 0 is not counted again. A silent follow-up to an answered question counts 0 at a follow-up's half weight.
3. **Silence isn't held against how a person communicates**, nor against the comparison of follow-ups with main answers.
4. **Coverage is stored**: the assessed share of the required skills' weight (of the planned skills' when none is required), the planned questions, what was answered, what wasn't and what was excused with why.
5. **There is no overall score** when nothing was answered (`too_few_answers`), under 0.6 of that weight was assessed (`low_coverage`), or a required skill never was (`required_skill_not_assessed`). `evaluations.withheld_reason` holds the reason and a database check keeps the number empty. The evaluation page and the reports also give what the assessed part alone would come to, always called provisional.
6. **Every reader treats it as "not enough to score"**: lists, the review queue, the analytics averages (which count such interviews apart), the reports and PDFs, Candidate 360, the public API, the ATS push and the `evaluation.completed` event. None of them gets the provisional figure as a score. A person may still give an overall score with a reason, and then there is one.

### Coding out of 100 (Q16), and its share (Q77)

- A criterion's points are its score / 10 x its weight, and the seven add up to a total out of 100, with one decimal at most. They are worked out in one place (`evaluation/points.py`) from the stored scores whenever they are shown, so older evaluations show them too. The answers' dimensions stay on 0 to 10.
- **Overall = (1 - w) x answers + w x coding total / 10**, with w the interview's pinned `coding.weight`, 0 to 50 percent (0 by default, which keeps the old result). The report shows both parts and the weight. With no coding question asked the weight does nothing. Coding asked and not submitted is 0; coding cut short by a failure isn't scored, and withholds the overall score if it was meant to count.

### The code reviewer shows its work (Q12)

- `evaluation-coding-v3` first says what the task requires, then follows at least two concrete inputs through the code step by step, one of them an edge case, then lists each defect with the exact line, and only then scores.
- Code checks what it can: a defect whose line isn't in the submission is dropped and flagged, fewer traces than asked are flagged, and **a proven defect that breaks ordinary inputs caps correctness at 4 of 10**, whatever the reviewer gave.
- The gate has 35 pairs of a correct and a subtly broken solution over the eight languages, each labelled with the defect. The correct one must score higher by at least 0.5 (`pair_accuracy`, 0.90) and the labelled defect must be found (`defect_recall`, 0.80), with traces in at least 0.95 of the reviews. The Python, JavaScript, TypeScript, SQL and Java pairs were run to confirm their labels; the C#, C++ and Go ones were checked by reading.

### The full model always decides (Q24)

- The evaluation judges every answer again with the strong model, including those the live interview judged with its backup rules; the evaluation lists those questions. There is no fallback in the evaluation: if the model is away the run fails, the interview waits, and the worker asks again after 30 minutes, then less often up to every 6 hours, for 7 days (`next_try_at` says when). A rough score is never stored as a final one.
- `hv eval-interviews --live` runs the same gate and always writes `docs/evals/<date>-interviews-live.md` with the models' names. A mock report and a live one can't replace each other, and each has its own baseline.

### Consistency (Q75)

`hv eval-consistency` scores the same 14 synthetic interviews N times (5 by default) and reports the spread per dimension and overall, and how often the verdict changes band. It fails above a mean overall spread of 0.5, a largest one of 1.0, a mean dimension spread of 1.0, or flips in more than 10 percent of the interviews.

### One score everywhere

- An interview's score is its own (`initial`) evaluation's, with a person's latest change over it. The lists, the queue and the analytics used the newest evaluation instead (ADR-0083), so after a repeat they could show another number than the evaluation page, the report and the public API. `standing_overalls` in `hiring/scores.py` is now the one rule for lists.
- A pinned re-run checks the evaluator. Its result is on the evaluation page and never becomes the score.

### Speech (Q76)

- An answer's confidence is its turns' recognition confidence weighted by their words. Under 0.80 the question is flagged `low_transcript_confidence`: the report says a person should listen, and the review queue counts such answers. The score isn't changed.
- `dimensions-v2` and the synthesis prompt judge the structure and clarity of the ideas and forbid accent, pronunciation, fluency, grammar slips and filler words. A rationale, note or finding that still mentions them is dropped in code and flagged.
- The gate says ten answers twice, once with hesitations and typical recognition errors; the two must score within 0.5 (`speech_fairness`, 0.90).

### People score blind (Q73)

- A **score sheet** is one person's scoring of one interview. They start it, or someone with `interviews.manage` asks them. Until they submit, that person can't see the AI's evaluation, anything made from it or anyone else's scores: routes answer 409 `scoring-open`, and lists, the queue and Candidate 360 leave the score out (`score_hidden`).
- Someone who has opened the AI's evaluation can't start one (`already-seen`). For that, opening the evaluation, the scores, the candidate-visible draft and Candidate 360 is now audited as `report.viewed`, as the reports were. Submitting settles the scores.
- `GET /evaluation/agreement` and `hv eval-agreement` compare people with each other and with the AI, from submitted sheets only: weighted kappa (target 0.6), Spearman, the mean difference (AI minus person), the mean gap and the share within a point, on the question's score and per dimension. They give counts and no figure below 10 interviews and 50 answers. The older calibration figures stay for scores given openly.

### What a candidate reads (Q83)

- The draft leaves out any finding with no verified quote or that mentions a score, an integrity signal or how the person speaks.
- The API gives, for each item, the current suggestion and warnings about the same things in the recruiter's own words (and a next step that belongs to an earlier hiring status), and a preview that is exactly what approving releases. Warnings never stop a release: a person decides.

## Consequences

- **Scores move.** An interview with unanswered questions scores lower than before, and some have no overall score. Stored evaluations aren't changed; only new ones use `evaluation-v2`.
- **The mock proves the pipeline, not the judgement.** The mock grader can't read code: it repeats the pairs' labels, and the reports say so. Whether the real model finds defects, repeats itself and ignores disfluencies is known only after the live runs of both commands, which need the owner's AI key. Until then the pair, recall and consistency figures say nothing about a model.
- **Agreement needs people.** With under 10 interviews scored blind by two people the report says only how many there are.
- **What blindness doesn't cover.** A list shows the overall score, and seeing a list isn't logged, so someone who starts their own sheet may have seen that number before; someone who is asked can't see it from that moment. Other people's notes and hiring recommendations stay visible to a scorer.
- **0.6, 0.80 and the other limits are first guesses** with a name each in the code. They should be looked at again once real interviews have been scored.

## Alternatives considered

- **Leaving unanswered questions out but lowering a separate "confidence".** Rejected: every list sorts by the score, so silence would still win.
- **Showing the provisional number with an asterisk.** Rejected: once it is in a list or an ATS the asterisk is gone.
- **Running the submitted code.** Out of scope here (ADR-0033); the traces and pairs make reading it more reliable, not equal to tests.
- **Hiding the evaluation from everybody until two people have scored.** Rejected: most interviews have one reviewer, and it would block the hiring decision.
