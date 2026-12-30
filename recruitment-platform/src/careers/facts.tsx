import { useFormatter, useTranslations } from "next-intl";
import type { CareersJob } from "./server";

type Job = CareersJob["job"];

/** The day of a moment where the organisation is, or a day as the API gives it (`2026-12-31`). */
export function useDay(timeZone: string): (value: string) => string {
  const format = useFormatter();
  return (value) => {
    const moment = value.includes("T");
    return format.dateTime(new Date(moment ? value : `${value}T12:00:00Z`), {
      day: "numeric",
      month: "long",
      year: "numeric",
      timeZone: moment ? timeZone : "UTC",
    });
  };
}

/** Where, how and for whom one works, in one line. */
export function useJobLine(): (job: Job) => string {
  const t = useTranslations("jobs");
  return (job) =>
    [
      job.location,
      job.work_model ? t(`workModels.${job.work_model}`) : null,
      t(`employmentTypes.${job.employment_type}`),
      job.department,
    ]
      .filter(Boolean)
      .join(" · ");
}

function useSalary(): (salary: NonNullable<CareersJob["salary"]>) => string | null {
  const t = useTranslations("careers.job");
  const format = useFormatter();
  return ({ minimum, maximum, currency }) => {
    const money = (value: number) =>
      format.number(value, { style: "currency", currency, maximumFractionDigits: 0 });
    if (minimum !== null && maximum !== null) return `${money(minimum)} – ${money(maximum)}`;
    if (minimum !== null) return t("salaryFrom", { amount: money(minimum) });
    return maximum !== null ? t("salaryTo", { amount: money(maximum) }) : null;
  };
}

/** The facts beside a job's description. */
export function JobFacts({ page }: { page: CareersJob }) {
  const t = useTranslations("careers");
  const jobs = useTranslations("jobs");
  const format = useFormatter();
  const day = useDay(page.organization.timezone);
  const salary = useSalary();
  const { job, experience_min: min, experience_max: max } = page;
  const years = (value: number) => format.number(value, { maximumFractionDigits: 1 });
  const experience =
    min !== null && max !== null
      ? t("job.years", { min: years(min), max: years(max) })
      : min !== null
        ? t("job.yearsFrom", { min: years(min) })
        : max !== null
          ? t("job.yearsTo", { max: years(max) })
          : null;
  const facts: [string, string | null][] = [
    [t("list.location"), job.location],
    [t("list.workModel"), job.work_model ? jobs(`workModels.${job.work_model}`) : null],
    [t("list.employmentType"), jobs(`employmentTypes.${job.employment_type}`)],
    [t("list.department"), job.department],
    [t("job.experience"), experience],
    [t("job.salary"), page.salary ? salary(page.salary) : null],
  ];
  return (
    <section aria-labelledby="facts" className="surface-card p-5">
      <h2 id="facts" className="font-semibold text-[1.0625rem]">
        {t("job.facts")}
      </h2>
      <dl className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {facts
          .filter((fact): fact is [string, string] => Boolean(fact[1]))
          .map(([term, value]) => (
            <div key={term} className="grid gap-0.5">
              <dt className="text-muted-foreground text-xs">{term}</dt>
              <dd className="font-medium text-sm">{value}</dd>
            </div>
          ))}
      </dl>
      <p className="mt-4 text-muted-foreground text-sm">
        {t("list.posted", { date: day(job.posted_at) })}
        {job.closes_on ? ` · ${t("list.closes", { date: day(job.closes_on) })}` : null}
      </p>
    </section>
  );
}
