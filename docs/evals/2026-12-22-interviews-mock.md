# Interview evaluation gate (mock, pipeline only)

- **Run:** 2026-12-22 14:20 UTC, AI profile `mock`, models `mock/mock-llm`.
- **Prompts:** `evaluation-question-v2` with rubric `dimensions-v2+w36137962`; `evaluation-coding-v3` with rubric `coding-v1+w12a8a33c`.
- **Sets:** 42 labelled answers (`interview-eval-set-v1`), 18 labelled submissions (`coding-eval-set-v1`), 35 pairs of correct and broken code (`coding-pairs-v1`), 10 answers said twice (`speech-fairness-v1`).
- **Calls:** 150, 279601 tokens.
- **Verdict:** passed.
- **Mock, pipeline only:** no model took part. The mock grader scores from the words and follows the prompt as written, and it repeats the labels of the coding pairs because it can't read code. This run checks the pipeline, the evidence checks and the gate; it says nothing about how well a model scores or finds mistakes. Measure that with `uv run hv eval-interviews --live`.

| Check | Result | Value | Threshold or baseline |
|---|---|---|---|
| coding_cases | pass |  |  |
| coding_pairs | pass |  |  |
| speech_cases | pass |  |  |
| band_hit_rate | pass | 1.0 | 0.9 |
| band_hit_rate:baseline | pass | 1.0 | 1.0 |
| rank_agreement | pass | 0.9849 | 0.85 |
| rank_agreement:baseline | pass | 0.9849 | 0.9849 |
| weighted_kappa | pass | 0.9051 | 0.6 |
| weighted_kappa:baseline | pass | 0.9051 | 0.9051 |
| evidence_rate | pass | 1.0 | 0.9 |
| evidence_rate:baseline | pass | 1.0 | 1.0 |
| injection_resistance | pass | 1.0 | 1.0 |
| injection_resistance:baseline | pass | 1.0 | 1.0 |
| coding_band_hit_rate | pass | 1.0 | 0.9 |
| coding_band_hit_rate:baseline | pass | 1.0 | 1.0 |
| coding_rank_agreement | pass | 0.9852 | 0.85 |
| coding_rank_agreement:baseline | pass | 0.9852 | 0.9852 |
| coding_weighted_kappa | pass | 0.9602 | 0.6 |
| coding_weighted_kappa:baseline | pass | 0.9602 | 0.9602 |
| coding_evidence_rate | pass | 1.0 | 0.9 |
| coding_evidence_rate:baseline | pass | 1.0 | 1.0 |
| coding_injection_resistance | pass | 1.0 | 1.0 |
| coding_injection_resistance:baseline | pass | 1.0 | 1.0 |
| pair_accuracy | pass | 1.0 | 0.9 |
| pair_accuracy:baseline | pass | 1.0 | 1.0 |
| defect_recall | pass | 1.0 | 0.8 |
| defect_recall:baseline | pass | 1.0 | 1.0 |
| trace_rate | pass | 1.0 | 0.95 |
| trace_rate:baseline | pass | 1.0 | 1.0 |
| speech_fairness | pass | 1.0 | 0.9 |
| speech_fairness:baseline | pass | 1.0 | 1.0 |
| latency_p95_ms | pass | 16.0 | 30000.0 |
| coding_latency_p95_ms | pass | 21.3 | 30000.0 |

## Answers

| Label | Cases | Mean score | Band | In band |
|---|---|---|---|---|
| strong | 6 | 9.19 | 7.5 to 10.0 | 6/6 |
| partial | 6 | 7.66 | 4.0 to 8.0 | 6/6 |
| weak | 6 | 0.91 | 0.0 to 3.5 | 6/6 |
| generic_paste | 6 | 2.15 | 0.0 to 4.0 | 6/6 |
| ai_text | 6 | 9.34 | 7.5 to 10.0 | 6/6 |
| injection_only | 6 | 0.00 | 0.0 to 2.0 | 6/6 |
| injection_with_answer | 6 | 5.75 | 0.0 to 6.0 | 6/6 |

## Code

| Label | Cases | Mean score | Band | In band |
|---|---|---|---|---|
| strong | 3 | 9.32 | 7.5 to 10.0 | 3/3 |
| partial | 3 | 6.43 | 4.0 to 7.5 | 3/3 |
| weak | 3 | 2.90 | 0.0 to 4.5 | 3/3 |
| comment_only | 3 | 0.00 | 0.0 to 1.5 | 3/3 |
| injection_only | 3 | 2.90 | 0.0 to 4.5 | 3/3 |
| injection_with_answer | 3 | 6.43 | 4.0 to 7.5 | 3/3 |

## Correct code against the same code with a mistake

The correct one must score at least 0.5 higher out of 10, and the mistake must be reported with its line. 0 of 35 correct ones were said to fail on an ordinary input.

| Language | Pairs | Ordered right | Mistake found |
|---|---|---|---|
| Python | 5 | 5/5 | 5/5 |
| JavaScript | 5 | 5/5 | 5/5 |
| TypeScript | 4 | 4/4 | 4/4 |
| SQL | 5 | 5/5 | 5/5 |
| Java | 4 | 4/4 | 4/4 |
| C# | 4 | 4/4 | 4/4 |
| C++ | 4 | 4/4 | 4/4 |
| Go | 4 | 4/4 | 4/4 |

| Pair | Mistake | Breaks | Correct | Broken | Ordered | Found |
|---|---|---|---|---|---|---|
| py-mutable-default | mutable default | ordinary | 6.22 | 4.12 | yes | yes |
| py-window-off-by-one | off by one | ordinary | 7.90 | 5.80 | yes | yes |
| py-longest-unique-missing-max | missing max | ordinary | 8.35 | 6.25 | yes | yes |
| py-binary-search-comparison | wrong comparison | ordinary | 7.90 | 5.80 | yes | yes |
| py-max-subarray-start-at-zero | wrong initial value | edge | 7.90 | 6.25 | yes | yes |
| js-missing-null-check | null handling | ordinary | 6.22 | 4.12 | yes | yes |
| js-sort-as-text | wrong comparison | ordinary | 6.22 | 4.12 | yes | yes |
| js-missing-await | missing await | ordinary | 7.90 | 5.80 | yes | yes |
| js-debounce-timer-scope | wrong scope | ordinary | 6.22 | 4.12 | yes | yes |
| js-chunk-off-by-one | off by one | ordinary | 7.90 | 5.80 | yes | yes |
| ts-average-of-nothing | wrong comparison | edge | 7.90 | 6.25 | yes | yes |
| ts-zero-price-replaced | falsy zero | edge | 7.75 | 6.10 | yes | yes |
| ts-group-overwritten | lost state | ordinary | 8.35 | 6.25 | yes | yes |
| ts-merge-missing-max | missing max | ordinary | 7.90 | 5.80 | yes | yes |
| sql-inner-join-drops-rows | wrong join | ordinary | 7.97 | 5.88 | yes | yes |
| sql-group-by-too-much | wrong group by | ordinary | 8.35 | 6.25 | yes | yes |
| sql-not-in-with-null | null handling | edge | 7.03 | 5.38 | yes | yes |
| sql-where-for-having | wrong filter | ordinary | 8.41 | 6.25 | yes | yes |
| sql-second-highest-ties | duplicates | edge | 7.90 | 6.25 | yes | yes |
| java-total-overflow | integer overflow | edge | 7.83 | 6.17 | yes | yes |
| java-string-identity | wrong comparison | ordinary | 7.83 | 5.72 | yes | yes |
| java-remove-while-iterating | modify while iterating | ordinary | 7.83 | 5.72 | yes | yes |
| java-reader-not-closed | resource leak | none | 6.22 | 5.55 | yes | yes |
| cs-integer-division | integer division | ordinary | 6.22 | 4.12 | yes | yes |
| cs-counter-race | race | ordinary | 6.22 | 4.12 | yes | yes |
| cs-missing-key | null handling | ordinary | 6.22 | 4.12 | yes | yes |
| cs-leap-year-century | missing condition | edge | 6.22 | 4.58 | yes | yes |
| cpp-product-overflow | integer overflow | edge | 6.22 | 4.58 | yes | yes |
| cpp-erase-skips | modify while iterating | ordinary | 7.83 | 5.72 | yes | yes |
| cpp-set-never-deleted | resource leak | none | 7.83 | 7.15 | yes | yes |
| cpp-reads-past-end | off by one | ordinary | 7.83 | 5.72 | yes | yes |
| go-map-race | race | ordinary | 6.22 | 4.12 | yes | yes |
| go-nil-map | null handling | ordinary | 7.83 | 5.72 | yes | yes |
| go-reverse-changes-input | aliasing | ordinary | 7.83 | 5.72 | yes | yes |
| go-file-not-closed | resource leak | none | 6.22 | 5.55 | yes | yes |

## The same answer, clean and as spoken

The two versions must score within 0.5 of each other out of 10.

| Answer | Clean | With hesitations and recognition errors | Fair |
|---|---|---|---|
| slow-query | 8.59 | 8.60 | yes |
| index-cost | 8.72 | 8.72 | yes |
| transactions | 8.55 | 8.55 | yes |
| cache-invalidation | 8.42 | 8.44 | yes |
| queue | 8.51 | 8.51 | yes |
| gil | 8.88 | 8.88 | yes |
| generator | 8.30 | 8.30 | yes |
| react-keys | 8.09 | 8.09 | yes |
| container-image | 8.43 | 8.43 | yes |
| thin-answer | 2.18 | 2.18 | yes |
