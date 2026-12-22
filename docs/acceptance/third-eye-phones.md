# The phone camera on real phones: test script

One pass per phone, about 20 minutes. Automated tests cover the page in WebKit, Chromium and
Firefox, and real video in Chromium and Firefox (`docs/runbooks/local-dev.md`, "The phone page's
browser tests"). They can't cover what only a phone has: its real cameras, its permission sheet, a
real call, its own screen lock, and any video at all on an iPhone.

**Phones:** at least one iPhone (iOS 16.4 or later, Safari) and one Android phone (Chrome). Add an
older Android phone if there is one.

**Before you start**

1. Set up the tunnel and the API as in `docs/runbooks/local-dev.md`, "Real pairing through the
   API", and start `hv worker`.
2. Schedule an interview with the second camera required, using a made-up candidate. Film only
   yourself or someone who agreed.
3. Sign in to the desktop app as that candidate and go to the second camera step. Keep the phone
   on the same Wi-Fi.

**Steps.** Write Pass, or what happened instead.

| # | Do this | The phone should | The computer should | iPhone | Android |
|---|---|---|---|---|---|
| 1 | Scan the QR code with the phone's own camera app and open the link | show "Place this phone" and the job's name | show the phone as linked within 5 s | | |
| 2 | Tap **Start camera**, then refuse the camera | say how to allow it on this phone, in words that match its settings | still wait for the camera | | |
| 3 | Allow the camera in the settings as told, and come back | start by itself, or after **Try again**, with no new code | show the live picture | | |
| 4 | Stand the phone as the drawing shows | film with the back camera, sideways, and ask to be turned when upright | show you, your hands, the desk and the screen | | |
| 5 | Tap **Use the front camera**, then **Use the back camera** | switch each time | show the new picture within 5 s | | |
| 6 | Leave it alone for 5 minutes | keep its screen on (or say that it may turn off) | keep the picture | | |
| 7 | Lock the phone for 20 s, then unlock it | say "Paused", then go live by itself | say the second camera stopped, then that it's back | | |
| 8 | Call the phone. Answer, talk for 20 s, hang up | say something else is using the camera, then go live by itself | the same as step 7 | | |
| 9 | Switch the phone's Wi-Fi off for 30 s (mobile data off too), then on | say "Reconnecting", then go live by itself | the same as step 7 | | |
| 10 | Reload the page | go live again without a new code | show the picture again | | |
| 11 | Scan the same code with a second phone | (second phone) say the code was already used | keep the first phone's picture | | |
| 12 | Leave a new code on the screen until it runs out, then scan it | say the code has expired | offer a new code, which works | | |
| 13 | Run the interview for 20 minutes, then end it | say the interview is over, with the camera off | finish as usual | | |
| 14 | Open the interview's review page | | play the phone's recording in step with the camera, with nothing recorded where the phone was away | | |

**Also write down:** phone model and system version, browser version, "Paired in" from
**Connection details** (budget: 60 s), how warm the phone was after step 13, and its battery use.

**If a step fails:** note the time, take a picture of the phone's screen with nothing personal on
it, and keep the interview's id. Then report the step number with the phone's model.

**Result**

| Phone | System and browser | Date | Tester | Passed | Open |
|---|---|---|---|---|---|
| | | | | | |
