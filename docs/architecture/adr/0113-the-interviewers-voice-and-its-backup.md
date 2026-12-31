# ADR-0113: The interviewer's voice, its backup, and how fast it replies

- **Status:** Accepted (C9, audit items Q21, Q22 and Q160); amends ADR-0002 (Deepgram for all speech) and ADR-0005 (the voice pipeline)
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the owner chose ElevenLabs' "Monika Sogam" (English) as the interviewer's voice on 2026-12-22. The product audit found no second vendor for speech, nothing said after a gap in the connection, and slow replies.

## Context

- Deepgram did all speech. When it couldn't be reached, the interview stopped.
- The live run of 2026-11-15 had half of its replies start within 1.5 s and the slowest one in twenty after 5.9 s, against a target of 2.5 s. The slow ones waited for Deepgram's final transcript, which came 4 to 8 s late.
- The AI SDK closes an idle connection after 5 s. Answers are longer than that, so every answer's analysis first opened a new connection: three round trips.
- The analysis could take 4 s, and the follow-up's wording another 3 s after it.
- The desktop tells the agent about a gap in the sound (ADR-0110), and the agent ignored it.

## Decision

1. **ElevenLabs speaks, and Deepgram's Aura takes over when it can't** (`speech.py`). LiveKit's fallback adapter switches within the same sentence when nothing has been heard yet, and goes back when ElevenLabs answers again.
   - The model is Flash v2.5, the fastest, at 24 kHz, the same as Aura's.
   - A vendor that hasn't answered in 4 s is given up. There is no second try with the same one: that would be silence.
   - Without `ELEVENLABS_API_KEY`, Aura speaks alone, as before.
   - **A voice that breaks off in the middle** can't be continued by the other vendor. The interviewer says so and asks the question again.
2. **Deepgram listens, and ElevenLabs' Scribe v2 Realtime takes over when it can't.** Deepgram stays first because it takes the job's own terms and tells speakers apart. Scribe does neither, so no second voice is reported while it listens.
3. **A vendor's trouble is ours.** It is logged with the reason in plain words, never with what was being said, and counted in `hv.speech.vendor`. Nothing is recorded about the candidate. When both vendors are down the desktop shows that the interviewer can't be heard.
4. **What is used is recorded** for the vendor that served, every five minutes and at the end, as AI calls of the interview with their cost (`interview.voice`, `interview.hearing`). Until now live speech wasn't in the AI costs at all.
5. **After a gap in the connection** the interviewer acts on the desktop's `audio_gap`, or on LiveKit's own view of the connection (`gaps.py`):
   - if it was speaking, it says that again;
   - if the candidate was, it tells them what they said is kept, and to carry on;
   - if nobody was, it says nothing. One drop is answered once.
   - The seconds lost are added to the question's time limit, at most 120 for one question. The report comes from the candidate's computer, so it can do nothing else: it isn't evidence and never reaches a score.
6. **Every step of a reply has a budget** (`engine/pace.py`), and each is measured (`hv.voice.latency` by `stage`):

   | Step | Budget | When it is over |
   |---|---|---|
   | Final transcript | 1.0 s after the silence and after the last new word | the words heard so far are the answer; what the final transcript adds joins it later, without cutting off the question |
   | First sound | 2.5 s after the last word | the target itself |
   | The last of an answer's several final transcripts | none: the pipeline ends the turn with the ones it has | the words of the last one, as heard so far, are added to the answer when the turn ends; what it adds joins later, in the same way (2026-12-31) |
   | Live analysis | 3.5 s | the rules' own look at the answer picks the next question |
   | Analysis and follow-up together | 4.5 s, the follow-up at least 1 s | the prepared follow-up is asked |

   Scores don't change: the live analysis only picks the next question, and every answer is judged in full after the interview.
7. **The connection to the AI vendor stays open** for five minutes, and is opened when the candidate starts to speak, by a request that isn't billed.
8. **The reply path can be measured without a vendor:** `uv run hv-voice-bench --simulate` runs the product's own waiting parts against simulated vendors and fails when a budget doesn't hold. `uv run hv voice-check` says one sentence with the real voice (at most 120 characters), and `uv run hv doctor` checks the key and the voice without using credits.

## Measured

**Simulated vendors**, 200 answers, with the delays the live run measured (one transcript in ten 4 to 8 s late, one AI call in twenty stalling). Seconds, median / slowest one in twenty:

| Step | Before | Now |
|---|---|---|
| First sound after an answer | 1.08 / 5.75 | 1.08 / 1.53 |
| Live analysis | 1.78 / 4.00 | 1.01 / 3.49 |
| Next question decided | 2.26 / 4.79 | 1.55 / 4.17 |

These show how the reply path deals with slow vendors. They don't measure the vendors or the network: that needs a live run (`uv run hv-voice-bench --turns 20`), which uses credits.

## Consequences

- **The interviewer's words go to ElevenLabs,** the candidate's first name among them, and the candidate's voice too while the backup listens. ElevenLabs keeps what it processes unless the plan is an enterprise one with zero retention (`HV_ELEVENLABS_ZERO_RETENTION=true`). Before real candidates are interviewed the owner needs an agreement with ElevenLabs that matches the privacy policy, or `HV_STT_BACKUP=none` and Aura's voice. The privacy policy (a draft) names both vendors.
- List prices, 22 December 2026: Flash v2.5 $0.04 for 1,000 characters (Aura $0.03), so an interviewer who speaks 6,000 characters costs about $0.24 before the plan's credits.
- While ElevenLabs is down, LiveKit tries it again beside each sentence. A try that succeeds costs that sentence's characters twice.
- The recogniser finishes a long answer in parts. Until 2026-12-31 only an answer whose *first* part was late was looked after. When the last part was late, the answer went on without it, and the next question was cut off and asked again when it came. The load test of interviews at once found it.
- An answer taken from the words heard so far can miss its last words for a moment. The next question is then chosen without them; the transcript and the scores have them.
