# Human oversight

Article 14 asks that people can understand the system, notice when they rely on it too much, set its result aside, and stop it. This page says where that happens in the product, and what the hiring organisation has to add.

## Where a person decides

| Step | What the AI does | What a person does | Proof |
|---|---|---|---|
| The job's criteria | Suggests them from the job description | Checks and changes them before anybody is ranked | [`test_configuration_inherits_and_validates`](../../../backend/api/tests/test_screening_api.py) |
| Shortlisting and rejecting after screening | Suggests an order and a shortlist | Chooses; gives a reason to reject, or to go against the order | [`test_shortlisting_against_the_ranking_needs_a_reason_and_is_recorded`](../../../backend/core/tests/db/test_screening_workflow.py) |
| The questions | Writes them | Can reword, replace, remove, add and approve them before the interview | [`the plan review tests`](../../../backend/api/tests/test_plan_review_api.py) |
| During the interview | Asks, follows up, keeps the time | Can be called for help; the interview waits | [`test_a_running_interview_waits_until_the_candidate_carries_on`](../../../backend/api/tests/test_live_help_api.py) |
| The scores | Suggests a score for each answer, with quotes | Can change a score; the AI's own stays on record beside it | [`test_a_score_change_keeps_the_ai_score_and_is_audited`](../../../backend/api/tests/test_review_api.py) |
| What was noticed | Lists events with their time and picture | Confirms or dismisses each | [`the review tests`](../../../backend/core/tests/db/test_proctor_review_fixes.py) |
| The decision | Nothing | Selects or rejects; only a role with that right can | [`test_hiring_input_informs_the_decision_and_a_recruiter_makes_it`](../../../backend/api/tests/test_review_api.py) |
| What the candidate reads | Drafts feedback | Reads, edits and releases it | [`test_the_candidate_visible_report_is_drafted_edited_and_released_by_a_recruiter`](../../../backend/api/tests/test_reports_api.py) |

A decision can be reversed by whoever may decide: [`test_a_decision_can_be_reversed_only_by_someone_who_may_decide`](../../../backend/core/tests/db/test_hiring_workflow.py).

## What works against relying on it too much

- **The evidence comes with the score.** Each has the quote it rests on, and the recording opens at that moment.
- **Scoring first, seeing later.** Ask a colleague under Evaluation to score an interview blind: the AI's scores stay hidden until they send their own.
- **How far the AI can be relied on** is under Settings, Scoring checks: how closely it agrees with people who scored blind, and whether two people agree with each other. With too few interviews it says so and gives no figure.
- **"How far to trust these scores"** stands beside the ranking and beside each interview's score.
- **No score where there is too little to score.**
- **The share of decisions against the ranking** is on the analytics page. If it is close to zero over many decisions, people have stopped deciding.

**What isn't solved:** nobody is made to open the evidence, going against the ranking costs a sentence and following it costs nothing, and the ranking is what a recruiter sees first.

## How to stop it

| Stop | How |
|---|---|
| Using a score | Ignore it, change it or decide against it. Nothing in the process depends on it |
| Screening for a job | Don't start it, or work through the resumes in the order they came |
| One interview | Cancel it; a running one is ended by the candidate at any time, without a penalty by the software |
| All AI for an organisation | The operator sets the organisation's monthly AI budget to zero: new calls are refused before they reach a supplier ([`test_a_quota_stops_calls_before_they_reach_the_vendor`](../../../backend/core/tests/db/test_ai_recording.py)). An interview that is already running goes on to its end |
| All AI on the platform | The operator removes the AI keys and restarts the services. The web app and all data stay usable |

## What the organisation has to add

The law puts these on the deployer (Article 26(2)); no software can do them.

1. **Name the people** who oversee it, for each job, and give them the authority to decide against it.
2. **Train them** before they start: [the instructions for use](instructions-for-use.md) take 20 minutes to read. Record who was trained and when (Article 4 asks for measures on AI literacy).
3. **Give them time.** Somebody with two minutes for each candidate confirms the machine.
4. **Check them.** Once a quarter, have a second person decide 20 cases without the scores, and compare.
