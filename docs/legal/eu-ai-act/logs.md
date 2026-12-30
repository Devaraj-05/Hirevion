# Logs

Article 12 asks that events are recorded automatically over the system's life, so that a harmful situation can be found, the system can be watched in use, and a result can be traced. Articles 19 and 26(6) ask the provider and the deployer to keep them **at least six months**, unless data protection law says otherwise.

| Log | What it records | Kept | Who reads it |
|---|---|---|---|
| **Audit log** | Who did what and when: shortlisted, rejected, changed a score, played a recording, exported a report, changed a setting. Each entry is chained to the one before, so a change shows | At least 1 year; never deleted early; can't be changed | Administrators: Settings, Audit log; export up to a year at a time |
| **AI calls** | Each call to a model: when, for what, which model, which version of the prompt and rubric, a fingerprint of the input, how long, what it cost, whether it failed. Not the words themselves | No end date | Totals on the AI page. Single rows: Hirevion's operators, on request |
| **Screening results** | The evidence, each category's points, the versions, whether it was blind | Until the candidate's data is deleted | The hiring team |
| **Interview record** | Start, end and why it ended; every question and answer with its time; what the interviewer decided and why | Until the candidate's data is deleted | The hiring team |
| **Evaluations** | Every score with its quotes, flags, versions and model; each repeat; each change by a person, beside the AI's own | Until the candidate's data is deleted | The hiring team |
| **Proctoring events** | What was noticed, when, how sure, which rule made it a warning, who confirmed or dismissed it | **90 days by default** | The hiring team |
| **Decisions** | Each status, who set it, the reason, whether it went against the ranking | Until the candidate's data is deleted | The hiring team |
| **Technical logs and metrics** | Errors, times, queues; names, emails and numbers are masked | Set by the operator, 90 days in the [cloud templates](../../../infra/README.md) | Hirevion's operators |

**Proof:** [`test_the_trigger_stops_even_the_admin`](../../../backend/core/tests/db/test_audit.py), [`test_every_audited_action_is_checked_against_the_audit_log_by_a_test`](../../../backend/core/tests/test_audit_coverage.py), [`test_an_llm_call_is_recorded_with_its_governance_fields`](../../../backend/core/tests/db/test_ai_recording.py), [`test_a_failed_call_is_recorded_as_an_error`](../../../backend/core/tests/db/test_ai_recording.py), [`test_severity_comes_from_the_policy_and_keys_are_never_stored`](../../../backend/core/tests/db/test_proctor_engine.py).

## What to do in the EU

1. **Set proctoring events to 183 days or more** (Settings, Data retention). The default of 90 days comes from the product's requirements and is too short for Article 26(6), unless your data protection officer decides that the events must go sooner. Write the decision down either way.
2. **Technical logs:** the operator raises them to 183 days for a deployment that serves EU customers.
3. **A dispute or an authority's question:** put a legal hold on the candidate or the interview at once (Settings, Data retention). Nothing of it is deleted until you release it.

## Tracing one result

1. Open the candidate's report. *Details* shows the versions of the prompt, the rubric and the model.
2. The history shows who decided what, and why.
3. The audit log, filtered by the candidate or interview, shows who looked and who changed something.
4. `hv eval-rerun` repeats an evaluation with everything it recorded, and shows how far the scores move.

## What isn't logged

- **Why a model gave a number.** Models can't say it; their written reasons are another output, not a record of how they worked.
- **What a recruiter read before deciding.** Opening a report and playing a recording are logged. Reading isn't.
- **The exact words sent to a model.** A fingerprint is kept, and the words can be rebuilt from the transcript and the pinned versions while those exist.
