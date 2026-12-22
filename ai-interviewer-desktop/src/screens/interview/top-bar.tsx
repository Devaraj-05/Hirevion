import { useEffect, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import type { SupportContact } from "../../checks/app-list";
import { announcement, clockTone } from "../../interview/countdown";
import { formatClock } from "../../interview/session";
import type { ChipKey, StatusChip } from "../../interview/status-chip";
import { Mark } from "../../ui/brand";
import { HelpButton } from "../../ui/help";
import { Icon } from "../../ui/icons";
import { Button } from "../../ui/kit";

/** What the app or the candidate is simply waiting for; the others are problems. */
const WAITING: readonly ChipKey[] = ["connecting", "reconnecting", "starting"];

/** What isn't working, in words, and how many other things aren't (C8-42). One chip that can
 * shorten never widens the bar past the window, as two written states did in November. */
function Chip({ chip }: { chip: StatusChip }) {
  const t = useTranslations("interview");
  const waiting = WAITING.includes(chip.key);
  return (
    <p className="status-chip" data-waiting={waiting || undefined}>
      <Icon name={waiting ? "ArrowSync" : "Warning"} className="size-[1.15rem] flex-none" />
      <span className="status-chip-text">{t(`chip.${chip.key}`)}</span>
      {chip.more > 0 ? (
        <span className="status-chip-more">{t("chip.more", { n: chip.more })}</span>
      ) : null}
    </p>
  );
}

/**
 * The bar across the top (C8-12, C8-42, ADR-0104): the hiring company and the job, what isn't
 * working (only when something isn't), help, the time left, and End interview, outlined: the solid
 * red is in the question that follows it.
 */
export function TopBar({
  titleId,
  title,
  company,
  job,
  chip,
  remaining,
  support,
  onEnd,
}: {
  titleId: string;
  /** The plain title, used when the company or job isn't known. */
  title: string;
  company?: string | undefined;
  job?: string | undefined;
  /** What isn't working, or null. */
  chip: StatusChip | null;
  remaining: number;
  support: SupportContact | null;
  onEnd: () => void;
}) {
  const t = useTranslations("interview");
  // Screen readers hear the time only at five minutes and at one, never every second.
  const previous = useRef(remaining);
  const [said, setSaid] = useState("");
  useEffect(() => {
    const minutes = announcement(previous.current, remaining);
    previous.current = remaining;
    if (minutes) setSaid(t("minutesLeft", { minutes }));
  }, [remaining, t]);

  return (
    <header className="bar">
      <Mark />
      <h1 id={titleId} title={title} className="bar-title">
        {company && job ? (
          <>
            <span className="font-semibold">{job}</span>
            <span className="text-muted-foreground"> {t("atCompany", { company })}</span>
          </>
        ) : (
          title
        )}
      </h1>
      {chip ? <Chip chip={chip} /> : null}
      <HelpButton support={support} interview compact />
      <p className="clock" data-tone={clockTone(remaining)}>
        <span>{t("timeLeft")}</span> <time>{formatClock(remaining)}</time>
      </p>
      <span className="sr-only" aria-live="polite">
        {said}
      </span>
      <Button variant="danger-outline" onClick={onEnd}>
        {t("end")}
      </Button>
    </header>
  );
}
