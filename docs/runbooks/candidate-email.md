# Emails to candidates: setting up a mail provider

Every email leaves through one SMTP account (`HV_SMTP_*`). This page is about the way back: how
Hirevion learns that an email arrived, bounced or was marked as spam
([ADR-0121](../architecture/adr/0121-emails-to-candidates-and-what-became-of-them.md)).

Without any of this, emails go out and an address that the mail server refuses at once is noticed.
What bounces later isn't.

Whichever you choose, the sending domain needs SPF, DKIM and DMARC records, or the emails land in spam:
see [sending-domain.md](sending-domain.md), and check them with `uv run hv domain-check`.

## Amazon SES

1. In SES, make a configuration set. Add an event destination of the type **SNS** for the events
   *Delivery*, *Bounce*, *Complaint* and *Delivery delay*. Leave open and click tracking off.
2. In SNS, open that topic and add an **HTTPS** subscription to
   `https://<your API host>/api/v1/mail/events/ses`. Hirevion confirms it by itself.
3. Set `HV_MAIL_EVENTS=ses`, `HV_SES_TOPIC_ARN=<the topic's ARN>` and
   `HV_SES_CONFIGURATION_SET=<its name>`, and restart the API.

Do step 3 before step 2, or the confirmation is refused.

## SendGrid

1. Under Settings, Mail Settings, **Event Webhook**: the address is
   `https://<your API host>/api/v1/mail/events/sendgrid`; choose *Delivered*, *Deferred*,
   *Bounced*, *Dropped* and *Spam reports*.
2. Turn on **Signed Event Webhook** and copy the verification key. It is a public key, not a secret.
3. Set `HV_MAIL_EVENTS=sendgrid` and `HV_SENDGRID_WEBHOOK_KEY=<the key>`, and restart the API.
4. Leave SendGrid's own subscription tracking, open tracking and click tracking off.

## Any other mail server

Give failed emails a mailbox of their own and let Hirevion read it:

- `HV_MAIL_BOUNCE_ADDRESS=bounces@example.com`: where servers return what they couldn't deliver.
- `HV_BOUNCE_POP3_HOST`, `HV_BOUNCE_POP3_PORT` (995), `HV_BOUNCE_POP3_USERNAME`,
  `HV_BOUNCE_POP3_PASSWORD`: read once a minute, and **emptied**. Use a mailbox nobody else uses.

Or post each returned message to `/api/v1/mail/events/bounce-message` from a rule on the mail server,
with the header `X-Hirevion-Signature`: the HMAC-SHA256 of the posted bytes under
`HV_MAIL_EVENTS_SECRET`, in hex.

## Checking it

1. `uv run hv mail-test <your address>`: does an email arrive?
2. Email a made-up candidate whose address doesn't exist at a domain of your own. The candidate's page
   should say "Bounced", with what the server said, within a minute or two.
3. Correct the address there, and send again.

## The gateway

The page behind "No more emails like this one" is on the candidate host. Its gateway must let
`/api/v1/mail/preferences/*` through, beside `/api/v1/portal/*`
(see `infrastructure/local/caddy/Caddyfile`).
