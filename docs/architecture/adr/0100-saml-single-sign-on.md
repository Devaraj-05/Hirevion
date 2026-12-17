# ADR-0100: SAML 2.0 single sign-on, with signature wrapping refused

- **Status:** Accepted (D4-3)
- **Date:** 2026-12-17
- **Sub-project:** D4 SP-19, enterprise identity. Its third part, after TOTP (ADR-0086) and OpenID Connect (ADR-0087); SCIM (D4-4) and passkeys with the SSO-only mode (D4-5) follow.
- **Request:** MASTER §6.15 and §14 SP-19: SAML 2.0 single sign-on per organisation. The exit criterion is that signature-wrapping attacks are refused.
- **Plan:** `docs/superpowers/plans/2026-12-17-d4-3-saml-sso.md`.

## Context

- **ADR-0087 built OIDC single sign-on:**
  - one connection per organisation;
  - home-realm discovery by verified domain;
  - browser-bound, single-use flow state;
  - account linking and just-in-time provisioning with role mapping;
  - step-up with the provider.
- **Many enterprises still run SAML** (ADFS, Okta, Entra ID enterprise apps, Ping, Shibboleth).
- **SAML's classic hole:** XML signature wrapping (XSW). The signature verifies, but the code reads a different, forged element. Most SAML breaches come from it, or from XML parser attacks (XXE, entity expansion) and comment truncation of the NameID.

## Decision

### A second protocol on the one connection

- **`sso_connections.protocol = 'saml'`**, with `provider = 'saml'`. Everything else is shared with OIDC: discovery, the flow state, linking, provisioning, step-up, and the refusal audit (`auth.sso.failed`).
- **The provider's details:**
  - `issuer` holds its entity ID;
  - `sso_url` holds its HTTP-Redirect sign-in URL;
  - `certificates` holds one to three PEM signing certificates (`text[]`), so a provider can roll its key;
  - `email_attribute` names the attribute that carries the email (optional).
- **Migration 0042:**
  - the protocol and provider checks admit SAML;
  - `client_id` and `client_secret` become nullable, with a check that an OIDC row still has them (`oidc_client`) and that a SAML row has a URL, certificates and no client (`saml_provider`);
  - the downgrade deletes SAML rows.
- **Set-up** stays in the API (`PUT /organization/sso/connection`, step-up, audited), as ADR-0079 asked:
  - from the provider's metadata XML, pasted;
  - or from its fields.
- **Checks at set-up:**
  - a certificate that can't be read, has expired or isn't valid yet is refused;
  - the sign-in URL must be https (plain http only with `HV_SSO_ALLOW_PRIVATE`, for the local Keycloak);
  - error codes: `invalid-metadata`, `invalid-certificate`, `invalid-sso-url`, `invalid-email-attribute`.
- **The view** (`GET /organization/sso`) shows each certificate's SHA-256 fingerprint and expiry. It also shows our side: the entity ID, the ACS URLs and the metadata URL, which the admin gives their provider.
- **Switching** the protocol or the provider's entity ID unlinks every account linked through the old one: its subjects mean nothing to the new provider. Accounts then link again by email in a verified domain.

### Our service provider

- **One per deployment.**
- **Its entity ID** is `HV_SAML_SP_ENTITY_ID`, by default `<HV_WEB_ORIGIN>/api/v1/auth/sso/saml/metadata`.
- **Its metadata** is public at `GET /auth/sso/saml/metadata` (`application/samlmetadata+xml`): the entity ID, and the ACS on each web origin (`HV_WEB_ORIGIN` first, then `HV_SSO_EXTRA_ORIGINS`).
- **It asks for signed assertions.** It neither signs requests nor accepts encrypted assertions. TLS protects the assertion in transit, and an encrypted one would put a private key on every API instance for no gain over https.

### The request

- **We start every sign-in.** An unsolicited (IdP-initiated) response has no flow, so it is refused. This closes the login CSRF and response-injection attacks unsolicited SSO invites.
- **The AuthnRequest** goes by HTTP-Redirect, unsigned. The flow state keeps its ID, the ACS URL and when the flow began, exactly as it keeps OIDC's `state` and `nonce`.
- **A step-up** sends `ForceAuthn="true"`. The assertion's `AuthnInstant` must then come after the flow began.

### The response: parked, then checked where the cookie arrives

- **The provider's page posts the response** to `POST /auth/sso/saml/acs`. The post is cross-site, so the Lax `__Host-hv_sso` cookie doesn't come with it.
- **The ACS** therefore only parks it:
  - in Valkey for 2 minutes, keyed by the RelayState's hash;
  - only when that flow exists;
  - only when the encoded response fits the size cap;
  - never over a response already parked.

  It then answers 303 to the same-site `GET /auth/sso/saml/finish?state=…`. Without a flow it goes to `/login?sso=expired`.
- **The CSRF middleware** exempts exactly that one path. The exemption is safe: the route changes nothing but a short-lived Valkey key, and the provider can't send our CSRF header.
- **The finish route** is where the binding cookie arrives:
  - the flow is taken with GETDEL (single use);
  - its cookie hash must match, so another browser is refused;
  - the parked response is taken and validated.

  Every outcome goes the same way as OIDC's callback.
- **All three routes** are public (`UNGUARDED`, the authorization matrix). The ACS and the finish are rate-limited per IP.

### Validation (`identity/saml.py`), in order

1. **Size:** strict base64, at most 256 KiB decoded.
2. **Parsing** with lxml:
   - no network, no entity resolution, no DTD loading, huge trees off;
   - any DOCTYPE is refused, which stops XXE and entity expansion;
   - comments and processing instructions are removed before anything is read, so `admin@corp.example<!---->.evil.test` can't truncate a NameID.
3. **Shape:**
   - the root is a SAML 2.0 `Response`;
   - it holds exactly one `Assertion` child;
   - it holds no `EncryptedAssertion`;
   - no ID appears twice in the document.
4. **The signature** (signxml 4+, Apache-2.0, the one new dependency):
   - only the connection's certificates are trusted, never a key or certificate carried in the message;
   - RSA or ECDSA with SHA-256, SHA-384 or SHA-512, and a SHA-2 digest; SHA-1, HMAC and DSA are refused;
   - exactly one reference, and it must point at the element that holds the signature (`location="./"`). A signature over another element, or a reference to a moved copy, doesn't verify;
   - an assertion signature is verified on a standalone copy of the assertion;
   - from then on, only the data signxml returns as signed is read, never the document it came from.

   Together these defeat the wrapping family (XSW1 to XSW8): a forged assertion beside, before or around the original; the original moved into `Extensions`, `Advice` or a wrapper; a new ID pointing at the moved original; a second assertion; and a signed response wrapped by another. The tests build each of them.
5. **The response:**
   - `Destination` is our ACS URL;
   - `InResponseTo` is the flow's request ID;
   - `Status` is success. A nested `RequestDenied`, `AuthnFailed` or `NoPassive` reads as cancelled; anything else as failed.
6. **The signed assertion:**
   - `Issuer` is the provider's entity ID;
   - `Conditions` are within `NotBefore` and `NotOnOrAfter`, with 2 minutes of clock skew;
   - an `AudienceRestriction` names our entity ID;
   - a bearer `SubjectConfirmationData` has our ACS as `Recipient`, the request as `InResponseTo`, and a future `NotOnOrAfter`;
   - the `NameID` isn't transient, because a transient one can't link an account;
   - for a step-up, `AuthnInstant` comes after the flow began.
7. **Replay:** each assertion ID is recorded per connection with Valkey `SET NX` until the assertion would expire (plus the skew). A second use is refused.

### Claims, into the shared sign-in

- **`sub`** is the NameID.
- **The email:**
  1. the configured attribute, when there is one;
  2. else an emailAddress NameID;
  3. else `email`, `mail` or Entra's emailaddress claim URI;
  4. else an unspecified-format NameID with exactly one "@".
- **The name** comes from the display name, or the given name and surname.
- **The roles** come from the attribute the connection's role claim names (for example `groups`).
- **The rest is ADR-0087's:**
  - linking by subject, else by email in a verified domain;
  - just-in-time provisioning with the role mapping and the escalation guard;
  - disabled accounts and suspended organisations refused;
  - no Hirevion TOTP, as the provider owns MFA;
  - audited as `auth.login.succeeded` with `method: sso`.

### Local development

- **Keycloak's `hirevion-dev` realm** gains a SAML client for our default entity ID:
  - both ACS URLs;
  - assertions and the document signed with RSA-SHA256 and exclusive c14n;
  - requests not signed;
  - an email NameID;
  - email, given name, surname and groups attributes.
- **`hv sso-dev --saml`** reads Keycloak's SAML descriptor and switches Acme's connection to SAML. `hv sso-dev` alone switches it back to OIDC. Switching unlinks the accounts, which then link again by email.
- **Keycloak imports the realm only once.** After the realm file changes, recreate the container (`docker rm -f hirevion-keycloak-1`, then `hv up --sso`) and run `hv sso-dev --saml` again for the new signing certificate.
- **Tests:**
  - an in-memory test provider (`identity/fake_saml_idp.py`: a key and certificate generated per run, signxml's signer) drives the core and API tests;
  - the gated Playwright spec `e2e/auth/saml.spec.ts` (`HV_E2E_API=1 HV_E2E_SAML=1`) signs in through Keycloak's own page.

## Consequences

- **The owner's stack:**
  - needs `uv run hv migrate` (0042) once;
  - to try SAML: `hv up --sso`, `hv sso-dev --saml`, and `hv api` with `HV_SSO_ALLOW_PRIVATE=true`.
- **A provider's key roll:** the admin adds the new certificate beside the old one (up to three), then removes the old one.
- **Changing `HV_SAML_SP_ENTITY_ID`** breaks every SAML connection until each provider is given the new one.
- **The live checks** against Entra ID, Okta or ADFS need real tenants. They are owner hands-on items. Keycloak covers the protocol locally.
- **Not here:**
  - signed AuthnRequests and encrypted assertions (see above);
  - IdP-initiated sign-in;
  - single logout;
  - a web page for the configuration (ADR-0079);
  - deprovisioning (SCIM, D4-4) and SSO-only enforcement (D4-5).
