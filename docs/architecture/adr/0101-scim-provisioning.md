# ADR-0101: SCIM 2.0 provisioning, with roles from mapped groups

- **Status:** Accepted (D4-4)
- **Date:** 2026-12-17
- **Sub-project:** D4 SP-19, enterprise identity. Its fourth part, after TOTP (ADR-0086), OpenID Connect (ADR-0087) and SAML (ADR-0100); passkeys and the SSO-only mode (D4-5) follow.
- **Request:** MASTER §6.15 and §14 SP-19: SCIM 2.0. The exit criterion is that SCIM compliance tests pass.
- **Plan:** `docs/superpowers/plans/2026-12-17-d4-4-scim.md`.

## Context

- **Single sign-on** (ADR-0087, ADR-0100) creates accounts just in time, at first sign-in.
- **What it can't do:**
  - remove an account when someone leaves;
  - change roles when someone moves;
  - create accounts before anyone signs in.

  Enterprises do these with SCIM 2.0 (RFC 7643, RFC 7644): their identity provider (Entra ID, Okta, OneLogin, JumpCloud) calls the application's SCIM service.
- **What already exists:**
  - organisation API keys (ADR-0063): hashed, scoped, revocable, rate-limited;
  - the users service, with its escalation, last-admin and session rules (ADR-0014);
  - the SSO connection's role mapping (ADR-0087).
- **The constraint:** there is no admin settings page (ADR-0079), so SCIM is set up through the API, as SSO is.

## Decision

### The service and its token

- **The service** is SCIM 2.0 at `/api/v1/scim/v2`. It serves:
  - `ServiceProviderConfig`, `ResourceTypes` and `Schemas`;
  - `Users` and `Groups`: list, `.search`, create, get, replace (PUT), patch and delete.
- **The token** is one per organisation: an API key with the internal `scim` scope.
  - The API-keys page can't issue that scope. It lists the token and can revoke it.
  - The token is issued through `POST /organization/scim/token` (`admin.security.manage`, step-up). It is shown once, and issuing it replaces the previous one.
  - It can create, change and disable any of the organisation's accounts, and give the roles the mapping names. So only someone who holds every organisation permission (an organisation admin) may issue it. Anyone else gets 403 `escalation`, so a custom role with `admin.security.manage` can't use the token to rise above itself.
  - It is revoked with `DELETE /organization/scim/token`.
  - The Platform organisation has none.
- **`GET /organization/sso`** shows the service's URL and the live token's prefix and last use.
- **Requests:**
  - **Authentication:** `Authorization: Bearer hv_…`. Without a live token the answer is 401 with `WWW-Authenticate`; another API key gets 403. Sessions are never accepted, so CSRF doesn't apply.
  - **Rate limit:** 3,000 requests a minute per token, with the `RateLimit` headers, inside the API's limit per address.
  - **Audit:** changes are audited with actor type `scim` and the token's id.
- **Answers:**
  - **Format:** always `application/scim+json`.
  - **Errors:** every error is a SCIM error (`urn:ietf:params:scim:api:messages:2.0:Error`) with RFC 7644's `scimType`. That includes rate limits and the last-admin rule.
  - **Bodies:** read as JSON whatever their content type, up to 1 MiB (413 past it). A body that isn't JSON is a 400 `invalidSyntax`.
  - **Other paths:** a root `.search` is 501; an unknown path 404; another method on a known path 405 with `Allow`.
- **The ServiceProviderConfig** says what isn't supported: bulk, sorting, ETags and password changes.
- **The OpenAPI document:** the routes stay out of it, because RFC 7644 and `/Schemas` describe them.

### Users

- **Which accounts:** every recruiter-side account of the organisation, kept to it by row-level security, except those the provider deleted. Candidates and Platform users never appear.
- **Attributes:**
  - kept: `userName`, `name` (`formatted`, `givenName`, `familyName`), `displayName`, `active`, `emails` (`value`, `type`, `primary`), the read-only `groups`, and the common `id`, `externalId` and `meta`;
  - ignored: titles, addresses, phone numbers, the enterprise extension and `password`. A request that sends them is not refused.
  - names match without regard to case, and `"True"`/`"False"` strings are booleans, as Entra ID sends them.
- **What is stored:** what the provider sent, in `scim_users`, exactly, so it reads back the same (a compliance requirement).
- **Accounts SCIM never touched** read from the account itself: the email as `userName` and `emails`, the name, and the status as `active`. Entra ID and Okta look an account up by `userName` before creating one, so existing accounts are matched, not duplicated.
- **The account follows what was sent:**
  - **email:** the primary email, else the work one, else the first, else a `userName` that is an email address. One is required;
  - **name:** `displayName`, else `name.formatted`, else the given and family names, else the email's local part;
  - **status:** set by every explicit `active`.
- **Rules:**
  - an email is unique on the platform (409 `uniqueness`);
  - an email can't be in a domain another organisation verified (400 `invalidValue`; `scim_domain_owner()` looks across organisations). An organisation can't squat another's verified domain;
  - `userName` is unique in the organisation, without regard to case (409).
- **Lifecycle:**
  - **A new account** is invited: no email is sent, and the first SSO sign-in activates it (ADR-0087). It gets the default role.
  - **`active: false`** disables it, ends its sessions and emailed links, and keeps the organisation's last active admin (409).
  - **`active: true`** lets it back: active with a password or an SSO link, else invited. An `active` the provider removed changes nothing and reads as absent.
  - **DELETE** deprovisions it: it is disabled, taken out of its groups, and hidden from SCIM (404 from then on). The account and its history stay, because deleting the row would break what refers to it. A later POST with its email revives the same account with the default role.

### Groups and roles

- **Groups** are stored (`scim_groups`, `scim_group_members`).
  - `displayName` is unique in the organisation, without regard to case.
  - `externalId` is kept.
  - Members are accounts SCIM sees; groups can't be members. Members read back in the order they were added.
  - Members are changed by difference, so adding one member to a large group writes one row.
- **Roles come from mapped groups, through the SSO connection's role mapping:**
  - a key matches a group's `displayName` (without regard to case) or its `externalId` (Entra ID's object id, which its tokens' `groups` claim also carries);
  - the default role is the connection's, else Recruiter.
- **A sync** gives an account the roles of its mapped groups, or the default role when it is in none. It runs:
  - for the members a mapped group gained or lost;
  - for all of a group's members when a rename changes whether or how it is mapped, or when the group is deleted;
  - when the mapping changes (`sso_config.save_connection`), for everyone in a group the old or the new mapping names, audited as the admin's change. A role never outlives the mapping that gave it.
- **What a sync leaves alone:**
  - accounts never in a mapped group keep the roles given in Hirevion;
  - the last-admin rule holds: a sync that would leave no active admin is refused (409).

### Filters, paging and PATCH

- **Filters** (`identity/scim/filters.py`):
  - the full RFC 7644 grammar: `eq ne co sw ew gt ge lt le pr`, `and`, `or`, `not (…)`, parentheses, value paths (`emails[type eq "work"]`) and schema URN prefixes;
  - capped at 2,000 characters, 32 levels and 100 comparisons.
- **Filters become SQL** (`sql.py`) on an allowlist of attributes, with bound values only:
  - attributes that aren't case-exact compare in lower case;
  - `co`, `sw` and `ew` escape LIKE's wildcards;
  - a missing value is never equal, `ne` holds for it, and `pr` doesn't;
  - times take ISO 8601.

  An unsupported attribute is a 400 `invalidFilter`.
- **Paging:** `startIndex` and `count` (up to 200).
- **Projections:** `attributes` and `excludedAttributes`, on GET and `.search`. `id` and `schemas` always come back. Entra ID's `excludedAttributes=members` skips loading members.
- **PATCH** (`patch.py`) applies its operations to the resource's writable document, which is then saved as a PUT would be:
  - `add`, `replace` and `remove`, in any case;
  - sub-attribute paths and value filters with a sub-attribute;
  - Entra ID's pathless values whose keys are paths, and its remove with a value list;
  - an `add` through an unmatched equality filter creates the value; a `replace` through an unmatched filter is a 400 `noTarget`;
  - removing a required attribute is a 400 `mutability`, and so is changing a read-only one;
  - only one value stays `primary`: the newest.

### Compliance

- **scim2-tester** 0.6.6 (Apache-2.0, a development dependency) is an independent RFC 7643/7644 checker. Its whole contract runs in-process against the API, through a small sync client over Starlette's test client (`test_scim_compliance.py`).
- **What it checks:**
  - discovery;
  - for users and groups: create, read, list, search with projections, replace, patch add/replace/remove on every attribute, and delete;
  - the rejections: invalid JSON, a missing required attribute, removing a required attribute;
  - a random URL's 404;
  - the methods the discovery endpoints refuse.
- **The result:** all 107 of its checks pass, with no deviation. The 4 checks of a cross-resource root `.search` (optional in RFC 7644) are skipped, because the server answers 501.
- **Our own tests** add the Entra ID and Okta request sequences, the token rules, uniqueness, the domain rule, deprovisioning, revival and role syncing.

### Local development

- **`hv scim-dev`** issues the seeded organisation's token as its admin would and prints it with the base URL. It refuses production.
- **A provider on the internet** (Microsoft's SCIM Validator, a live Entra ID app) needs the API reachable from it, for example through a tunnel. That is the owner's hands-on step.

## Consequences

- **The owner's stack** needs `uv run hv migrate` (0043) once.
- **Roles from groups** need the SSO connection's role mapping. Without one, SCIM creates accounts with the Recruiter role and leaves roles to Hirevion.
- **Organisations without SSO** can be provisioned, but their invited accounts have no password. An admin sends them Hirevion's invitation ("Resend invitation"), or the organisation connects SSO.
- **A provider's DELETE** never erases data. Erasure stays with the data-subject requests (ADR-0056).
- **Not here:**
  - bulk, sorting, ETags, `/Me` and a root `.search`;
  - nested groups;
  - the enterprise extension and other attributes Hirevion doesn't use;
  - teams and access scope from SCIM;
  - a web page for the token (ADR-0079);
  - SSO-only enforcement (D4-5).
