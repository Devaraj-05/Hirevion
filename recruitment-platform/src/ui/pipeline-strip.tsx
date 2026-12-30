import { cn } from "@hirevion/ui";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";

/** Where a job stands, from the API's job counts (C8-23, C8-24). */
export interface PipelineCounts {
  resumes: number;
  ranked: number;
  interviews: number;
  completed: number;
  selected: number;
}

const STAGES = ["resumes", "ranked", "interviews", "completed", "selected"] as const;

/**
 * The job's pipeline: five counts on a hairline track. A stage takes the accent only when
 * somebody is in it, and the track joins two such neighbours, so a 0 never looks reached. It
 * heads the job's page, where `links` open the place each count comes from, and, `compact`, each
 * Jobs row; a recruiter's page (C8-28) sums their jobs and names the group with `label`.
 */
export function PipelineStrip({
  counts,
  compact = false,
  label,
  links = {},
}: {
  counts: PipelineCounts;
  compact?: boolean;
  label?: string;
  links?: Partial<Record<keyof PipelineCounts, string>>;
}) {
  const t = useTranslations("ui.pipeline");
  const format = useFormatter();
  return (
    // A named group (the legend) around the counts, so a screen reader says what they are.
    <fieldset className="min-w-0">
      <legend className="sr-only">{label ?? t("label")}</legend>
      <dl className={cn("grid grid-cols-5", compact ? "w-[20rem] gap-1" : "gap-0")}>
        {STAGES.map((stage, index) => {
          const filled = counts[stage] > 0;
          const next = STAGES[index + 1];
          const count = format.number(counts[stage]);
          const href = links[stage];
          return (
            <div
              key={stage}
              data-testid="pipeline-stage"
              data-filled={filled}
              className={cn(
                "flex min-w-0 flex-col-reverse",
                compact ? "gap-0" : "gap-0.5",
                href && "group relative",
              )}
            >
              <dt
                className={cn(
                  "truncate text-muted-foreground",
                  compact ? "text-xs leading-4" : "text-xs",
                  href && "transition-colors group-hover:text-accent",
                )}
              >
                {t(stage)}
              </dt>
              <dd
                className={cn(
                  "tabular-nums",
                  compact
                    ? "font-medium text-[0.8125rem] leading-5"
                    : "font-semibold text-[1.375rem] leading-7 tracking-tight",
                  !filled && "text-muted-foreground",
                )}
              >
                {href ? (
                  // The link covers its whole stage, so the count, the dot and the word open it.
                  <Link
                    href={href}
                    aria-label={t("open", { stage: t(stage), count })}
                    className="transition-colors after:absolute after:-inset-x-2 after:-inset-y-1.5 after:rounded-lg focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-ring group-hover:text-accent"
                  >
                    {count}
                  </Link>
                ) : (
                  count
                )}
              </dd>
              {compact ? (
                <span
                  aria-hidden
                  className={cn("mb-1 h-0.5 rounded-full", filled ? "bg-accent" : "bg-separator")}
                />
              ) : (
                <span aria-hidden className="mb-2 flex items-center">
                  <span
                    className={cn(
                      "size-2 shrink-0 rounded-full",
                      filled ? "bg-accent" : "border border-input bg-surface",
                    )}
                  />
                  {next ? (
                    <span
                      className={cn(
                        "mx-1.5 h-px flex-1",
                        filled && counts[next] > 0 ? "bg-accent" : "bg-separator",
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
