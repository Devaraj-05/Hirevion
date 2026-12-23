# ADR-0091: The invitation carries the candidate's username and a password made for them

- **Status:** Superseded by [ADR-0123](0123-a-one-time-link-instead-of-a-password.md) (2026-12-23), except the sealing under `HV_MAIL_KEY`
- **Date:** 2026-12-10
- **Amends:** ADR-0020 (interviews and invitations: the set-password link) and ADR-0021 (candidate desktop sign-in).
- **Request (owner, 2026-12-10):** "when we send the mail mention the invitation and users need to redirect to the website to download the desktop application. after download candidate need to login with the username and password mentioned in the mail, but currentlly these are not mentioned. each candidates should have different password. and username should be there mail id."

## Context

- **Before:** a new candidate's invitation carried a single-use set-password link (ADR-0020). It already said "download the app" with a link to the candidate portal's download page, and "sign in with this email address". The candidate had to open the link and choose a password before the desktop app would let them in.
- **The owner wants** the email itself to hold everything: the invitation, where to download the app, and a username and password to sign in with.
- **Constraint:** a password in an email must not also be readable where the email waits. A queued email is an `outbox_events` row, which is kept after it's relayed and treated as holding no personal data (DSR), and then a Valkey stream entry. The relay's database role can't rewrite an event (a test asserts it), so it couldn't scrub the row afterwards.

## Decision

### The credentials

- **Username:** the candidate's email address, which the desktop app and the portal already sign in with.
- **Password:** made for each candidate (`candidate_access.accounts.new_password`). It's 16 characters in four groups (`Xk7p-Rm4q-Tw9z-Hn3c`), from an alphabet without look-alikes (0 O 1 l I), about 93 bits.
  - Only its Argon2 hash is stored.
  - Issuing it activates an `invited` account. `password_changed_at` stays empty, which marks the password as made for the candidate rather than chosen by them.

### When an email carries one

- **An invitation** (first send, or Send again) carries a new password, unless the candidate has chosen their own. That's the case when `password_changed_at` is set, through "Forgot your password?" or a link sent before this change.
  - A candidate who chose their own keeps it; the email tells them to sign in with it.
  - A disabled account gets none.
- **A resend replaces** the earlier made-for-you password, so the newest invitation is the one that signs in. Sessions already open aren't ended, so a candidate mid-interview isn't signed out.
- **Reminders, reschedules and cancellations** never carry a password. They say to sign in with the email address and the password from the invitation, or the one the candidate set, with the reset link.
- **Accounts still `invited`** from before this change keep getting set-password links in reminders, and the portal's set-password page stays for them.

### The email

- **The order** is: the invitation, "Your sign-in for the Hirevion AI Interview app" (Username, Password), then "How to take the interview":
  1. Download the app, a button to the portal's download page.
  2. Install it.
  3. Sign in with the username and password above.
- **Then** the requirements, privacy and support, as before (PRD §25).

### Sealing (`HV_MAIL_KEY`)

- **When it's queued:** `queue_mail(..., sealed={"password": ...})` seals each such value with AES-256-GCM under a new generated key, `HV_MAIL_KEY` (`hv env-sync` adds it). The recipient's address is the associated data, so a sealed value can't be moved to another email. The payload names the sealed fields (`"sealed": ["password"]`).
- **When it's sent:** the mail consumer opens them only to write the email. The outbox row, the stream entry and a dead-lettered email hold the sealed value, never the password.
- **If the key changes,** unsent invitations can't be opened. They fail, retry and move to the dead-letter stream; Send again issues a new password.

### Audit

- **The invitation that activates an account** records `candidate.account.activated`; a resend that replaces a made-for-you password records `candidate.password.issued`.
- **Each entry** names the interview, and the recruiter who sent it (or the system).

## Consequences

- **Fewer steps:** the candidate downloads, installs and signs in, with no separate set-password step.
- **The risk** is a password in an inbox; a forwarded invitation can be used to sign in. That's lowered by:
  - the emailed code the desktop asks for on a new computer (on by default);
  - a password made for one candidate, replaced by the next invitation;
  - "Forgot your password?", which lets the candidate set their own at any time.
- **New key:** deployments set `HV_MAIL_KEY` like `HV_MFA_KEY` and `HV_SSO_KEY`, and the tests set a throwaway one.
- **Tests:** the portal's link tests now issue their link directly, as "Forgot your password?" does. The golden path signs in with the emailed password.
