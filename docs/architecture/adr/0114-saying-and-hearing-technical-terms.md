# ADR-0114: Saying technical terms right, and measuring how well people are heard

- **Status:** Accepted (C9, audit items Q20 and Q23)
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)

## Context

- The voice had 31 respelled terms, and it now speaks with two vendors (ADR-0113). A term cut in two by the end of a text chunk was missed. Nobody had listened to whether the terms are said right.
- Speech recognition was never measured. No public set has technical answers in Indian English, and a generated voice proves nothing about people.
- ElevenLabs' documentation doesn't list `eleven_flash_v2_5` among the models that take phoneme tags. Deepgram's Aura takes inline phonetic notation of its own, which ElevenLabs would read aloud.

## Decision

1. **Plain respelling, in one data file** (`engine/pronunciation.yaml`): the one thing both voices take. 459 terms: 310 are respelled, and 149 that a voice should know are sent as written, to be checked by ear.
   - A word that is only a term in capitals (`REST`, `SOAP`, `IT`) is matched only so. The others match in any capitals.
   - Rules cover what no list can hold: complexity (`O(n log n)`), versions (`Python 3.12`), names from code (`useEffect`, `package.json`), and people's names typed in capitals.
   - Captions keep the written form.
2. **`Pronouncer` works on text as it arrives.** Only a term that isn't finished is held back. The engine sends whole sentences, so nothing waits.
3. **A person judges the voice.** `hv voice-sheet` makes a page with every term in an interviewer's sentence. Two people mark it separately, and the tool gives the share said right, their agreement and Cohen's kappa. Terms both find wrong get the respelling they typed. The mark is 98%.
4. **`hv eval-stt` measures the recogniser on our own recordings:** words wrong, technical terms wrong and terms nobody said, for each vendor, with key terms and without, by region, gender, microphone and noise.
   - A recording without the speaker's written consent isn't used.
   - Ranges are drawn over speakers, because one person's answers go wrong together.
   - Generated voices can test the tool. Their report says so and gives no verdict.
   - The marks and their reasons are in `stt_marks.yaml`, set before anything was measured. One of them is that no group may have more than five points more words wrong than the average.
5. **Both tools say the price first** and send nothing without `--yes`. What a vendor returned is kept, so only what is new is paid for.

## Consequences

- Neither has been run with people yet. `docs/evals/voice-terms.md` and `docs/evals/stt-guide.md` hold empty tables that say so. The owner has to find two listeners, and 20 speakers for about 30 minutes each.
- A respelling suits one voice better than another. When the interviewer's voice changes, make the sheet again.
- The respelled text is a little longer than the written one, and ElevenLabs charges by the character.
