# Hirevion: our own security test, December 2026

What we tried against our own product, what we found, and what became of it. It is for the outside firm that tests next, so that it can start where we stopped.

It was done by the people who build the product, with the source code at hand, on a copy on one PC with made-up data. **It doesn't replace an outside test.** Whoever builds something overlooks the same things twice.

- **When:** 22 to 30 December 2026
- **Measured against:** OWASP ASVS 5.0 level 2, the OWASP API Security Top 10, and the OWASP Top 10 for LLM applications
- **What the threats are:** [threat-model.md](threat-model.md)
- **What we ask of the outside firm:** [outside-test-package.md](outside-test-package.md)

## 1. Result

| | |
|---|---|
| Ways found for one client to reach another's data | None, on any route |
| Weaknesses found in our own code | 3, all fixed (section 3) |
| Known weaknesses in libraries | 5, all with a fixed version (section 4) |
| Not tested by us | Section 5 |

## 2. What was tried

### One client against another

`backend/api/tests/test_tenant_isolation_sweep.py` makes two companies with one of everything. Somebody who holds every role in the second one then asks for the first one's records by their real ids:

- in the address of every route that takes an id;
- in every id that a body or a filter takes;
- in every list, total and export.

Every answer has to be the one that a made-up id gets, must not hold a word of the other company, and nothing there may have changed. The test takes the routes from the API itself, so a new route is tested as soon as it exists. A route with an id that the test doesn't know makes it fail.

The same test tries a candidate's app and portal against another candidate's interview, and sends fields that only the server may set (ids, scores, states, the owner).

Below that, `core/tests/db/test_isolation.py` looks at the database itself: every table with a company's data has forced row-level security, and the services' roles own nothing and can't switch it off.

### Other attacks, and the tests that repeat them

| Attack | Where it is tried |
|---|---|
| Using a permission one doesn't have, on every route and for every role | `api/tests/test_authorization_matrix.py` |
| Giving somebody a permission one doesn't hold oneself | `core/tests/db/test_roles_admin.py` |
| A request from another website, or without its token | `api/tests/test_auth_csrf.py` |
| Guessing passwords, codes and addresses that have an account | `core/tests/db/test_lockout.py`, `test_ratelimit.py`, `api/tests/test_mfa_api.py` |
| Repeating or forging a candidate's proof of their device | `core/tests/test_dpop.py`, `api/tests/test_candidate_auth_api.py` |
| Forged, expired, wrapped or weakly signed SAML answers; a foreign passkey origin | `core/tests/test_saml.py`, `core/tests/db/test_passkeys.py` |
| Making the server call an address inside our network | `core/tests/test_oidc.py`, `core/tests/db/test_webhooks.py`, `api/tests/test_integrations_api.py` |
| Archives, Word files and PDFs that unpack to gigabytes; damaged files of every kind | `core/tests/test_archive.py`, `test_documents_review.py`, `test_parser_fuzz.py` |
| Orders to the AI hidden in a resume, an answer or code | `core/tests/test_documents_safety.py`, `core/tests/evaluation/`, `core/tests/engine/` |
| Breaking out of the code sandbox: network, files, processes, memory, endless output | `core/tests/test_code_sandbox.py` |
| Formulas in an exported table, HTML in emails and reports | `api/tests/test_analytics_api.py`, `core/tests/db/test_report_documents.py` |
| Two requests at the same moment: one place booked twice, one text sent twice | `core/tests/db/test_booking.py`, `test_text_messages.py`, `test_idempotency.py` |
| Forged reports from email, text and media providers | `core/tests/test_mail_events.py`, `api/tests/test_text_messages_api.py`, `api/tests/test_proctoring_api.py` |
| Changing the audit log afterwards | `core/tests/db/test_audit.py` |
| Personal data and secrets in logs | `core/tests/test_logging.py` |

### Read, not attacked

- **The Windows app's bridge** between its web view and its Rust part: which commands a page may call, which addresses it may open, and its content security policy.
- **Tokens for the media server:** each opens one room only, and none has administrator rights.

## 3. What we found in our own code

| Finding | Severity | State |
|---|---|---|
| The invitation email held the candidate's password. Whoever read the mailbox later could sign in. | High | Fixed. The email holds a link that works once, and the candidate chooses the password ([ADR-0123](../architecture/adr/0123-a-one-time-link-instead-of-a-password.md)). |
| The server believed what the interview app said about itself, so a changed app looked like ours. | Medium | Reduced. The app has to answer for its own files, and a doubt is shown to the recruiter. It can't be prevented on somebody else's computer ([ADR-0115](../architecture/adr/0115-the-server-checks-the-app.md)). |
| When saving an ID photo failed at the last step, the encrypted file stayed in the storage without a record, and so without a date for its deletion. | Low | Fixed. The file is removed again, and a test makes the last step fail. |

## 4. Scanners

| Scanner | What it looks at | Result |
|---|---|---|
| Bandit | Our Python code | No finding of medium severity or higher. Seven were looked at and marked as harmless: fixed table names, test servers, a path inside the sandbox. |
| Semgrep | Python and TypeScript, OWASP and secrets rules | No open finding. Eleven were looked at and marked as harmless, each beside its reason: fixed names in SQL (seven), the signature format Amazon's mail events use, the careers page's escaped script block, a test container that needs root, and our own ffmpeg. |
| OSV-Scanner | Every library in the three lock files | No open finding (30 December 2026, 1,244 libraries). Five known weaknesses were found first and are fixed by newer versions: `tao`, `zbus` (2) and `zvariant` in the Windows app, and `pnpm` as a build tool. |
| Licence check | Every library | No library with a licence outside the allowed list, in Python or JavaScript. |

Eleven other reports are accepted for now. Each has its reason in `osv-scanner.toml`, and a date on which it has to be looked at again:

- **Nine don't touch what we run.** Most are about the Linux part of a library, which the Windows app doesn't contain; the others are about functions we don't use.
- **Two concern a library that runs on the server** (OpenTelemetry, which reads tracing headers). The fixed version needs a larger upgrade of the AI libraries. Until then our own code drops the headers that could do harm, and a test proves it.

## 5. What we didn't test

- **The running cloud.** It exists as code only. Its firewalls, identities and backups have to be tested once it runs.
- **The outside providers with real accounts:** email, text messages, applicant tracking systems, and sign-in with Entra ID, Okta or Google.
- **The installer with a public certificate,** which has to be bought first.
- **Attacks by volume.**
- **People:** nobody tried to talk a recruiter or an administrator into something.
- **Long attempts to talk the interviewer's AI** out of its role by voice. Text was tried.

## 6. Doing it again

```bash
uv run pytest -q backend/api/tests/test_tenant_isolation_sweep.py backend/api/tests/test_authorization_matrix.py
bash scripts/gates.sh bandit
bash scripts/gates.sh semgrep
bash scripts/gates.sh osv
```
