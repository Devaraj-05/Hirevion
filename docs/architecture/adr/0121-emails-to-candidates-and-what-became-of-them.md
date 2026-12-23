# ADR-0121: Emails to candidates, sent by a person, and what became of each

- **Status:** Accepted (C9, audit items Q42, Q112, Q44 and the messages of Q40); adds to 0013, 0020 and 0091
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22. Recruiters could only invite; everything else went out by hand from their own mailbox. A decision told nobody. And an email that came back was never noticed: an invitation to a wrong address looked the same as one that was read.

## Context

- The outbox (ADR-0004) and the mail consumer already send invitations, reminders and links. Each email opened its own connection.
- An earlier decision left all notifications out (A4). The owner took it back for the audit's items.
- A rejection is the most personal thing this product sends. It must be a person's act, with words a person has read.
- Mail providers report bounces in different ways; a plain mail server only sends the email back.
- One of these emails can reach the wrong person if an address is wrong, so an address must be easy to put right.

## Decision

1. **A person sends every message.** They choose people in the ranking (or one candidate), begin with a text, and see it as each of them will read it. Up to 200 go at once, as with invitations; more go in batches the sender sees. Everyone gets an email of their own; nobody is ever in a shared To, Cc or Bcc.
2. **A decision offers its email and never sends it by itself.** Shortlist, select and reject open one dialog with the text to read and two buttons: "Reject and email" and "Reject without email". A score sends nothing. The reason stays inside; the email has only what the recruiter writes in it. A job's Messages tab counts those decided about but not told, and offers to write to them.
3. **It may wait, up to 30 days, and can be cancelled until it goes.** The choices are now, tomorrow at 10 in the sender's time zone (named beside it) or a time of their own. When the time comes it goes only if the decision still stands, the person still exists and the address still takes email.
4. **Nobody gets the same twice.** The email of a decision goes once for each decision, any other text once for each application, unless the sender ticks "send it again". A repeated request has the same `Idempotency-Key` and sends nothing new.
5. **Texts have seven fields and nothing else:** `{{name}}`, `{{first_name}}`, `{{job}}`, `{{company}}`, `{{sender}}`, `{{support_email}}`, `{{portal_link}}`. There are no conditions and no code, everything is escaped, and a field that doesn't exist is refused while the text is written. An organisation's own texts (Settings, "Email texts") have versions; what was sent keeps the words it was sent with. Without own texts there are standard ones in both languages.
6. **Every email of the product has a delivery record** (`mail_deliveries`): waiting, sent, delivered, delayed, bounced, failed. It is shown where the email was sent, with the candidate and at the interview's invitation. Reports may come late, twice or in the wrong order; "delivered" never undoes a bounce.
7. **Reports come in four ways,** and all become the same `DeliveryEvent`: the mail server's refusal while sending; Amazon SES through SNS (Amazon's signature, its own certificate host and our own topic are checked); SendGrid's signed event webhook; and bounce messages (RFC 3464) read from a mailbox over POP3 or posted by a mail server's rule with an HMAC. `HV_MAIL_EVENTS` names the provider; the routes of the others don't exist then.
8. **An address that doesn't exist gets nothing more** until somebody corrects it or says "try again". The same goes for a complaint of spam. Correcting it moves the candidate's sign-in: an account in use starts over at the new address with an emailed link, and its password and sessions end.
9. **A candidate can stop these emails** with a link in each and with their mail program's own button (RFC 8058). Nothing changes on opening the link, only on the press, because mail scanners open links. Emails about an interview they are invited to still come.
10. **Connections are kept:** up to four, 100 emails over each, replaced when the server drops one.
11. **What isn't done:** no tracking pixels and no rewritten links, so nobody is told who read what. An organisation may send 2,000 of these emails in 24 hours (`HV_CANDIDATE_MAIL_PER_DAY`). The audit log has the count, the purpose and the text's name, never the words or the names.

## Consequences

- Measured on this PC against a local Mailpit, 200 emails took 176 s with a new connection for each, 2.8 s over one kept connection and 1.5 s over four. Nearly all of the 176 s is this server's 0.9 s before it greets a new connection; one that greets at once gains less, one that is far away and uses TLS gains about as much.
- The real run found what the tests with made-up answers had not: the web sent no `Idempotency-Key`, and Python wrote the long `List-Unsubscribe` value as an encoded word, which no mail program takes for a link. Both have tests now, the second on the bytes that leave.
- Neither provider was tried with a real account: the signature checks are tested with keys of our own and the documented message formats. A deployment has to set one up (`docs/runbooks/candidate-email.md`); until then "sent" is the last thing that is known, and only a refusal while sending is noticed.
- A gateway in front of the portal has to let `/api/v1/mail/preferences/*` through on the candidate host, as the local one does.
- The messages go with the candidate when they are deleted, and are in their data export. Nothing deletes them by age; the owner decides whether something should.
- Texts are plain, in the organisation's frame: no attachments, no pictures and no formatting. Replies go to the support address, not into Hirevion.
