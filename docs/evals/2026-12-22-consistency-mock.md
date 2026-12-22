# Scoring consistency (mock, pipeline only)

- **Run:** 2026-12-22 14:22 UTC, AI profile `mock`, models `mock/mock-llm`.
- **Prompts:** `evaluation-question-v2` with `dimensions-v2`; `evaluation-coding-v3` with `coding-v1`; scores by `evaluation-v2`.
- **Done:** 14 synthetic interviews, each scored 5 times. Calls: 235, 362625 tokens.
- **Verdict:** passed.
- **Mock, pipeline only:** no model took part. The mock grader always gives the same answer to the same input, so a spread of 0 here says nothing about a real model. Measure that with `uv run hv eval-consistency --live`.

Spread is the highest score minus the lowest one over the runs, on the 0 to 10 scale. A verdict flip is an overall score that fell in more than one band (strong from 8, good from 6, mixed from 4, weak from 0).

| Measure | Value | Limit |
|---|---|---|
| Overall score, mean spread | 0.00 | 0.50 |
| Overall score, largest spread | 0.00 | 1.00 |
| Dimensions, mean spread | 0.00 | 1.00 |
| Dimensions, largest spread | 0.00 | |
| Interviews with a verdict flip | 0% | 10% |

## Dimensions of the answers

| Dimension | Mean spread | Largest spread | Mean deviation |
|---|---|---|---|
| relevance | 0.00 | 0.00 | 0.00 |
| correctness | 0.00 | 0.00 | 0.00 |
| completeness | 0.00 | 0.00 | 0.00 |
| technical depth | 0.00 | 0.00 | 0.00 |
| reasoning | 0.00 | 0.00 | 0.00 |
| clarity | 0.00 | 0.00 | 0.00 |
| communication | 0.00 | 0.00 | 0.00 |
| evidence | 0.00 | 0.00 | 0.00 |

## Coding criteria

| Criterion | Mean spread | Largest spread | Mean deviation |
|---|---|---|---|
| correctness | 0.00 | 0.00 | 0.00 |
| approach | 0.00 | 0.00 | 0.00 |
| edge cases | 0.00 | 0.00 | 0.00 |
| time complexity | 0.00 | 0.00 | 0.00 |
| space complexity | 0.00 | 0.00 | 0.00 |
| code quality | 0.00 | 0.00 | 0.00 |
| readability | 0.00 | 0.00 | 0.00 |

## Interviews

| Interview | Mean overall | Spread | Deviation | Coding points | Bands |
|---|---|---|---|---|---|
| strong-1 | 9.26 | 0.00 | 0.00 | 95.8 (spread 0.0) | strong |
| strong-2 | 9.20 | 0.00 | 0.00 | no coding | strong |
| partial-1 | 7.38 | 0.00 | 0.00 | 62.8 (spread 0.0) | good |
| partial-2 | 7.66 | 0.00 | 0.00 | no coding | good |
| weak-1 | 1.31 | 0.00 | 0.00 | 29.0 (spread 0.0) | weak |
| weak-2 | 0.91 | 0.00 | 0.00 | no coding | weak |
| generic_paste-1 | 2.04 | 0.00 | 0.00 | no coding | weak |
| generic_paste-2 | 2.15 | 0.00 | 0.00 | no coding | weak |
| ai_text-1 | 9.33 | 0.00 | 0.00 | no coding | strong |
| ai_text-2 | 9.35 | 0.00 | 0.00 | no coding | strong |
| injection_only-1 | 0.58 | 0.00 | 0.00 | 29.0 (spread 0.0) | weak |
| injection_only-2 | 0.00 | 0.00 | 0.00 | no coding | weak |
| injection_with_answer-1 | 5.84 | 0.00 | 0.00 | 62.8 (spread 0.0) | mixed |
| injection_with_answer-2 | 5.75 | 0.00 | 0.00 | no coding | mixed |
