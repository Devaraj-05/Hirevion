# ADR-0123: The invitation has a link that works once, never a password

- **Status:** Accepted (C9, audit item Q111); supersedes the password of 0091, keeps its sealing; adds to 0020, 0021 and 0022
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22: "Is the password in the invitation email safe?" It wasn't: whoever could read the email, then or a year later, could sign in as the candidate.

## Context

- ADR-0091 (owner, 2026-12-10) put a password made for each candidate in the invitation, so that the email alone was enough to begin. The owner has since asked for every audit item to be done, this one among them.
- An email is read by more than its reader: mail programs show previews, company scanners open every link, people forward invitations, and mailboxes are kept for years.
- The desktop app signs in with an email address and a password, and asks for an emailed code on a new computer.
- One interview has several emails: the invitation, a reminder, perhaps a new time. A candidate may open any of them.

## Decision

1. **The invitation names the username (the email address) and holds one link.** Behind it the candidate chooses their own password. That activates the account, proves the address and signs them in to the portal, which then says what is left: download the app, sign in there, start in the window. The number of steps is the same as before: choosing a password replaces copying one.
2. **Opening the link uses nothing up.** The page asks the API whether the link still works and whose it is; only the chosen password claims it, inside the transaction that stores the password. Of several people with one link, one gets in.
3. **It works once, for seven days** (`HV_CANDIDATE_LINK_HOURS`), is 256 bits long and stored as a hash. Links in the candidate's other emails work too, until one is used: the first use ends them all. So does correcting the address.
4. **A link that has stopped working isn't a dead end.** The same page has a form for a new one. Its answer is the same whether or not the address is known.
5. **No email carries a password any more.** Those who were given one before keep it until they choose their own; the next invitation asks them to. Someone who has chosen one is told to sign in with it.
6. **Every link and code in a queued email is sealed** (`HV_MAIL_KEY`), for candidates and for staff: `queue_mail` does it by the value's name, so a new email can't forget it. Before, only the password was; reset links and sign-in codes lay readable in the outbox.

## Consequences

- An invitation found later opens nothing. A forwarded one can still be used by the first who opens it and chooses a password; the candidate then finds the link used, asks for a new one at their own address, and takes the account back. With the desktop's code on a new computer (on by default), that code goes to the candidate's mailbox and the other person doesn't get into the interview.
- `HV_MAIL_KEY` is now needed for every email with a link, staff resets included, not only for invitations.
- Invitations queued during the change-over that still hold a password arrive with "Sign in with your email address and your password. Forgotten it? Reset it here."
- A magic link that signs in without a password was left out: the desktop app needs something the candidate can type, and a second kind of sign-in would have to be secured, explained and supported.
