# ADR-0153: Text messages to candidates

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 113
- **For whoever sets it up:** [docs/runbooks/text-messages.md](../../runbooks/text-messages.md).

## Context

- Candidates miss emails: an invitation in the spam folder is a missed interview. A text reaches the phone, but texts cost money, are regulated, and annoy people who never asked for them.
- India's phone companies deliver an SMS only when the company, the sender's name and the very words were registered on their DLT platform ([AWS's guide to it](https://docs.aws.amazon.com/sms-voice/latest/userguide/registrations-sms-senderid-india-register.html)). WhatsApp takes approved templates only, except in the 24 hours after somebody wrote to us ([Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages)).

## Decision

- **Only who agreed.** A candidate agrees in their portal, for SMS and WhatsApp separately, to words that are kept with the time. The number is proved with a six-digit code; until then only that code goes to it (three an hour, five tries, ten minutes). No recruiter can turn texts on for somebody.
- **Stopping is one step** in the portal, or STOP and words like it as an answer, and holds at once, for waiting texts too. A provider that says "this number opted out" counts the same. It is checked when a text is written and again when it is sent.
- **Beside the email, never instead of it.** One text for one thing: WhatsApp if they agreed to it and it can go there, else SMS.
- **Seven fixed texts:** the code, an invitation, a reminder, a booking, a change, "somebody answered your call for help", and "you have an email about this job". They hold a job title and a time at most: never a score, a result, a password or a link that signs in. Because they are fixed they can be approved, and the settings page shows each as the DLT platform, MSG91 and WhatsApp want it.
- **Not at night:** eight to nine in the evening where the candidate is (the interview's time zone). What would come too late then isn't sent. Only the code and the answer to a call for help go at any hour.
- **Three providers behind one interface:** Twilio (SMS, WhatsApp), MSG91 (SMS in India) and Meta's WhatsApp Cloud API. Each organisation has its own account and keys; the keys are sealed like the integrations' (ADR-0064) and the page only says which are there.
- **India's numbers are settings, and without them nothing goes to +91** by SMS; the same for WhatsApp without a template.
- **Never twice.** A text is claimed, sent, then written down. It is tried again only when it surely wasn't taken (no connection, "too many"); a lost answer ends as failed.
- **Reports are believed for their signature:** Twilio's and Meta's own, and for MSG91, which signs nothing, a secret header we choose. The organisation is in the address and its own key checks the signature, so a report can't touch another organisation.
- **The price is entered by the administrator** (Twilio reports it later, the others never), counted for each SMS part, and shown for the month. A limit for 24 hours stops a mistake from becoming a bill.
- **What is kept:** texts for 180 days, the agreement as long as the candidate; both are in the candidate's own copy and go with their data (ADR-0056). A code is sealed until it is sent, then only its hash is left.

## Consequences

- Nothing is sent before an account, a registration and approvals exist at a provider. That takes money and, in India, days or weeks; the code can't shorten it.
- Tested against stand-ins that answer and sign as the providers' documentation says (Twilio's published example of a signature is one of the tests). No real provider has been called.
- The texts are English in both languages. Another language is another set of approved templates.
- Twilio needs a number that can receive to pass STOP on. A sender's name can't be answered, so those texts don't offer it; the portal always can.
- Delivery on the free words of WhatsApp's 24 hours isn't offered to recruiters: there is no chat.
