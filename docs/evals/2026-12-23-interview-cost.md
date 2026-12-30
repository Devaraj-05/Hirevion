# What one interview costs: a worked example

**About $1.00 for a 30-minute interview, of which about half is an estimate.** This is arithmetic on the platform's own price list (version 2026-12-23), with synthetic amounts. No model, voice or call was paid for. Real figures need the owner's invoices.

## The interview

An invented 30-minute interview: 14 spoken questions, the screen, camera and conversation recorded, no phone as a third camera, 90 days of retention. The dev profile's models.

| Part | Used | Where the amount comes from | Price | Cost |
|---|---|---|---|---|
| Preparing the questions | 8,314 tokens | the mean of 12 interviews in the mock run of 2026-12-22 | estimate | $0.0018 |
| Following the answers | 30,100 tokens | assumed: 2,000 in and 150 out for each of 14 answers | estimate | $0.0009 |
| Evaluation | 5,180 tokens | the mean of 70 scorings in the mock run of 2026-12-22 | estimate | $0.0011 |
| Interviewer's voice | 5,600 characters | assumed: 400 for each question and its reply | ElevenLabs' list price | $0.2240 |
| Hearing the candidate | 30 minutes | the interview's length | Deepgram's list price | $0.2430 |
| Call | 60 minutes (two sides) | the interview's length | estimate | $0.3300 |
| Recording | 30 minutes | the interview's length | estimate | $0.1500 |
| Keeping the files | 1.98 GB-months | assumed: 685 MB kept for 90 days | estimate | $0.0396 |
| **Total** | | | **$0.52 of it estimated** | **$0.99** |

At 90 rupees to the dollar (an invented rate) that is ₹89.

## What it says

- **Speech is the largest real bill**: $0.47 of the $0.99, at the vendors' own prices.
- **The AI's text is under half a cent** with these models. NVIDIA publishes no price, so this uses OpenRouter's for the same models. The mock counts tokens but doesn't think: a reasoning model also bills its thinking, which can be several times more.
- **The call and recording are what LiveKit Cloud would ask.** The platform runs LiveKit itself, so the real cost is its servers, spread over the interviews held.

In the product nothing is assumed: tokens, characters, minutes and file sizes are taken from what each interview used. Only prices can be estimates, and each part says when its price is one.

## Making it real

Put the prices from the invoices into `HV_AI_PRICES` (docs/architecture/adr/0138-the-cost-of-every-ai-call-and-interview.md), hold one live interview, and compare its cost on the Evaluation page with what the vendors' dashboards show for that hour.
