# Text and WhatsApp messages

How to turn on texts to candidates (ADR-0153). Without this, everything works by email alone.

You need an account at a provider, which costs money, and approvals that take time. Hirevion needs `HV_INTEGRATIONS_KEY` to be set, because the provider's keys are sealed with it.

All of it is entered in **Settings → Text messages** (permission "manage integrations"; it asks for your password). The page shows every text word for word, ready to copy into the provider's form.

## SMS in India

1. Register your company as a *principal entity* on one operator's DLT platform (Jio, Airtel, Vi or BSNL). You get a 19-digit entity ID. The operator asks for company papers and a fee.
2. Register a *header*, the six letters people see as the sender. Choose the kind for service messages.
3. Register each text from the page as a *service* template, exactly as shown, `{#var#}` included. Each gets a 19-digit template ID.
4. Link the entity to your provider there, as its telemarketer. The provider's help says which name to choose.
5. Enter the entity ID, the header and each template ID in the settings.

Changing one word, or the company's name in the texts, needs a new registration.

**With MSG91:** make a template (flow) for each text with the words under "Text to enter at MSG91", and enter its ID too. For reports, add a webhook with the address on the page and a header `x-hirevion-secret` holding a long random secret of your own; enter the same secret in the settings.

**With Twilio:** give it the same DLT registration, and use a Messaging Service or your header as the sender.

## SMS elsewhere

Twilio with a number is enough. In the United States the number must be registered first (A2P 10DLC, or verification for a toll-free number); Twilio's console leads through it.

Enter the address on the page as the webhook for *incoming messages* of the number or Messaging Service. That is how STOP reaches Hirevion. Delivery reports need no setting.

## WhatsApp

1. In Meta's developer dashboard make an app with WhatsApp, add your number and verify the business. (Or do it through Twilio.)
2. Make a template for each text, category *Utility*; for the code, *Authentication*. Use the words under "Text for the WhatsApp template". Meta writes an authentication text itself and adds a button to copy the code.
3. Enter each template's name and language (Twilio: its Content SID).
4. Make a system user with a token that doesn't expire. Enter the token, the app secret, the phone number ID and a verify token you make up.
5. In the app, under *Webhooks*, enter the address on the page and the same verify token. Meta asks for it at once, so save the settings here first. Subscribe to `messages`.

## Check that it works

1. Enter the prices and a low limit for a day, turn it on, and save.
2. Sign in to the portal as a test candidate with your own number, agree under **Text messages**, and give the code that comes.
3. Assign an interview to that candidate. The text and what became of it are on the interview's page, under the emails.
4. Answer STOP. The page says that the candidate gets no more texts.

## When a text doesn't go

The interview's page gives the reason.

| It says | What to do |
|---|---|
| The provider refused your organisation's keys | Enter the keys again |
| The provider or the phone company refused it | Look up the code beside it in the provider's documentation. In India it is mostly a text that differs from its DLT template |
| The provider's answer got lost | Look in the provider's own log. It isn't sent again, so nobody gets it twice |
| The limit for a day was reached | Raise it in the settings |
| The server couldn't read the keys | `HV_INTEGRATIONS_KEY` changed: enter the keys again |

A text that is missing altogether: the candidate didn't agree, or the text has no approval yet for their number (the badges beside each text in the settings).

## Reports don't arrive

The addresses start with the web app's address, and the server's proxy passes `/api/` on to the API. They must be open to the internet: a provider can't sign in.
