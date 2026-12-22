# ADR-0135: Single sign-on and provisioning are tested against real identity servers

- **Status:** Accepted (C9, audit item Q140); adds to ADR-0087, ADR-0100 and ADR-0101
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22: OpenID Connect, SAML 2.0 and SCIM were each tested against stand-ins we wrote ourselves, so nothing showed that they work with an identity server somebody else wrote.

## Context

- A stand-in agrees with us by construction: it sends what we think a provider sends. The mistakes that lock a customer out are the ones where a real provider does something else: a key that changes, an answer that says no, a group sent another way, a clock that is off.
- Our customers use Entra ID, Okta or Google Workspace. Those need accounts, can't be reset between two tests, and let nobody move their clock.
- The development machine has 16 GB of memory and runs the local stack beside the tests.

## Decision

1. **`uv run hv identity-e2e` runs the whole path in a real browser:** the web app, the API, a database, and an identity server written by others. It needs Docker and the browsers Playwright uses; no `.env` and no running stack. Everything it starts is named `hv-audit-sso-*`, runs on ports the local stack doesn't use, gets secrets made for the run, and is removed at the end, also when it fails.
2. **Keycloak for signing in,** by OpenID Connect and by SAML 2.0. Keycloak runs with a clock the tests can move, so an expired answer and a clock that is off are real ones.
3. **authentik for provisioning.** It is the open-source server that pushes people and groups over SCIM by itself as they change there; Keycloak has no SCIM client of its own. The tests change somebody in authentik and look at what happens here; they never call our SCIM service themselves.
4. **One after the other.** Only one identity server needs memory at a time. `--only sign-in` and `--only provisioning` run one half.
5. **It runs before a release and when `identity/` changes, not in every gate:** it takes about a quarter of an hour. The unit and API tests stay in the gate.

### What it proves

| | OpenID Connect | SAML 2.0 | SCIM |
|---|---|---|---|
| A new person gets an account, signs out and comes back to the same one | ✓ | ✓ | ✓ (before the first sign-in) |
| Groups give roles; a change of group changes the role | ✓ | ✓ | ✓ (also while signed in) |
| Only the organisation's own domains; another organisation's account stays out of reach | ✓ | ✓ | |
| Disabled or removed there means no way in here | ✓ | ✓ | ✓ (signed out at once) |
| An answer for someone else, used twice, changed, too old or for another browser is refused | ✓ | ✓ | |
| A changed signing key or certificate | ✓ | ✓ | |
| Clocks that disagree: small differences are fine, large ones refused | ✓ | ✓ | |
| Sensitive changes ask the provider again | ✓ | ✓ | |
| Single sign-on only, and an admin's way in when the provider is down | ✓ | ✓ | |
| A token taken away stops everything | | | ✓ |

## Consequences

- **It found a fault the stand-ins could not:** somebody who said "No" at their SAML provider was told that sign-in had failed. They are now told it was cancelled, as with OpenID Connect.
- Entra ID, Okta and Google Workspace themselves are still untested. Each has habits of its own (Entra sends group ids, not names), so the first customer on each should be connected with somebody watching.
- Both servers' versions are pinned. Raising one is a change to review, because their defaults move: authentik's new sign-in providers, for example, allow no grant type until one is named.

## Alternatives considered

- **A free developer tenant at Entra ID or Okta.** It would test the real thing, but needs secrets in the test run, can't move a clock, and breaks when the vendor changes something.
- **Keycloak with a SCIM extension.** The extensions are written by third parties and lag behind Keycloak's versions; authentik ships its own.
- **Tests that call our SCIM service in a provider's name.** We have those. They prove that we understand the standard, not that a provider and we understand each other.
