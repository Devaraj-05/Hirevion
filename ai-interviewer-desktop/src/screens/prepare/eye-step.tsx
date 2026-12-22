import { useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import { clicked, eyeResult, NO_POINTS, withoutPoints } from "../../interview/eye-check";
import { type EyeCheck, eyeChecks } from "../../interview/eye-check-store";
import { startFaceOnCamera } from "../../interview/native-services";
import { commands } from "../../native/commands";
import { holdFullscreen } from "../../native/hold";
import { PillButton } from "../../ui/kit";
import { AFTER_CLICK_MS, ReadingWindow } from "../../vision/calibration";
import type { GazeReading } from "../../vision/gaze";

/** Where the five points are (C8-16, owner 2026-12-02): 1 top-left, 2 top-right, 3 bottom-right,
 * 4 bottom-left, 5 the centre; each 56 px across, 32 px from the edges. */
const PLACES = [
  "top-8 left-8",
  "top-8 right-8",
  "right-8 bottom-8",
  "bottom-8 left-8",
  "top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2",
] as const;

/** How long after a click a late reading of that moment is still waited for: the landmarker's
 * answers can trail the frame by a few hundred milliseconds on a busy computer. */
const LATE_READING_MS = 1_000;

/** Each new point takes the focus once, so the keyboard can do the check too. */
const takeFocus = (point: HTMLElement | null) => point?.focus();

/** What the stub's camera "sees" at each point (debug-only `HV_DESKTOP_STUB` or
 * `HV_DESKTOP_STUB_GAZE`): a candidate who looks at every point, as the phone preview's stub
 * picture shows a well-placed phone. */
const STUB_LOOKS: readonly GazeReading[] = [
  [1, -1],
  [-1, -1],
  [-1, 1],
  [1, 1],
  [0, 0],
].map(([h = 0, v = 0]) => ({ yaw: h * 0.12, pitch: 0.5 + v * 0.1, eyeX: 0, eyeY: 0 }));

/**
 * The last step before Start: the eye check. Its verdict isn't shown to the candidate; a failed
 * or skipped check is flagged for the recruiter, and the interview starts either way. It always
 * has a way out (owner, 2026-12-18; ADR-0104): a point missed twice is accepted and flagged, and
 * "Skip for now" (or Esc) leaves the check, which can still be done before Start.
 */
export function EyeStep({
  interviewId,
  onDone,
}: {
  interviewId: string;
  onDone: (skipped: boolean) => void;
}) {
  const t = useTranslations("prepare.eyes");
  const [running, setRunning] = useState(false);

  function finish(check: EyeCheck) {
    eyeChecks.save(interviewId, check);
    setRunning(false);
    onDone(check.reason === "skipped");
  }
  const skip = () => finish(withoutPoints("skipped", new Date().toISOString()));

  return (
    <div className="grid gap-3">
      <p className="max-w-[60ch] text-[0.92rem] text-muted-foreground leading-relaxed">
        {t("explain")}
      </p>
      <div className="flex flex-wrap gap-2">
        <PillButton onClick={() => setRunning(true)} disabled={running}>
          {t("begin")}
        </PillButton>
        <PillButton variant="quiet" onClick={skip} disabled={running}>
          {t("skip")}
        </PillButton>
      </div>
      {running ? <EyeCheckOverlay onFinished={finish} onSkip={skip} /> : null}
    </div>
  );
}

function EyeCheckOverlay({
  onFinished,
  onSkip,
}: {
  onFinished: (check: EyeCheck) => void;
  onSkip: () => void;
}) {
  const t = useTranslations("prepare.eyes");
  const id = useId();
  const [index, setIndex] = useState(0);
  const [ready, setReady] = useState(false);
  // What the last click came to, when it had no clear reading.
  const [miss, setMiss] = useState<"again" | "accepted" | null>(null);
  const [busy, setBusy] = useState(false);
  const readings = useRef(new ReadingWindow());
  // What the face module has handed over, for the log when a click finds nothing (numbers only).
  const seen = useRef({ readings: 0, noReading: 0, noFace: 0, faces: 0, lastAt: 0 });
  const points = useRef(NO_POINTS);
  const at = useRef(0);
  // Skipped or closed: a click still waiting for its reading must not finish the check.
  const closed = useRef(false);
  const finish = useRef(onFinished);
  finish.current = onFinished;

  // The whole screen, as in the interview: the corners are the same corners.
  useEffect(() => holdFullscreen(), []);

  const skip = useRef(onSkip);
  skip.current = onSkip;
  useEffect(() => {
    closed.current = false;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") skip.current();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      closed.current = true;
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  useEffect(() => {
    let stopped = false;
    const cleanup: (() => void)[] = [];
    // React can mount this twice in development: whatever the first mount opened is closed even
    // if it was still opening when the first cleanup ran.
    const keep = (stop: () => void) => {
      if (stopped) stop();
      else cleanup.push(stop);
    };
    const unavailable = () =>
      finish.current(withoutPoints("unavailable", new Date().toISOString()));
    void (async () => {
      const info = await commands.appInfo().catch(() => null);
      if (stopped) return;
      if (info?.canned_gaze) {
        const timer = window.setInterval(() => {
          readings.current.add(performance.now(), STUB_LOOKS[at.current] ?? null, 1);
        }, 50);
        keep(() => window.clearInterval(timer));
        setReady(true);
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ video: true });
        keep(() => {
          for (const track of stream.getTracks()) track.stop();
        });
        const camera = stream.getVideoTracks()[0];
        if (!camera) throw new Error("no camera");
        const face = await startFaceOnCamera(camera, {
          trackGaze: true,
          onGazeReading: (t, reading, faces) => {
            const counts = seen.current;
            counts.lastAt = t;
            if (faces === 0) counts.noFace += 1;
            else if (faces > 1) counts.faces += 1;
            else if (!reading) counts.noReading += 1;
            else counts.readings += 1;
            readings.current.add(t, reading, faces);
          },
          onWarning: (message) => {
            // Without the landmarker no reading can ever be taken: the check can't be done here.
            console.warn("eye check:", message);
            if (message.startsWith("gaze is off") && !stopped) unavailable();
          },
          onError: (message) => console.warn("eye check: face tracking:", message),
        });
        keep(() => face.stop());
        if (stopped) return;
        setReady(true);
      } catch (error) {
        console.warn("eye check: the camera or face tracking didn't start:", error);
        if (!stopped) unavailable();
      }
    })();
    return () => {
      stopped = true;
      for (const stop of cleanup.splice(0)) stop();
    };
  }, []);

  async function click() {
    if (busy || !ready) return;
    setBusy(true);
    const clickedAt = performance.now();
    await new Promise((resolve) => setTimeout(resolve, AFTER_CLICK_MS));
    let reading = readings.current.median(clickedAt);
    // A reading of the click's moment can arrive late: wait a little for it.
    while (!reading && performance.now() - clickedAt < LATE_READING_MS) {
      await new Promise((resolve) => setTimeout(resolve, 100));
      reading = readings.current.median(clickedAt);
    }
    if (closed.current) return;
    setBusy(false);
    if (!reading) {
      const counts = seen.current;
      console.warn(
        `eye check: no clear reading for point ${at.current + 1}: ${counts.readings} readings, ` +
          `${counts.noReading} without landmarks, ${counts.noFace} with no face, ` +
          `${counts.faces} with several faces; the last ${Math.round(clickedAt - counts.lastAt)} ms ` +
          "before the click",
      );
    }
    // The first miss keeps the point; the second accepts it, flagged (ADR-0104).
    points.current = clicked(points.current, reading);
    const { taken, misses } = points.current;
    setMiss(reading ? null : misses > 0 ? "again" : "accepted");
    if (taken.length < PLACES.length) {
      at.current = taken.length;
      setIndex(taken.length);
      return;
    }
    finish.current(eyeResult(taken, new Date().toISOString()));
  }

  const n = index + 1;
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby={`${id}-title`}
      className="fixed inset-0 z-[100] bg-background text-foreground"
    >
      <div className="absolute inset-x-0 top-[30%] mx-auto grid max-w-md justify-items-center gap-2 px-6 text-center">
        <h2 id={`${id}-title`} className="font-semibold text-[1.35rem] tracking-[-0.01em]">
          {t("title")}
        </h2>
        <p className="text-muted-foreground">{ready ? t("instruction") : t("starting")}</p>
        <p className="text-[0.85rem] text-muted-foreground tabular-nums">{t("progress", { n })}</p>
        <p role="status" aria-live="polite" className="min-h-6 text-[0.92rem] text-warning">
          {miss === "again" ? t("missed", { n }) : miss === "accepted" ? t("accepted", { n }) : ""}
        </p>
      </div>
      <div className="absolute inset-x-0 bottom-8 mx-auto grid w-fit max-w-[60vw] justify-items-center gap-2 text-center">
        <p className="text-[0.92rem] text-muted-foreground">{t("canStart")}</p>
        <PillButton variant="secondary" onClick={onSkip}>
          {t("skip")}
        </PillButton>
      </div>
      {ready ? (
        <button
          key={index}
          ref={takeFocus}
          type="button"
          onClick={() => void click()}
          aria-label={t("target", { n })}
          aria-busy={busy}
          className={`absolute ${PLACES[index]} grid size-14 place-items-center rounded-full bg-accent font-semibold text-white text-xl shadow-[var(--shadow-md)] outline-offset-4 transition-transform active:scale-95 focus-visible:outline-2 focus-visible:outline-[var(--ring)]`}
        >
          {n}
        </button>
      ) : null}
    </div>
  );
}
