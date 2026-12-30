# ADR-0161: An interview is held in a language pack: English and Hindi

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 59
- **Wire format:** [interview-session.md](../../api/contracts/interview-session.md), "Briefing" and the entry of 2026-12-23

## Context

- The interviewer spoke only English, and its sentences and patterns were spread over the engine.
- Hindi in Indian software teams is mixed: Hindi sentences with English technical words. The voice, the hearing and the judging all have to take that mix.
- What the vendors offer (their pages, read 2026-12-23):
  - ElevenLabs `eleven_flash_v2_5` speaks Hindi (`language_code: hi`) and [doesn't write out numbers](https://elevenlabs.io/docs/overview/models).
  - Deepgram's Aura voices [have no Hindi](https://developers.deepgram.com/docs/tts-models); its Flux voices [have fourteen](https://developers.deepgram.com/docs/flux-tts/voices).
  - Deepgram nova-3 with `language=multi` [follows a speaker who mixes Hindi and English](https://developers.deepgram.com/docs/multilingual-code-switching) and takes [key terms](https://developers.deepgram.com/docs/keyterm).
  - OpenAI's older speech models [end on 6 January 2027](https://developers.openai.com/api/docs/guides/text-to-speech), so they are no backup.

## Decision

- **A pack holds everything that belongs to a language** (`hirevion_core/interview_languages`): every sentence, what is recognised in the candidate's words, how it is written and counted, the voices, the hearing, and what the prompts are told. A sentence or pattern that is missing stops the pack from being made, so nothing falls back to English in the middle of an interview. A test reads the engine and fails on a spoken English sentence outside a pack.
- **`interviews.locale` is the one place that says it** (`hi-IN`, else the organisation's own). The template has a usual language and whether the candidate may change it; the recruiter sets both when scheduling. The recruiter can change it until the interview starts, the candidate too where allowed. Both are in the audit log.
- **The questions are translated, not written again,** always from the original, at the same difficulty, with technical words in English. The plan keeps its version, so an approval stands. A recruiter's edit starts a new original.
- **Voice:** the owner's ElevenLabs voice, with a Deepgram Flux Hindi voice behind it. **Hearing:** nova-3 `multi`, with ElevenLabs Scribe behind it. Numbers are written in Hindi words before they are spoken.
- **Requests are recognised by the script they are written in,** not by the interview's language, because people mix the two. "Can we do this in Hindi please?" in an English interview gets a kind, honest answer: this one is in English, and an answer isn't judged by its language.
- **Answers are judged by what they say.** The original words stay the evidence, checked against the transcript as before. An English translation stands beside them, marked as one, on the page and in the report; it is never checked as evidence. An answer in English makes the same request as before, so earlier scores stay comparable.
- **Rules that weigh words read Hindi word for word into English first** (`gloss`), so there is one table of meanings. The first comparison showed this was unfair: Hindi's extra small words made an answer count as longer, and "मैंने measure किया" wasn't seen as something the candidate did. The reading was corrected, not the test.
- **The app follows the interview,** never Windows: from the page before the interview to the last one it is in the interview's language. Hindi uses Windows' own Nirmala UI and taller lines.

## Consequences

- **Not measured with a real model or a real voice.** The calibration test shows that the same scripted answers score within one point of ten per dimension, and half a point overall, on the mock grader. It proves the pipeline, not a model. Before Hindi is used for real decisions: `hv eval-interviews --live` on a set in both languages, which a Hindi speaker has to write.
- **No native speaker has checked the Hindi yet:** [the sheet](../../languages/hindi-review.md) is ready. A lawyer should read the Hindi consent notice.
- Emails (except the line that names the language), the portal, the phone's camera page and the legal policies stay in English in a Hindi interview.
- Hearing two languages costs about $0.0091 a minute, against $0.0081 for English alone with the same options.
- Another language is another pack: [localisation.md](../../localisation.md) has the steps.
