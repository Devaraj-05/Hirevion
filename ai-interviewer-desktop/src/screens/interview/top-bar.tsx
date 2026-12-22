import { cn } from "@hirevion/ui";
import {
  Clock3,
  Lock,
  Mic,
  MonitorUp,
  RotateCw,
  ScanFace,
  Square,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import { announcement, clockTone } from "../../interview/countdown";
import { formatClock } from "../../interview/session";
import type { ChipKey, StatusChip } from "../../interview/status-chip";
import { Wordmark } from "../../ui/emblem";

const TONES = {
  normal: "",
  low: "clock-low",
  critical: "clock-critical",
} as const;

export interface StatusItem {
  key: "microphone" | "screen" | "face" | "session";
  /** What the item says, e.g. "Microphone: working": its tooltip and screen-reader text. */
  label: string;
}

/** What the app or the candidate is simply waiting for; the others are problems. */
const WAITING: readonly ChipKey[] = ["connecting", "reconnecting", "starting"];

/**
 * While something isn't working, words take the icons' place (C8-42): what is wrong, and how many
 * others are. Red "!" badges on small icons once said it, and a candidate couldn't tell whether
 * the interviewer could hear them. One chip that can shorten never widens the bar past the
 * window, as two written states did in November.
 */
function Chip({ chip, status }: { chip: StatusChip; status: StatusItem[] }) {
  const t = useTranslations("interview");
  const waiting = WAITING.includes(chip.key);
  const Icon = waiting ? RotateCw : TriangleAlert;
  const all = status.map(({ label }) => label).join(". ");
  return (
    <p className="status-chip" data-waiting={waiting || undefined} title={all}>
      <Icon aria-hidden className="size-4 flex-none" strokeWidth={2} />
      <span className="status-chip-text">{t(`chip.${chip.key}`)}</span>
      {chip.more > 0 ? (
        <span className="status-chip-more">{t("chip.more", { n: chip.more })}</span>
      ) : null}
      <span className="sr-only">. {all}</span>
    </p>
  );
}

const ICONS = { microphone: Mic, screen: MonitorUp, face: ScanFace, session: Lock } as const;

/**
 * The bar across the top (C8-12, owner's reference 2026-11-24; C8-42): a floating card with the
 * mark, the hiring company and the job, the microphone, screen and session (PRD §32), the time
 * left in its pill, and End interview, the screen's one destructive action.
 */
export function TopBar({
  titleId,
  title,
  company,
  job,
  status,
  chip,
  remaining,
  onEnd,
}: {
  titleId: string;
  /** The plain title, used when the company or job isn't known. */
  title: string;
  company?: string | undefined;
  job?: string | undefined;
  status: StatusItem[];
  /** What isn't working, or null: then the icons show. */
  chip: StatusChip | null;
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
      <Wordmark label={t("wordmark")} />
      <span aria-hidden className="top-bar-rule" />
      <h1 id={titleId} title={title} className="top-bar-title">
        {company && job
          ? t.rich("barTitleRich", {
              company,
              job,
              b: (chunks) => <span className="font-semibold">{chunks}</span>,
            })
          : title}
      </h1>
      {chip ? (
        <Chip chip={chip} status={status} />
      ) : (
        <ul className="top-bar-status" aria-label={t("health.title")}>
          {status.map(({ key, label }) => {
            const Icon = ICONS[key];
            return (
              <li key={key} title={label}>
                <span className="status-icon">
                  <Icon aria-hidden className="size-[1.05rem]" strokeWidth={1.75} />
                  <span aria-hidden className="status-dot bg-success" />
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
