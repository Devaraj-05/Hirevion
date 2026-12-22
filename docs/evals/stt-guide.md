# Measuring speech recognition with your own recordings

`uv run hv eval-stt` counts how many words and technical terms the interview's recogniser gets wrong, for people who sound like our candidates. No public test set holds technical answers in Indian English, and a generated voice proves nothing about real ones, so the recordings have to be made. This page says how.

**Nothing has been measured yet.** Until it has, nobody should say how accurate the interview's transcripts are.

| Date | Speakers | Answers | Words wrong | Technical terms wrong | Worst group | Report |
|---|---|---|---|---|---|---|
| - | - | - | - | - | - | - |

## What is measured

- **Words wrong:** words written wrong, missed or invented, over the words said (word error rate). Capitals, punctuation, "um", `twenty five` or 25, `organise` or `organize`, and `node js` or `Node.js` are not errors.
- **Technical terms wrong:** of the terms said, those written as something else or missed. `Vue` written as `view` is wrong, because the evaluator reads the text.
- **Terms nobody said:** the recogniser is told the job's skills, and could hear them where they weren't said.
- Deepgram is measured with the job's key terms and without, and ElevenLabs (the backup) as it is. Each hears the recording at the speed of speech, with the interview's own settings.
- Results are given for each region, gender, microphone and noise, each with a 95% range.

The marks to reach, with the reason for each, are in [`stt_marks.yaml`](../../tools/voice_bench/src/hirevion_voice_bench/stt_marks.yaml).

## Who to record

At least 20 adults, about 30 minutes each. Try for:

- at least 4 regions, with 3 or more people each: for example Tamil Nadu, Andhra Pradesh and Telangana, Karnataka, Maharashtra, Punjab and Delhi, West Bengal;
- about as many women as men;
- the microphones candidates have: the laptop's own, wired earphones, a cheap Bluetooth headset;
- a quiet room for most, and a fan, traffic or a family next door for some.

**Only adults who have signed first.** Never a real candidate, and never an interview's recordings. Use this sheet:

> **Agreement to be recorded**
>
> I agree that Hirevion records my voice while I read or answer interview questions, to measure how well its speech recognition understands people.
>
> - The recordings are sent to Deepgram and ElevenLabs, who turn them into text. They are used for nothing else and are not published.
> - They are kept until ____________ (at most 12 months) and then deleted.
> - My name is kept only on this sheet. The recordings carry a number.
> - Giving my region, my gender or anything else about me is up to me.
> - I can change my mind at any time, without a reason, and my recordings are deleted within 7 days: ____________ (contact).
>
> I am 18 or older. Name, date, signature: ____________

## Recording

1. Give each person the [reading script](stt-reading-script.md) and a number, such as `s07`.
2. They record each answer on the computer they would use for an interview, with any recorder, and name the files by the answer's number: `01.wav`, `02.wav` (also `.m4a`, `.mp3`, `.webm`).
3. **Their own words matter more than the script.** People read more clearly than they talk. Ask each person two or three questions from their own work, record the answers, and write down exactly what they said, with every "actually" and every false start. A second person checks what was written.

## The folder

Keep it in `.ci-local/` or outside the repository. Recordings never go into git.

```
.ci-local/stt-set/
  set.json
  s07/01.wav
  s07/02.wav
  s07/own-1.wav
```

```json
{
  "speakers": [
    {
      "id": "s07",
      "consent": "Agreed on paper on 5 January 2027, sheet 7",
      "region": "Tamil Nadu",
      "gender": "woman",
      "microphone": "laptop",
      "noise": "fan"
    }
  ],
  "answers": [
    {
      "speaker": "s07",
      "file": "s07/own-1.wav",
      "transcript": "So we were actually using Go for that service, not Java",
      "skills": ["Go", "Java", "Docker"],
      "terms": ["Go"]
    }
  ]
}
```

The script's answers are found by their file names. `answers` holds the others: `skills` are the job's, which the recogniser is told; `terms` are technical words in the answer that are ordinary words elsewhere (`Go`, `REST`, `Spring`).

## Measuring

```bash
uv run hv eval-stt --set .ci-local/stt-set            # how long and what it costs; nothing is sent
uv run hv eval-stt --set .ci-local/stt-set --yes --report docs/evals/2027-01-stt.md
```

It runs at the speed of speech, four recordings at a time. What each vendor wrote is kept in the set's `heard` folder, so measuring again costs only what is new. Delete that folder together with the recordings.

Add a row to the table above, also when a mark is missed.
