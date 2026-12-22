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

## Results (23 December 2026)

| Case | Connection | Broken | Worst gap | Delay (worst) | Uploads |
|---|---|---|---|---|---|
| control | a perfect connection | 0% | 0 s | 42 ms (42 ms) | - |
| typical | Wi-Fi or 4G: 80 ms, 20 ms jitter, 1% lost | 0% | 0 s | 193 ms (204 ms) | - |
| poor | a weak signal: 300 ms, 80 ms jitter, 5% lost | 2.2% | 0.38 s | 528 ms (580 ms) | - |
| bad | 200 ms, 60 ms jitter, 10% lost | 11.8% | 0.5 s | 400 ms (446 ms) | - |
| very-bad | 150 ms, 50 ms jitter, 30% lost | 17.6% | 0.75 s | 330 ms (367 ms) | - |
| cap-256 | 256 kbps in all | 2.9% | 0.38 s | 233 ms (274 ms) | - |
| cap-64 | 64 kbps in all | 39% | 1.88 s | 2904 ms (2981 ms) | - |
| cap-32 | 32 kbps in all | 83.1% | 4 s | 4072 ms (4384 ms) | - |
| outage | a good connection that dies for 5 seconds | 26.5% | 4.25 s | 56 ms (102 ms) | - |
| up-control | a perfect connection, the candidate's voice | 4.4% | 0.38 s | 108 ms (149 ms) | - |
| up-5-voice | 5 Mbps upload (the least the interview asks for), voice alone | 5.1% | 0.75 s | 237 ms (398 ms) | - |
| up-5-full-speed | 5 Mbps upload, recordings uploading as fast as they can | 7.4% | 0.5 s | 941 ms (968 ms) | 4760 kbps |
| up-5-limited | 5 Mbps upload, recordings held to 2210 kbps as the app does | 0.7% | 0.25 s | 166 ms (228 ms) | 2251 kbps |
| up-2-voice | 2 Mbps upload (less than it asks for), voice alone | 0% | 0 s | 160 ms (160 ms) | - |
| up-2-full-speed | 2 Mbps upload, recordings uploading as fast as they can | 7.4% | 0.38 s | 764 ms (1032 ms) | 1815 kbps |
| up-2-limited | 2 Mbps upload, recordings held to 410 kbps as the app does | 0% | 0 s | 86 ms (118 ms) | 418 kbps |

What it shows:

- **The limit on uploads works.** With recordings uploading as fast as they can, the candidate's voice arrives almost a second late on 5 Mbps, and 0.8 s late on 2 Mbps. Held to the app's limit it arrives in under 0.2 s, as if nothing were uploading.
- **The interviewer is understood on ordinary bad connections:** Wi-Fi, 4G, a weak signal with 5% lost, or only 256 kbps. With 10% lost, about one quarter second in eight is damaged.
- **It isn't on very bad ones:** at 30% lost, or at 64 kbps and less, much of the voice is missing. The interview then says that the connection is poor, and repeats the question after a gap (ADR-0113).

One measurement of a case can be about 5 points off: a second run of this table gave 4.4% broken for `control` while tests ran on the same computer. Leave the computer alone while it measures, and trust the delays more than small differences in what is broken.

## What it doesn't say

- The router is a model. A real mobile network changes from second to second, and its loss comes in bursts.
- The uploads are held to the starting limit. The app also halves it when the voice suffers, which this command doesn't imitate; the rules for that have their own tests (`upload-limit.test.ts`).
- The live video isn't sent.
