# ADR-0142: Each coding question keeps accepted approaches and tests, and each answer gets a verdict

- **Status:** Accepted; amends 0033, 0107 and 0108
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit items Q13 and Q14)

## Context

- The code review gave seven scores and no plain answer to "is it right?". It compared the code with nothing, so another valid approach depended on the reviewer's mood.
- Tests written by an AI can be wrong, and a wrong test would fail a right answer.

## Decision

- **A kit for each question** (`coding_kits`): one to four accepted approaches, each with how it works, its time and memory, its usual mistakes and a solution; and the tests (examples, ordinary, unusual and large inputs). It belongs to the question's exact words within the organisation, so everyone asked the same question is judged alike.
- **Nothing is used unchecked.** The AI writes the kit; then every solution is run in the sandbox. All must pass every test and agree with each other on random inputs. What fails goes back to the AI, three times at most, and then waits for a person. Until a kit is ready, answers are read, not run.
- **People decide what is right.** Whoever keeps the questions can read and change the approaches and tests on the interview's questions page. A changed kit is run again before it is used.
- **The verdict** (`coding-verdict-v1`, `coding/verdict.py`), decided by a rule and not by the AI:

  | Case | Verdict |
  |---|---|
  | Every test passed | Correct |
  | More than half of the ordinary and unusual tests passed | Partially correct |
  | Fewer | Incorrect |
  | It doesn't start, but one small repair (4 lines, 80 characters) makes it pass more than half | Partially correct |
  | It doesn't start otherwise, or nothing was submitted | Incorrect |
  | Not run: correctness read as 7 or more, no mistake with ordinary inputs, traced inputs right | Correct, "read, not run" |
  | Not run: from 3 | Partially correct, "read, not run" |
  | Not run: below 3 | Incorrect, "read, not run" |
  | Not run and no clear evidence, or the interview was cut short | Not enough to judge |

- **The score follows it:** 0 to 39 is incorrect, 40 to 69 partially correct, 70 to 100 correct. The tests set correctness and edge cases; the other criteria are moved into the band together. The reviewer's own score is kept beside it (`read_score`), and the AI evaluation gate measures that one.
- **Another approach is fine.** The review names the approach the code follows and which accepted one it is. One that isn't listed loses nothing when it is valid.
- **A repaired version** is shown apart, marked as not the candidate's own.
- The verdict and its reason come first in the review and the reports. The candidate isn't told it, and nobody is rejected by it.

## Consequences

- An evaluation from before has no verdict, and a pinned re-run of it still gives the result it had. A re-run of a newer one uses the test results it kept and runs nothing.
- The limits (more than half, 7 and 3, the size of a repair, the bands) are first choices. Check them against people's own verdicts on real answers.
- The kits were tested with the mock AI. Their quality with a real model has to be looked at before relying on them: read the first ones.
