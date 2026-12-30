# ADR-0145: The EU AI Act file, tied to the code by tests

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** Audit completion (Q150)

## Context

- **The class:** software that filters applications and evaluates candidates is high-risk under Regulation (EU) 2024/1689, Annex III, point 4(a).
- **The date:** Regulation (EU) 2026/1744 moved the duties for such systems to 2 December 2027. It has been in force since 27 July 2026, so the date is final. The prohibition of inferring emotions at work has applied since February 2025.
- **What was there:** human decisions, logs, explanations and versions, described in many places. No risk file, no bias review, and nothing that would notice if a document stopped being true.

## Decision

- **One folder, `docs/legal/eu-ai-act/`,** written for a compliance officer and a customer: the class and duties, a risk register, the technical documentation in the order of Annex IV, human oversight, instructions for use, logs, the bias examination, monitoring and incidents. It says what isn't measured in the same tables as what is, and claims no conformity.
- **Tests hold it to the code** (`tools/devcli/tests/test_eu_ai_act.py`):
  - every link leads somewhere, and a link named after a test leads to the file that has it;
  - every risk has controls, a proof and a remainder;
  - every model file that sees or hears a candidate, every camera and sound event and every scoring dimension is described.
- **No emotions, by test.** The same file fails when code or a prompt speaks of emotions or character outside a short list with reasons, and when any part of a face's expression is read. Only the ten values for the eyes' direction and lids are.
- **Bias can be examined from a file, `hv bias-check`,** without keeping a protected fact in the product:
  - a CSV without identifying columns, prepared from voluntary answers, is read and not stored;
  - selection rates with the impact ratio and Fisher's exact test, and score gaps inside each job;
  - under 5 people nothing is shown, under 30 nothing is concluded.
- **Two notices that were missing:** "How far to trust these scores" beside the ranking and the interview's score (Articles 13 and 14(4)(b)), and "How AI is used" on the candidate portal's public page (Article 26(11)).

## Alternatives

- **Collecting protected facts beside the hiring data:** refused. [ADR-0143](0143-protected-details-kept-apart.md) later added a way that avoids this: voluntary, sealed, in a schema of their own, and shown only as group figures. The file remains for looking inside one job, and for organisations that leave the other way off.
- **A document made by a template tool:** it would be complete and unconnected to the code.

## Consequences

- **Harder:** a new model, event or dimension needs a line in the file, or the tests fail.
- **The words can't prove the absence of a judgement.** A new use of face or voice still needs a person who asks whether it infers an emotion.
- **Open,** each in the file's list: accuracy with a real model, the bias examination itself, proctoring events kept 90 days where the Act asks for six months, contracts, the quality management system, the conformity assessment and the marking of the synthetic voice.
