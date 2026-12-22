import { cn } from "@hirevion/ui";
import { type ReactNode, useEffect, useId, useRef } from "react";
import { useTranslations } from "use-intl";
import type { StepId, StepState } from "../../prepare/steps";
import { Icon, type IconName } from "../../ui/icons";

export interface RailStep {
  id: StepId;
  state: StepState;
  title: string;
  /** What was done, once it is. */
  summary: string;
}

/** Every step at a glance, down the side (ADR-0104): what is done and how it went, what to do now,
 * and what is left. Five stacked cards that folded and unfolded moved the page under the
 * candidate's hands. */
export function StepRail({ steps }: { steps: RailStep[] }) {
  const t = useTranslations("prepare");
  return (
    <ol className="grid" aria-label={t("steps")}>
      {steps.map(({ id, state, title, summary }, index) => (
        <li
          key={id}
          aria-current={state === "active" ? "step" : undefined}
          className={cn(
            "grid grid-cols-[1.5rem_minmax(0,1fr)] gap-x-3 rounded-[4px] px-3 py-2.5",
            state === "active" && "bg-accent-subtle",
          )}
        >
          <span
            aria-hidden
            className={cn(
              "grid size-6 place-items-center rounded-full font-semibold text-[0.85rem] tabular-nums",
              state === "active" && "bg-accent text-accent-foreground",
              state === "locked" && "border border-input text-muted-foreground",
            )}
          >
            {state === "done" ? (
              <Icon name="CheckCircle" className="size-6 text-success" />
            ) : (
              index + 1
            )}
          </span>
          <span className="grid min-w-0">
            <span
              className={cn(
                state === "active" && "font-semibold text-accent-subtle-foreground",
                state === "locked" && "text-muted-foreground",
              )}
            >
              <span className="sr-only">
                {t("stepLabel", { number: index + 1, state: t(`state.${state}`) })}{" "}
              </span>
              {title}
            </span>
            {state === "done" ? (
              <span className="text-[0.87rem] text-muted-foreground leading-snug">{summary}</span>
            ) : null}
          </span>
        </li>
      ))}
    </ol>
  );
}

/** The step to do now. Its heading takes the focus when it opens, so a screen reader and the
 * keyboard start where the page now is. */
export function StepPane({
  title,
  lead,
  focus,
  children,
}: {
  title: string;
  lead: string;
  /** Not on the page's first step: the page itself just opened. */
  focus: boolean;
  children: ReactNode;
}) {
  const id = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const move = useRef(focus);
  useEffect(() => {
    if (move.current) heading.current?.focus();
  }, []);
  return (
    <section aria-labelledby={id} className="fade-in grid gap-6">
      <header className="grid gap-1.5">
        <h2
          id={id}
          ref={heading}
          tabIndex={-1}
          className="font-semibold text-[1.45rem] leading-tight tracking-[-0.01em] outline-none"
        >
          {title}
        </h2>
        <p className="max-w-[62ch] text-muted-foreground">{lead}</p>
      </header>
      {children}
    </section>
  );
}

type Tone = "pass" | "warn" | "fail" | "pending";
const RESULTS: Record<Tone, { icon: IconName; colour: string }> = {
  pass: { icon: "CheckCircle", colour: "text-success" },
  warn: { icon: "Warning", colour: "text-warning" },
  fail: { icon: "ErrorCircle", colour: "text-danger" },
  pending: { icon: "Clock", colour: "text-muted-foreground" },
};

/** A check's result as a line: its name, and how it went in a word (C8-42). */
export function ResultLine({
  tone,
  label,
  word,
  detail,
}: {
  tone: Tone;
  label: string;
  word: string;
  detail?: string | null;
}) {
  const { icon, colour } = RESULTS[tone];
  return (
    <li className="grid min-w-0 grid-cols-[1.25rem_minmax(0,1fr)_auto] gap-x-3 border-border border-b py-2.5">
      <Icon name={icon} className={cn("mt-0.5", colour)} />
      <span className="font-medium">{label}</span>
      <span className={cn("text-[0.93rem]", colour)}>{word}</span>
      {detail ? (
        <span className="col-start-2 col-end-4 text-[0.9rem] text-muted-foreground leading-snug">
          {detail}
        </span>
      ) : null}
    </li>
  );
}

/** Scrolls what just appeared into view. */
export function bringIntoView(element: HTMLElement | null): void {
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  element?.scrollIntoView({ block: "nearest", behavior: reduce ? "auto" : "smooth" });
}
