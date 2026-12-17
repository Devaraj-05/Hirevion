# C8-37: the eligibility engine

The third of seven parts of the screening redesign. The master plan is `C:\Users\devar\.claude\plans\review-the-complete-prd-async-pnueli.md`, and the ADR is ADR-0095.

**Goal:** check every screened application against the job's requirements and gate skills, the way a recruiter would, and say why:

- each requirement and each gate skill gets PASS, FAIL, NEEDS_REVIEW or UNKNOWN, with the reason, the resume's own words and its policy;
- the application gets an overall status: FAIL only when a gate whose policy is `not_eligible` fails (the Not eligible list, which a recruiter confirms; the stage never changes);
- a recruiter can verify any item. The verification is kept apart from the result, audited, and applied with no AI call.

The score, the ranking and the AI assessment stay as they are until C8-38 and C8-39.

## Steps (TDD: each test written failing first)

1. **The engine, `screening/eligibility.py`** (pure; no database, no AI).
   - **Inputs:** the job's criteria (requirements, gate skills, minimum experience, place and work model) and what the resume says (the parsed profile, its intelligence from C8-36, its text).
   - **Checks, per kind:**
     - **experience:** professional months against the minimum. The uncertainty range straddling it, jobs without dates, or a stated total above the dated one: NEEDS_REVIEW. No work listed at all: absent.
     - **education:** the level (read from the degree when the parse didn't say) and the field. Below the level: FAIL, or NEEDS_REVIEW when the job says "or equivalent". Another field, a degree still in progress, or an unclear level: NEEDS_REVIEW.
     - **certification:** by name, acronym or the issuer's acronym. A similar one: NEEDS_REVIEW.
     - **location:** a remote job passes; the candidate's place against the job's places, with other spellings and well-known cities' countries; elsewhere: NEEDS_REVIEW, or PASS when the resume says the candidate will relocate.
     - **relocation:** already there, or a stated willingness to relocate; a refusal: NEEDS_REVIEW.
     - **work authorisation:** only an explicit statement ("authorised to work in …") passes, for the country asked. Sponsorship, visas, residence: NEEDS_REVIEW. Never inferred from a name, nationality or citizenship.
     - **language:** the listed languages, with the level compared when both are stated; the language and level are read from the statement when the rule doesn't name them.
     - **custom:** travel and shift willingness when stated; anything else waits for a recruiter.
     - **gate skills:** the evidence index against the gate's minimum evidence and years. Missing: FAIL. Only a related skill (curated relations) or weaker evidence: NEEDS_REVIEW. An alternative the recruiter accepts: PASS.
   - **Absent information** is UNKNOWN, or FAIL when the requirement's `if_absent` is `fail`.
   - **An unread resume** makes every item UNKNOWN, never FAIL.
   - **Overall:**
     - FAIL when a gate with `on_fail=not_eligible` fails;
     - else NEEDS_REVIEW when any other gate isn't PASS (`flag` gates never count);
     - else PASS.
   - **Keys:** each item has a stable key derived from what it checks, so a verification follows the requirement across job versions until it changes.
   - **Knock-outs** (the v1 field) are the failed gates.
   - **`screening/places.py`:** other spellings of places, the countries of well-known cities, and language names.
2. **Migration 0039:**
   - `screening_results.eligibility` (`jsonb`), null for results made before C8-37;
   - new `requirement_verifications` (application, key, status `pass`/`fail`, reason, who; one per application and key; RLS; select, insert, update and delete for the app).
3. **Screening** (`screening/engine.py`):
   - the eligibility is computed when an application is screened and stored with the result; the knock-outs are its failed gates, so the configuration's two knock-out switches no longer add any (scheme 2 replaces them in C8-39);
   - a reused result that lacks this version's eligibility gets it without an AI call.
4. **Verification** (`screening/verification.py`):
   - set or clear a verification, audited as `screening.requirement_verified` and `screening.requirement_cleared`;
   - the effective eligibility of one or many applications: the stored items with the verifications laid over them and the overall worked out again.
5. **API:**
   - `ScreeningResultResponse.eligibility` (every item with its assessed and effective status and any verification);
   - `RankedApplication.eligibility` (the overall);
   - `knockouts` from the effective eligibility;
   - `POST` and `DELETE /api/v1/applications/{id}/screening/requirements/{key}` (`candidates.manage`), scoped like the application's other routes;
   - the export gains an Eligibility column;
   - the authorisation matrix, and the OpenAPI document and client regenerated.
6. **Docs:** ADR-0095, the runbook, STATUS and PENDING.

## Tests

- `core/tests/test_eligibility.py`: every check above, the overall, keys, the overlay and the knock-outs.
- `core/tests/db/test_screening_engine.py`:
  - screening stores the eligibility, and its knock-outs are the failed gates;
  - a reused result gains it without an AI call;
  - verify and clear: audited, applied, unknown keys refused.
- `core/tests/db/test_screening_review.py`: the fresher's knock-outs follow the gates.
- The isolation harness covers the new table.
- `api/tests/test_screening_api.py`: eligibility in the detail and the list, verify and clear over HTTP, validation, and out of scope looking like missing.
- `api/tests/test_authorization_matrix.py`: the two routes.
- The schema tests (`test_models_match_migrations`, the isolation harness), and migration 0039 down and up.
