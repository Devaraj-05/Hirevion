import { Button, buttonVariants, Input, Label, NativeSelect } from "@hirevion/ui";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useDay, useJobLine } from "./facts";
import { filterQuery, one, type SearchParams } from "./query";
import type { CareersPage } from "./server";

/** The open jobs, and a plain form to narrow them: it works without the page's script. */
export function JobList({ page, params }: { page: CareersPage; params: SearchParams }) {
  const t = useTranslations("careers.list");
  const jobs = useTranslations("jobs");
  const day = useDay(page.organization.timezone);
  const line = useJobLine();
  const base = `/careers/${page.organization.slug}`;
  const asked = filterQuery(params);
  const { filters } = page;
  const any = { value: "", label: t("any") };
  const plain = (values: readonly string[]) => [
    any,
    ...values.map((value) => ({ value, label: value })),
  ];
  // A choice of one narrows nothing, so it isn't offered.
  const selects = [
    { name: "location", label: t("location"), options: plain(filters.locations) },
    { name: "department", label: t("department"), options: plain(filters.departments) },
    {
      name: "employment_type",
      label: t("employmentType"),
      options: [
        any,
        ...filters.employment_types.map((value) => ({
          value,
          label: jobs(`employmentTypes.${value}`),
        })),
      ],
    },
    {
      name: "work_model",
      label: t("workModel"),
      options: [
        any,
        ...filters.work_models.map((value) => ({ value, label: jobs(`workModels.${value}`) })),
      ],
    },
  ].filter((select) => select.options.length > 2 || one(params, select.name));

  return (
    <div className="grid gap-6">
      {asked || page.total > 1 ? (
        <search>
          <form
            action={base}
            aria-label={t("narrow")}
            className="surface-card grid items-end gap-3 p-4 sm:grid-cols-2 lg:grid-cols-3"
          >
            <div className="grid gap-1.5">
              <Label htmlFor="jobs-q">{t("search")}</Label>
              <Input id="jobs-q" name="q" type="search" defaultValue={one(params, "q")} />
            </div>
            {selects.map((select) => (
              <div key={select.name} className="grid gap-1.5">
                <Label htmlFor={`jobs-${select.name}`}>{select.label}</Label>
                <NativeSelect
                  id={`jobs-${select.name}`}
                  name={select.name}
                  options={select.options}
                  defaultValue={one(params, select.name)}
                />
              </div>
            ))}
            <div className="flex items-center gap-2">
              <Button type="submit">{t("show")}</Button>
              {asked ? (
                <Link href={base} className={buttonVariants({ variant: "ghost" })}>
                  {t("clear")}
                </Link>
              ) : null}
            </div>
          </form>
        </search>
      ) : null}
      <section aria-labelledby="open-jobs" className="grid gap-3">
        <h2 id="open-jobs" className="font-semibold text-[1.0625rem]">
          {t("found", { count: page.total })}
        </h2>
        {page.jobs.length === 0 ? (
          <p className="text-muted-foreground">{asked ? t("noMatch") : t("none")}</p>
        ) : (
          <ul className="surface-card divide-y divide-border">
            {page.jobs.map((job) => (
              <li key={job.id} className="relative grid gap-1 px-5 py-4 hover:bg-surface-muted">
                <h3 className="font-semibold">
                  <Link
                    href={`${base}/jobs/${job.id}`}
                    prefetch={false}
                    className="text-accent after:absolute after:inset-0 hover:underline"
                  >
                    {job.title}
                  </Link>
                </h3>
                <p className="text-sm">{line(job)}</p>
                <p className="text-muted-foreground text-xs">
                  {t("posted", { date: day(job.posted_at) })}
                  {job.closes_on ? ` · ${t("closes", { date: day(job.closes_on) })}` : null}
                </p>
              </li>
            ))}
          </ul>
        )}
        {page.next_cursor || one(params, "cursor") ? (
          <nav className="flex flex-wrap gap-2">
            {one(params, "cursor") ? (
              <Link
                href={asked ? `${base}?${asked}` : base}
                className={buttonVariants({ variant: "ghost" })}
              >
                {t("first")}
              </Link>
            ) : null}
            {page.next_cursor ? (
              <Link
                href={`${base}?${filterQuery(params, page.next_cursor)}`}
                className={buttonVariants({ variant: "secondary" })}
              >
                {t("more")}
              </Link>
            ) : null}
          </nav>
        ) : null}
      </section>
    </div>
  );
}
