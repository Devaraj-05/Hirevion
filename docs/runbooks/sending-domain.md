# The sending domain: SPF, DKIM and DMARC

Receiving servers look in DNS for proof that an email comes from the domain it names. Three records
give it. Without them invitations land in spam or are refused.

Check it at any time, with no email sent:

```bash
uv run hv domain-check                 # the domain in HV_MAIL_FROM
uv run hv domain-check example.com --selector s1
```

or in the web app under Settings → Email domain. Both name what is missing and the record to add.
Recruiters see a warning before they email several candidates while the domain isn't protected.

## What Gmail and Yahoo ask

| | Everybody | From 5,000 emails a day to Gmail |
|---|---|---|
| SPF and DKIM | one of them | both |
| DMARC | recommended | required, `p=none` is enough, and it must pass |
| From address | not at gmail.com | matches the domain of SPF or DKIM |
| Reverse DNS | the sending address has a name that leads back to it | the same |
| Spam reports | under 0.3% | the same |
| Unsubscribe | | one click, for marketing and subscribed email |

Sources: [Gmail](https://support.google.com/a/answer/81126),
[Yahoo](https://senders.yahooinc.com/best-practices/), read on 2026-12-23.

Set up all of it from the start. The count is for the whole domain, with every other system that
sends from it.

What Hirevion does by itself: messages from recruiters carry the one-click unsubscribe headers
(RFC 8058) and a visible link. Invitations, reminders and codes don't, because a candidate needs them.

## Before you begin

- Use a domain or subdomain of your own, such as `jobs@example.com`. Not an address at gmail.com.
- You need access to the domain's DNS, at whoever you registered it with.
- A changed record can take up to its time to live (often an hour) to be seen.

## Amazon SES

1. SES → Identities → create the **domain**. Leave Easy DKIM with 2048 bits. SES shows three CNAME
   records, `<token>._domainkey.example.com` → `<token>.dkim.amazonses.com`. Add all three.
2. Set `HV_MAIL_DKIM_SELECTORS` to the three tokens, with commas. SES makes them up for each domain,
   so the check can't guess them.
3. On the same page set a **custom MAIL FROM domain**, such as `mail.example.com`, and add its two records:
   `MX 10 feedback-smtp.<region>.amazonses.com` and `TXT "v=spf1 include:amazonses.com ~all"`.
   Set `HV_MAIL_RETURN_PATH_DOMAIN=mail.example.com`. Without this only DKIM counts for DMARC.
   ([Amazon's page](https://docs.aws.amazon.com/ses/latest/dg/mail-from.html))
4. Add the DMARC record, below.

## SendGrid

1. Settings → Sender Authentication → **Authenticate your domain**, with automated security on.
   Add the CNAME records it shows: one for the return address (`em…`), and `s1._domainkey` and `s2._domainkey`.
   ([SendGrid's page](https://www.twilio.com/docs/sendgrid/ui/account-and-settings/how-to-set-up-domain-authentication))
2. Set `HV_MAIL_RETURN_PATH_DOMAIN` to the name of the first one, such as `em1234.example.com`.
3. Add the DMARC record.

## Google Workspace

1. TXT for the domain: `v=spf1 include:_spf.google.com ~all`
   ([Google's page](https://knowledge.workspace.google.com/admin/security/set-up-spf)).
2. Admin console → Apps → Google Workspace → Gmail → **Authenticate email**: make a 2048-bit key, add the
   TXT record `google._domainkey`, then choose **Start authentication**.
3. Add the DMARC record.

## Microsoft 365

1. TXT for the domain: `v=spf1 include:spf.protection.outlook.com ~all`.
2. Defender portal → Email authentication → DKIM: turn it on for the domain and add the two CNAME
   records, `selector1._domainkey` and `selector2._domainkey`, as shown there
   ([Microsoft's page](https://learn.microsoft.com/en-us/defender-office-365/email-authentication-dkim-configure)).
3. Add the DMARC record.

## A mail server of your own

1. TXT for the domain: `v=spf1 mx ~all`, or `ip4:` and the address emails leave from.
2. Sign with DKIM (OpenDKIM, rspamd): a 2048-bit RSA key. Put its public half at
   `<selector>._domainkey.example.com` and the selector into `HV_MAIL_DKIM_SELECTORS`.
3. Ask whoever gave you the address for a PTR record with the server's name.
4. Send with TLS.
5. Add the DMARC record.

## DMARC, for all of them

1. Make a mailbox for the reports, such as `dmarc@example.com`.
2. TXT at `_dmarc.example.com`: `v=DMARC1; p=none; rua=mailto:dmarc@example.com`
3. Read the reports for two to four weeks. Every system that sends in your name should pass.
4. Change `p=none` to `p=quarantine`, and later to `p=reject`.

## Only one SPF record

A domain has one. If there is one already, add the `include:` to it, before `~all`. Two records count as
none. All together may take ten DNS look-ups; the check counts them.

## See it in a real email

`uv run hv mail-test <an address at Gmail>`, then open the email there → ⋮ → **Show original**. SPF, DKIM
and DMARC should each say PASS. This is the only way to see that emails are really signed.
