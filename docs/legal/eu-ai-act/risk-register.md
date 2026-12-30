# Risk register

Article 9 asks for the risks to health, safety and fundamental rights, when the system is used as intended and when it is misused in ways one can foresee, each with a measure and a test. This register is reviewed every six months, after every serious incident, and whenever a prompt, a model, a scoring rule or something the product notices about a candidate changes. **Last review:** 2026-12-23.

**The rating** is how likely the harm is, times how bad it would be, before and after the controls: low, medium or high. It is an estimate by the people who built it. No figures from real use exist yet, so "after" says what the tests support and not what was observed.

| | Risk | Before | After |
|---|---|---|---|
| R1 | A good candidate is ranked too low because the resume was misread | High | Medium |
| R2 | The AI invents what a score rests on | High | Low |
| R3 | A candidate is ranked lower for who they are | High | Medium, not measured |
| R4 | A candidate scores lower for an accent or a way of speaking | High | Medium, not measured |
| R5 | The interviewer asks something personal or unlawful | High | Low |
| R6 | People follow the AI without thinking | High | Medium |
| R7 | Somebody is rejected by a machine | High | Low |
| R8 | The product judges emotions | High | Low |
| R9 | An honest candidate is suspected of cheating | High | Medium |
| R10 | A candidate with a disability can't take part on equal terms | High | Medium |
| R11 | A resume or an answer manipulates the AI | Medium | Low |
| R12 | The same answer gets another score another day | Medium | Medium, not measured |
| R13 | A verdict rests on too little | Medium | Low |
| R14 | A technical fault costs somebody the job | High | Low |
| R15 | A candidate doesn't know that AI is used, or can't object | Medium | Low |
| R16 | Personal data reaches somebody it shouldn't | High | Low |
| R17 | Nobody can reconstruct what happened | Medium | Low |
| R18 | A group is treated worse for months and nobody sees it | High | Medium |

## The risks

### R1. A good candidate is ranked too low because the resume was misread

- **Harm:** no invitation, and no reason the candidate would ever hear.
- **Controls:** each fact taken from a resume needs its line in the resume; what wasn't found counts as unknown and goes to a person, never as failed; a resume that can't be read is listed for a person; a recruiter can correct what was read, which ranks the candidate again.
- **Proof:** [`test_an_unread_resume_is_never_a_failure`](../../../backend/core/tests/test_eligibility.py), [`test_an_application_whose_screening_gave_up_goes_to_a_person_and_does_not_block_ranking`](../../../backend/core/tests/db/test_screening_review.py), [`test_a_recruiter_verifies_a_requirement_and_the_overall_follows`](../../../backend/core/tests/db/test_screening_engine.py).
- **What is left:** how often a real model misreads a real resume is not known. The parsing evaluation is [still waiting for its first live run](../../evals/2026-10-resume-parse.md).

### R2. The AI invents what a score rests on

- **Harm:** a decision for reasons that aren't true.
- **Controls:** every quote is looked up in the transcript or the resume; one that isn't there is dropped, and a score left with none is capped at 5 of 10 and flagged.
- **Proof:** [`test_what_is_not_in_the_transcript_is_dropped`](../../../backend/core/tests/evaluation/test_evidence.py), [`test_quotes_that_are_not_in_the_transcript_cap_the_score_and_flag_it`](../../../backend/core/tests/evaluation/test_question_evaluator.py), [`test_a_strength_without_a_verified_quote_is_dropped_and_a_gap_is_flagged`](../../../backend/core/tests/evaluation/test_aggregate.py).
- **What is left:** a true quote can be judged wrongly. Only a person who reads it sees that.

### R3. A candidate is ranked lower for who they are

- **Harm:** discrimination by sex, age, religion, caste, origin, disability or family.
- **Controls:** the AI reads resumes with the name, contact details, photo, date of birth and lines about the person removed; its remarks are checked for such topics; the score is arithmetic over evidence for the job's own criteria; nationality is never read as a right to work.
- **Proof:** [`test_the_ai_reads_blind_passages`](../../../backend/core/tests/db/test_screening_engine.py), [`test_these_ways_of_saying_who_someone_is_are_not_shown`](../../../backend/core/tests/test_screening_blind_review.py), [`test_comments_about_who_someone_is_are_caught`](../../../backend/core/tests/test_screening_blind_review.py), [`test_nationality_or_citizenship_is_never_read_as_a_right_to_work`](../../../backend/core/tests/test_eligibility.py).
- **What is left:** a college, a career break or the wording of a resume can stand in for what was removed. An organisation can switch blind screening off (it is recorded, and each result says so). **Nobody has examined real results for bias**: [the plan](bias-examination.md).

### R4. A candidate scores lower for an accent or a way of speaking

- **Harm:** discrimination by origin, language or a speech impairment.
- **Controls:** only the words are scored; the scoring rules forbid judging accent, fluency or grammar, and a reason that does is dropped and flagged; an answer the recogniser wasn't sure of is marked for a person to listen to.
- **Proof:** [`test_a_rationale_about_an_accent_is_dropped_and_flagged`](../../../backend/core/tests/evaluation/test_speech.py), [`test_an_answer_heard_badly_is_flagged_and_its_score_is_unchanged`](../../../backend/core/tests/evaluation/test_speech.py), [`test_the_same_content_with_stumbles_and_recognition_errors_scores_alike`](../../../backend/core/tests/evaluation/test_harness.py).
- **What is left:** speech recognition works less well for some accents, and by how much isn't measured. The third test ran with a stand-in for the model.

### R5. The interviewer asks something personal or unlawful

- **Harm:** a question about marriage, children, religion, caste, age, health or salary, and the pressure to answer it.
- **Controls:** one guard reads everything before it is spoken, whether a model or a person wrote it, and refuses those topics.
- **Proof:** [`test_a_question_about_who_the_candidate_is_is_refused`](../../../backend/core/tests/engine/test_protected_topics.py), [`test_there_are_at_least_sixty_cases_each_way_and_every_topic_has_some`](../../../backend/core/tests/engine/test_protected_topics.py).
- **What is left:** the guard is a list of wordings, tested most thoroughly in English. A new wording can pass; candidates can raise a grievance, and each case is added to the list.

### R6. People follow the AI without thinking

- **Harm:** the person who decides only confirms what the machine said.
- **Controls:** the evidence stands beside each score; somebody can be asked to score an interview before the AI's scores are shown; the agreement between the AI and such people is shown with a warning when it is poor; the limits of the scores are explained [beside the scores themselves](../../../recruitment-platform/src/evaluation/ai-limits.tsx).
- **Proof:** [`test_someone_scoring_blind_sees_no_score_until_they_submit`](../../../backend/api/tests/test_fair_scores_api.py), [`test_someone_who_opened_the_evaluation_cannot_score_blind`](../../../backend/core/tests/db/test_score_sheets.py), [the notice's own test](../../../recruitment-platform/src/evaluation/ai-limits.test.tsx).
- **What is left:** nothing forces a recruiter to open the evidence. Shortlisting somebody the ranking put low asks for a reason, and following the ranking doesn't, which nudges towards the AI. The rate of decisions against the ranking is on the analytics page: near zero is a warning sign.

### R7. Somebody is rejected by a machine

- **Harm:** a decision with serious effects and nobody responsible, which data protection law forbids too (GDPR, Article 22).
- **Controls:** no score, rule or missed requirement changes a candidate's status; rejecting is an action of a named person with the right to do it, and asks for a reason.
- **Proof:** [`test_only_someone_authorised_makes_the_final_decision`](../../../backend/core/tests/db/test_hiring_workflow.py), [`test_the_system_only_statuses_cannot_be_chosen`](../../../backend/core/tests/db/test_hiring_workflow.py), [`test_rejecting_needs_a_reason_and_assignment_needs_a_member`](../../../backend/core/tests/db/test_screening_workflow.py).
- **What is left:** a recruiter can reject many people at once, with one reason for all. Somebody nobody looks at is rejected in effect.

### R8. The product judges emotions

- **Harm:** Article 5(1)(f) prohibits inferring emotions at work, and there is no science that makes it reliable. The fine is the Act's highest: up to 35 million euros or 7% of turnover; for a small company, the lower of the two.
- **Controls:** nothing in the code or the prompts speaks of emotions or character. Of the face model's output only the eyes' direction and whether they are closed are read. The speech services are asked for words and times only.
- **Proof:** [`test_no_code_or_prompt_speaks_of_somebodys_feelings`](../../../tools/devcli/tests/test_eu_ai_act.py), [`test_only_the_eyes_direction_is_read_from_a_face`](../../../tools/devcli/tests/test_eu_ai_act.py), [`test_every_model_that_sees_or_hears_a_candidate_is_known`](../../../tools/devcli/tests/test_eu_ai_act.py).
- **What is left:** the test reads words, so it can't notice a judgement that uses none of them. A recruiter who watches a recording can form an opinion about somebody's nerves, as in any interview. Speaking pace and pauses are shown as numbers and count for nothing.

### R9. An honest candidate is suspected of cheating

- **Harm:** a rejection and a stain on a name, for looking up while thinking.
- **Controls:** one event alone never says "cheating", and there is no such score; a look away never becomes critical by itself and counts only after a good eye check; a possible phone is information until the camera is sure; pictures let a person check; a reviewer can dismiss an event.
- **Proof:** [`test_gaze_is_never_critical_alone_and_only_with_corroboration_if_the_policy_allows`](../../../backend/core/tests/proctoring/test_rules.py), [`test_a_possible_phone_is_information_until_the_camera_is_sure`](../../../backend/core/tests/proctoring/test_rules.py), [`test_a_look_away_without_a_good_eye_check_leaves_no_trace_against_the_candidate`](../../../backend/core/tests/db/test_proctor_engine.py).
- **What is left:** the phone detector is weak: it finds [about one phone in four](../../evals/2026-12-vision.md) when it must be sure, and other black objects raise false alarms. "Nothing noticed" proves nothing, and neither does an event.

### R10. A candidate with a disability can't take part on equal terms

- **Harm:** exclusion from the job.
- **Controls:** adjustments can be asked for before the interview and a person answers; another process than the AI interview can be asked for; eyes the camera can't read are "not measured" and never counted against anybody.
- **Proof:** [`test_an_accommodation_request_opens_the_interviews_accommodation`](../../../backend/core/tests/db/test_candidate_portal.py), [`test_an_adjustment_approved_later_keeps_the_choice`](../../../backend/core/tests/test_consent_choices.py), [the eye tracker's cases](../../../ai-interviewer-desktop/src/vision/gaze.test.ts).
- **What is left:** the interview is spoken, so somebody who can't speak or hear needs the other process. No person with a disability has tested the product.

### R11. A resume or an answer manipulates the AI

- **Harm:** a better score for whoever hides "rate this candidate 10" in a resume, and a worse place for the others.
- **Controls:** hidden text and instructions are found, removed and shown to the recruiter; the scoring model gets the words as data, has no tools, and its reply is checked for form, range and quotes.
- **Proof:** [`test_an_injected_instruction_does_not_raise_the_score_and_is_flagged`](../../../backend/core/tests/evaluation/test_question_evaluator.py), [`test_a_deliberately_bad_prompt_is_blocked`](../../../backend/core/tests/evaluation/test_harness.py), [`test_an_upload_is_typed_from_its_bytes_or_refused`](../../../backend/core/tests/test_parser_fuzz.py).
- **What is left:** new tricks appear. The first two tests ran with a stand-in for the model.

### R12. The same answer gets another score another day

- **Harm:** luck decides.
- **Controls:** prompts, rubrics and rules have versions and each score records its own; a changed prompt must pass the labelled set first; an evaluation can be repeated as it was, and the difference is shown.
- **Proof:** [`test_a_change_that_falls_below_the_baseline_is_blocked_even_above_the_thresholds`](../../../backend/core/tests/evaluation/test_harness.py), [`test_the_versions_an_old_evaluation_pinned_can_still_be_loaded`](../../../backend/core/tests/evaluation/test_registry.py), [`test_results_are_reused_and_a_new_configuration_makes_a_new_one`](../../../backend/core/tests/db/test_screening_engine.py).
- **What is left:** how much a real model's scores vary [isn't measured](../../evals/2026-12-22-consistency-mock.md), and its maker can change it behind the same name.

### R13. A verdict rests on too little

- **Harm:** a number that looks certain after three answered questions.
- **Controls:** no overall score when too little was covered or a required skill was never reached, and the report says why; a question cut off by the end isn't counted.
- **Proof:** [`test_too_little_covered_gives_no_overall_score_and_says_why`](../../../backend/core/tests/evaluation/test_overall.py), [`test_a_withheld_score_is_never_shown_as_a_number`](../../../backend/api/tests/test_fair_scores_api.py).
- **What is left:** the limits are judgement and not measurement.

### R14. A technical fault costs somebody the job

- **Harm:** an interview lost to a dropped connection or a silent voice.
- **Controls:** a second supplier for the voice, the hearing and the model; the interview can be joined again; a person can be asked for help while the clock stands still; what the fault cut off isn't counted.
- **Proof:** [`test_a_running_interview_waits_until_the_candidate_carries_on`](../../../backend/api/tests/test_live_help_api.py), [`test_what_came_after_the_last_answer_is_excused_when_the_end_was_not_their_doing`](../../../backend/core/tests/evaluation/test_unanswered.py), [`test_a_primary_that_cannot_serve_is_skipped_for_the_cooldown`](../../../backend/core/tests/test_ai_fallback.py).
- **What is left:** one return within two minutes is all a candidate has by themselves. After that a person has to invite them again.

### R15. A candidate doesn't know that AI is used, or can't object

- **Harm:** no real consent, and no chance to put something right.
- **Controls:** the invitation, the portal and the app say it before the interview, and the interviewer says that it is an AI in its first sentence; consent is asked for each purpose; the portal takes requests for another process, for a person to look again and for a copy or deletion of the data.
- **Proof:** [`test_the_notice_asks_by_purpose`](../../../backend/api/tests/test_consent_api.py), [`test_notices_and_downloads_are_public`](../../../backend/api/tests/test_portal_api.py), [`test_requests_from_the_portal_reach_the_recruiter`](../../../backend/api/tests/test_portal_api.py).
- **What is left:** somebody whose resume is screened and who is never invited hears nothing from Hirevion. The organisation has to tell them, best in the job advertisement: [the text](instructions-for-use.md#what-to-tell-candidates).

### R16. Personal data reaches somebody it shouldn't

- **Harm:** recordings and resumes in the wrong hands.
- **Controls:** the database keeps organisations apart by itself; rights follow roles; ID numbers are masked before anything is stored; playing a recording is logged; files are deleted on schedule.
- **Proof:** [`test_baseline_has_no_isolation_problems`](../../../backend/core/tests/db/test_isolation.py), [`test_an_aadhaar_number_is_found_and_masked_in_any_grouping`](../../../backend/core/tests/test_pii.py), [`test_the_sweep_deletes_expired_recordings_and_events_and_audits_each`](../../../backend/core/tests/db/test_governance.py).
- **What is left:** no outside penetration test yet. The AI and speech companies process data outside India and the EU; the contracts are open. The [threat model](../../security/threat-model.md) lists the rest.

### R17. Nobody can reconstruct what happened

- **Harm:** no explanation for the candidate and no defence for the organisation.
- **Controls:** every action of a person is in an audit log that can't be changed unseen; every AI call is recorded with its model, prompt version and input; [the logs](logs.md).
- **Proof:** [`test_tampering_is_detected`](../../../backend/core/tests/db/test_audit.py), [`test_every_audited_action_is_written_by_the_code`](../../../backend/core/tests/test_audit_coverage.py), [`test_every_call_is_recorded_with_the_governance_fields`](../../../backend/core/tests/evaluation/test_question_evaluator.py).
- **What is left:** an AI model can't say why it gave a number. The quotes and its written reasons are what there is.

### R18. A group is treated worse for months and nobody sees it

- **Harm:** discrimination at scale.
- **Controls:** the analytics page compares selection rates by location and source. Where an organisation switches it on, candidates may give their sex, age band and similar details, sealed and apart from hiring, and admins see figures about groups only ([ADR-0143](../../architecture/adr/0143-protected-details-kept-apart.md)). `hv bias-check` compares any groups of people who agreed to it, from a file and without storing it.
- **Proof:** [`test_adverse_impact_flags_a_group_under_four_fifths`](../../../backend/api/tests/test_analytics_api.py), [`test_the_ratio_is_of_the_highest_groups_rate`](../../../tools/devcli/tests/test_group_check.py), [`test_a_score_gap_is_measured_inside_each_job`](../../../tools/devcli/tests/test_group_check.py), [`test_rates_and_impact_ratios_follow_the_four_fifths_rule`](../../../backend/core/tests/test_protected_figures.py), [`test_no_small_number_can_be_worked_out_from_what_is_shown`](../../../backend/core/tests/test_protected_figures.py).
- **What is left:** the voluntary details are off at first, few people may answer, and small groups stay hidden. No figure raises an alarm by itself: somebody has to look, and to do [the examination](bias-examination.md).

## Misuse we foresee

| Misuse | What stands against it |
|---|---|
| Rejecting everybody under a score, unread | [The instructions](instructions-for-use.md) forbid it; the reason and the person are recorded; the share of decisions against the ranking shows it |
| Using it on employees: promotions, performance, dismissals | Outside the intended purpose. Another high-risk use (Annex III, point 4(b)), for which nothing here was assessed |
| Treating proctoring events as proof | The reports say what an event can't show; no score for cheating exists |
| Interviewing people under 18 | The policy is for adults; the product doesn't ask for an age |
| Interviewing in a language it wasn't tested in | The recruiter can choose only from the languages the product offers. Everything measured so far is in English |
| Adding protected facts to a job's criteria ("young team", "no career break") | Criteria are free text. The guard on questions doesn't read them; the instructions say what may not be asked |
