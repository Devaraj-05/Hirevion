import { useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import { type EyeCheck, eyeChecks } from "../../interview/eye-check-store";
import { startFaceOnCamera } from "../../interview/native-services";
import { commands } from "../../native/commands";
import { holdFullscreen } from "../../native/hold";
import { PillButton } from "../../ui/kit";
import { AFTER_CLICK_MS, judge, ReadingWindow } from "../../vision/calibration";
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

/** What the stub's camera "sees" at each point (debug-only `HV_DESKTOP_STUB`): a candidate who
 * looks at every point, as the phone preview's stub picture shows a well-placed phone. */
const STUB_LOOKS: readonly GazeReading[] = [
  [1, -1],
  [-1, -1],
  [-1, 1],
  [1, 1],
  [0, 0],
].map(([h = 0, v = 0]) => ({ yaw: h * 0.12, pitch: 0.5 + v * 0.1, eyeX: 0, eyeY: 0 }));

/**
 * The last step before Start: the eye check. It is taken once; its verdict isn't shown to the
 * candidate. A failed check is flagged for the recruiter, and the interview starts either way.
 */
export function EyeStep({ interviewId, onDone }: { interviewId: string; onDone: () => void }) {
  const t = useTranslations("prepare.eyes");
  const [running, setRunning] = useState(false);
  const [finished, setFinished] = useState(false);

  if (finished) return <p className="text-[0.92rem] text-muted-foreground">{t("summary")}</p>;
  return (
    <div className="grid gap-3">
      <p className="max-w-[60ch] text-[0.92rem] text-muted-foreground leading-relaxed">
        {t("explain")}
      </p>
      <PillButton className="w-fit" onClick={() => setRunning(true)} disabled={running}>
        {t("begin")}
      </PillButton>
      {running ? (
        <EyeCheckOverlay
          onFinished={(check) => {
            eyeChecks.save(interviewId, check);
            setRunning(false);
            setFinished(true);
            onDone();
          }}
        />
      ) : null}
    </div>
  );
}

function EyeCheckOverlay({ onFinished }: { onFinished: (check: EyeCheck) => void }) {
  const t = useTranslations("prepare.eyes");
  const id = useId();
  const [index, setIndex] = useState(0);
  const [ready, setReady] = useState(false);
  const [missed, setMissed] = useState(false);
  const [busy, setBusy] = useState(false);
  const readings = useRef(new ReadingWindow());
  const taken = useRef<GazeReading[]>([]);
  const at = useRef(0);
  const finish = useRef(onFinished);
  finish.current = onFinished;

  // The whole screen, as in the interview: the corners are the same corners.
  useEffect(() => holdFullscreen(), []);

  useEffect(() => {
    let stopped = false;
    const cleanup: (() => void)[] = [];
    const unavailable = () =>
      finish.current({
        verdict: "failed",
        reason: "unavailable",
        corners: null,
        centre: null,
        at: new Date().toISOString(),
      });
    void (async () => {
      const info = await commands.appInfo().catch(() => null);
      if (stopped) return;
      if (info?.stub) {
        const timer = window.setInterval(() => {
          readings.current.add(performance.now(), STUB_LOOKS[at.current] ?? null, 1);
        }, 50);
        cleanup.push(() => window.clearInterval(timer));
        setReady(true);
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ video: true });
        const camera = stream.getVideoTracks()[0];
        cleanup.push(() => {
          for (const track of stream.getTracks()) track.stop();
        });
        if (!camera) throw new Error("no camera");
        const face = await startFaceOnCamera(camera, {
          trackGaze: true,
          onGazeReading: (t, reading, faces) => readings.current.add(t, reading, faces),
        });
        cleanup.push(() => face.stop());
        if (stopped) return;
        setReady(true);
      } catch {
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
    const reading = readings.current.median(clickedAt);
    setBusy(false);
    if (!reading) {
      // Only a clear reading counts: the same point stays (owner: "capture 5 clicks perfectly").
      setMissed(true);
      return;
    }
    setMissed(false);
    taken.current.push(reading);
    if (taken.current.length < PLACES.length) {
      at.current = taken.current.length;
      setIndex(taken.current.length);
      return;
    }
    const [topLeft, topRight, bottomRight, bottomLeft, centre] = taken.current as [
      GazeReading,
      GazeReading,
      GazeReading,
      GazeReading,
      GazeReading,
    ];
    const corners = { topLeft, topRight, bottomRight, bottomLeft };
    finish.current({ ...judge(corners, centre), corners, centre, at: new Date().toISOString() });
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
        <p role="status" aria-live="polite" className="min-h-6 text-[0.92rem] text-danger">
          {missed ? t("missed", { n }) : ""}
        </p>
      </div>
      {ready ? (
        <button
          key={index}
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
