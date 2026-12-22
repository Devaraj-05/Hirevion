# The voice on a slow connection

How well do the interviewer and the candidate hear each other when the connection is poor, and does the app's limit on recording uploads (ADR-0110) keep the voice whole? This command answers both on one computer, with Docker and no outside service.

```
uv run python tools/netcheck/run.py                                  # every case, about 8 minutes
uv run python tools/netcheck/run.py up-5-limited up-5-full-speed     # only these
uv run python tools/netcheck/run.py --list
```

The results are printed, and written to `.ci-local/netcheck/<time>.json` with a table beside it (`--out` for another folder).

## What it does

- It starts three containers of its own and removes them at the end: a LiveKit server, a target for uploads, and a router between those and this computer. All are named `hv-audit-net-*`, on ports 17980 to 17984. The local stack's LiveKit is not touched.
  - The media port (17982, UDP) listens on this computer's own network address, because Windows doesn't let WebRTC reach 127.0.0.1. Only someone with the key made for this run can join; the other ports are on 127.0.0.1. No packet leaves the computer.
- A generated voice (syllables with a moving pitch, no recording of a person) is published in a room, as the app or the interviewer would, and a second member of the room records what arrives.
- The router makes the connection bad with Linux's `tc netem`: delay, jitter, loss, and a rate with a queue behind it. Everything passes through the one router, so the voice and the uploads compete for it as they do at home.
- In the `-full-speed` cases two uploads run beside the voice as fast as they can, as before ADR-0110. In the `-limited` ones they are held to what the app allows on that connection, with the app's own pacing; a test compares the numbers with the app's code.

## How to read it

- **Broken:** the share of the voice, in quarter seconds, that can't be found in what arrived or came back too distorted. A listener hears it as a missing or garbled word.
- **Worst gap:** the longest broken stretch.
- **Delay:** how late the voice arrived, in the middle and at its worst (95th percentile), the codec's and the jitter buffer's time included.

A perfect connection gives the scale: what `control` breaks is the measurement's own error.

RESULTS_GO_HERE

## What it doesn't say

- The router is a model. A real mobile network changes from second to second, and its loss comes in bursts.
- The uploads are held to the starting limit. The app also halves it when the voice suffers, which this command doesn't imitate; the rules for that have their own tests (`upload-limit.test.ts`).
- The live video isn't sent.
