import { memo, type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import { BARS, bars, follow, level, voiced } from "../../interview/levels";
import { type Connection, type Speech, speechOf, speechWords } from "../../interview/speech";
import { type Line, type Subtitle, subtitles } from "../../interview/transcript";
import type { VoiceState } from "../../native/commands";

/**
 * Both voices, under the question (ADR-0104): who has the floor in words, a level meter that moves
 * with the real sound, and each side's newest words as captions (C8-14, owner 2026-12-02: "like
 * subtitles, no more scrolling"). It replaced a glowing sphere: a candidate needs to know "is it my
 * turn, and am I heard?", and two labelled rows answer that at a glance. The place never changes
 * size, so nothing above it moves while people talk.
 */
export function Voices({
  voice,
  connection,
  coding,
  lines,
  interviewer,
  microphone,
  candidateSpeaking: shownSpeaking,
}: {
  voice: VoiceState;
  connection: Connection;
  /** A coding question is open: the interviewer waits for the code. */
  coding: boolean;
  lines: Line[];
  interviewer: MediaStreamTrack | null;
  microphone: MediaStreamTrack | null;
  /** The gallery's way to show the candidate speaking without a microphone. */
  candidateSpeaking?: boolean | undefined;
}) {
  const t = useTranslations("interview.voices");
  const [heard, setHeard] = useState(false);
  const theirs = useRef<HTMLSpanElement>(null);
  const mine = useRef<HTMLSpanElement>(null);
  const onVoiced = useCallback((speaking: boolean) => setHeard(speaking), []);
  const speech = speechOf(voice, connection, shownSpeaking ?? heard);
  useMeters({ speech, interviewer, microphone, theirs, mine, onVoiced });

  // Paused, it waits for the candidate or for the person helping them, not for their code.
  const words = speechWords(speech, coding && voice !== "paused");
  const rows = subtitles(lines);
  return (
    <section className="voices" aria-label={t("title")}>
      <VoiceRow
        speaker="interviewer"
        name={t("interviewer")}
        state={t(`interviewerState.${words.interviewer}`)}
        live={speech === "speaking"}
        announce
        meter={theirs}
        words={rows.interviewer}
        empty={t("empty")}
      />
      <VoiceRow
        speaker="candidate"
        name={t("you")}
        state={t(`yourState.${words.candidate}`)}
        live={speech === "candidate" || speech === "listening"}
        meter={mine}
        words={rows.candidate}
        empty={t("yourEmpty")}
      />
    </section>
  );
}

function VoiceRow({
  speaker,
  name,
  state,
  live,
  announce = false,
  meter,
  words,
  empty,
}: {
  speaker: Line["speaker"];
  name: string;
  state: string;
  /** This side has the floor. */
  live: boolean;
  announce?: boolean;
  meter: RefObject<HTMLSpanElement | null>;
  words: Subtitle | null;
  empty: string;
}) {
  return (
    <div className="voice" data-speaker={speaker} data-live={live}>
      <div className="voice-who">
        <Meter ref={meter} />
        <span className="voice-name">{name}</span>
        <span className="voice-state" aria-live={announce ? "polite" : undefined}>
          {state}
        </span>
      </div>
      <p className="voice-words" data-final={words?.final ?? false}>
        <span>{words?.text ?? empty}</span>
      </p>
    </div>
  );
}

const Meter = memo(function Meter({ ref }: { ref: RefObject<HTMLSpanElement | null> }) {
  return (
    <span ref={ref} className="meter" aria-hidden>
      {Array.from({ length: BARS }, (_, n) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: a fixed row of bars.
        <span key={n} />
      ))}
    </span>
  );
});

function draw(meter: HTMLElement | null, value: number) {
  if (!meter) return;
  bars(value).forEach((height, n) => {
    const bar = meter.children[n] as HTMLElement | undefined;
    if (bar) bar.style.transform = `scaleY(${height})`;
  });
}

/**
 * Drives both meters from the real sound: the interviewer's voice and the candidate's microphone,
 * read every frame from Web Audio analysers and set straight on the bars' transforms, only when
 * they change, outside React's render (perf, 2026-11-24). The candidate's meter moves whenever the
 * microphone hears them, so they can see they are heard. `onVoiced` reports when they start and
 * stop speaking.
 */
function useMeters({
  speech,
  interviewer,
  microphone,
  theirs,
  mine,
  onVoiced,
}: {
  speech: Speech;
  interviewer: MediaStreamTrack | null;
  microphone: MediaStreamTrack | null;
  theirs: RefObject<HTMLSpanElement | null>;
  mine: RefObject<HTMLSpanElement | null>;
  onVoiced: (speaking: boolean) => void;
}) {
  const current = useRef(speech);
  current.current = speech;

  useEffect(() => {
    if ((!interviewer && !microphone) || typeof AudioContext === "undefined") return;
    const context = new AudioContext();
    void context.resume().catch(() => undefined);
    const listen = (track: MediaStreamTrack | null) => {
      if (!track) return null;
      const source = context.createMediaStreamSource(new MediaStream([track]));
      const analyser = context.createAnalyser();
      analyser.fftSize = 512;
      analyser.smoothingTimeConstant = 0;
      source.connect(analyser);
      return { source, analyser, data: new Uint8Array(analyser.fftSize) };
    };
    const voice = listen(interviewer);
    const mic = listen(microphone);
    const read = (from: typeof voice) => {
      if (!from) return 0;
      from.analyser.getByteTimeDomainData(from.data);
      return level(from.data);
    };
    const still = window.matchMedia("(prefers-reduced-motion: reduce)");
    // Only a visible change is written: an unchanged value still costs a style pass.
    const writer = (meter: RefObject<HTMLSpanElement | null>) => {
      let written = "";
      return (value: number) => {
        const next = (still.matches ? 0 : value).toFixed(2);
        if (next === written) return;
        written = next;
        draw(meter.current, Number(next));
      };
    };
    const writeTheirs = writer(theirs);
    const writeMine = writer(mine);
    let spoken = 0;
    let heard = 0;
    let speaking = false;
    let last = performance.now();
    let frame = requestAnimationFrame(function tick(now) {
      const elapsed = now - last;
      last = now;
      heard = follow(heard, read(mic), elapsed, 60);
      const nowSpeaking = voiced(heard, speaking);
      if (nowSpeaking !== speaking) {
        speaking = nowSpeaking;
        onVoiced(speaking);
      }
      spoken = follow(spoken, current.current === "speaking" ? read(voice) : 0, elapsed);
      writeTheirs(spoken);
      writeMine(heard);
      frame = requestAnimationFrame(tick);
    });
    const [their, my] = [theirs.current, mine.current];
    return () => {
      cancelAnimationFrame(frame);
      voice?.source.disconnect();
      mic?.source.disconnect();
      draw(their, 0);
      draw(my, 0);
      if (speaking) onVoiced(false);
      void context.close().catch(() => undefined);
    };
  }, [interviewer, microphone, theirs, mine, onVoiced]);
}
