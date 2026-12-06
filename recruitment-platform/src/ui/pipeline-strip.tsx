import { cn } from "@hirevion/ui";
import { useFormatter, useTranslations } from "next-intl";

/** Where a job stands, from the API's job counts (C8-23, C8-24). */
export interface PipelineCounts {
  resumes: number;
  ranked: number;
  interviews: number;
  completed: number;
  selected: number;
}

const STAGES = [
  ["resumes", "resumes"],
  ["ranked", "ranked"],
  ["interviews", "scheduled"],
  ["completed", "completed"],
  ["selected", "selected"],
] as const;

/**
 * The job's pipeline: five counts on a hairline track that fills with the accent up to the
 * furthest stage the job has reached. It heads the job's page and, `compact`, each Jobs row;
 * a recruiter's page (C8-28) sums their jobs and names the group with `label`.
 */
export function PipelineStrip({
  counts,
  compact = false,
  label,
}: {
  counts: PipelineCounts;
  compact?: boolean;
  label?: string;
}) {
  const t = useTranslations("ui.pipeline");
  const format = useFormatter();
  const furthest = STAGES.reduce((last, [key], index) => (counts[key] > 0 ? index : last), -1);
  return (
    // A named group (the legend) around the counts, so a screen reader says what they are.
    <fieldset className="min-w-0">
      <legend className="sr-only">{label ?? t("label")}</legend>
      <dl className={cn("grid grid-cols-5", compact ? "w-[18.5rem] gap-1.5" : "gap-0")}>
        {STAGES.map(([key, label], index) => {
          const reached = index <= furthest;
          return (
            <div
              key={key}
              data-testid="pipeline-stage"
              data-reached={reached}
              className={cn("flex min-w-0 flex-col-reverse", compact ? "gap-0" : "gap-0.5")}
            >
              <dt
                className={cn(
                  "truncate text-muted-foreground",
                  compact ? "text-[0.6875rem] leading-4" : "text-xs",
                )}
              >
                {t(label)}
              </dt>
              <dd
                className={cn(
                  "tabular-nums",
                  compact
                    ? "font-medium text-[0.8125rem] leading-5"
                    : "font-semibold text-[1.375rem] leading-7 tracking-tight",
                  counts[key] === 0 && "text-muted-foreground",
                )}
              >
                {format.number(counts[key])}
              </dd>
              {compact ? (
                <span
                  aria-hidden
                  className={cn("mb-1 h-0.5 rounded-full", reached ? "bg-accent" : "bg-separator")}
                />
              ) : (
                <span aria-hidden className="mb-2 flex items-center">
                  <span
                    className={cn(
                      "size-2 shrink-0 rounded-full",
                      reached ? "bg-accent" : "border border-input bg-surface",
                    )}
                  />
                  {index < STAGES.length - 1 ? (
                    <span
                      className={cn(
                        "mx-1.5 h-px flex-1",
                        index < furthest ? "bg-accent" : "bg-separator",
                      )}
                    />
                  ) : null}
                </span>
              )}
            </div>
          );
        })}
      </dl>
    </fieldset>
  );
}
