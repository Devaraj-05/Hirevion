import { cn } from "@hirevion/ui";
import { Clock3, Lock, Mic, MonitorUp, ScanFace, Square, TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import { announcement, clockTone } from "../../interview/countdown";
import type { Health } from "../../interview/health";
import { formatClock } from "../../interview/session";
import { Wordmark } from "../../ui/emblem";

const TONES = {
  normal: "",
  low: "clock-low",
  critical: "clock-critical",
} as const;

export interface StatusItem {
  key: "microphone" | "screen" | "face" | "session";
  health: Health;
  /** What the item says, e.g. "Microphone: working": its tooltip and screen-reader text. */
  label: string;
}

/** Each state has its own shape as well as its colour (never colour alone): a dot when it
 * works, a ring while it starts. A problem isn't drawn here: it replaces the icons with words. */
function StatusBadge({ health }: { health: Health }) {
  return (
    <span
      aria-hidden
      className={cn("status-dot", health === "ok" ? "bg-success" : "status-ring")}
    />
  );
}

const ICONS = { microphone: Mic, screen: MonitorUp, face: ScanFace, session: Lock } as const;

/**
 * The bar across the top (C8-12, owner's reference 2026-11-24): a floating card with the mark and
 * "AI INTERVIEW", the candidate and the job, the microphone, screen and session (PRD §32), the
 * time left in its pill, and End Interview, the screen's one destructive action. When something
 * is wrong, one chip in words takes the icons' place (ADR-0104); what to do about it is written
 * under the bar.
 */
export function TopBar({
  titleId,
  title,
  name,
  job,
  status,
  problem,
  remaining,
  onEnd,
}: {
  titleId: string;
  /** The plain title, used when the name or job isn't known. */
  title: string;
  name?: string | undefined;
  job?: string | undefined;
  status: StatusItem[];
  /** What is wrong, in a few words; null when everything works or is starting. */
  problem: string | null;
  remaining: number;
  onEnd: () => void;
}) {
  const t = useTranslations("interview");
  const tone = clockTone(remaining);
  // Screen readers hear the time only at five minutes and at one, never every second.
  const previous = useRef(remaining);
  const [said, setSaid] = useState("");
  useEffect(() => {
    const minutes = announcement(previous.current, remaining);
    previous.current = remaining;
    if (minutes) setSaid(t("minutesLeft", { minutes }));
  }, [remaining, t]);

  return (
    <header className="top-bar">
      <Wordmark label={t("wordmark")} className="max-md:[&>.wordmark]:sr-only" />
      <span aria-hidden className="top-bar-rule" />
      <h1 id={titleId} title={title} className="top-bar-title">
        {name && job
          ? t.rich("barTitleRich", {
              name,
              job,
              b: (chunks) => <span className="font-semibold">{chunks}</span>,
            })
          : title}
      </h1>
      {problem ? (
        <p className="problem-chip">
          <TriangleAlert aria-hidden className="size-4 shrink-0" strokeWidth={2} />
          {problem}
        </p>
      ) : (
        <ul className="top-bar-status" aria-label={t("health.title")}>
          {status.map(({ key, health, label }) => {
            const Icon = ICONS[key];
            return (
              <li key={key} title={label} data-health={health}>
                <span className="status-icon">
                  <Icon aria-hidden className="size-[1.05rem]" strokeWidth={1.75} />
                  <StatusBadge health={health} />
                </span>
                <span className="sr-only">{label}</span>
              </li>
            );
          })}
        </ul>
      )}
      <p className={cn("clock", TONES[tone])} data-tone={tone}>
        <Clock3 aria-hidden className="size-5" strokeWidth={1.75} />
        <span className="sr-only">{t("timeLeft")} </span>
        <time>{formatClock(remaining)}</time>
      </p>
      <span className="sr-only" aria-live="polite">
        {said}
      </span>
      <button type="button" className="end-button" onClick={onEnd}>
        <Square aria-hidden className="size-3.5 fill-current" strokeWidth={0} />
        {t("end")}
      </button>
    </header>
  );
}
