"use client";

import {
  Badge,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  KpiTile,
  TableScroll,
} from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useFormatter, useTranslations } from "next-intl";
import { type ReactNode, useId } from "react";
import { dashboardQuery } from "@/dashboard/dashboard-figures";
import { QueryFailed } from "@/data/query-failed";
import {
  type AnalyticsKpi,
  type AnalyticsSummary,
  analyticsKeys,
  type ExportTable,
  exportHref,
  getAnalytics,
} from "./api";

/**
 * The analytics page (A6 SP-21; PRD §73, §74, §106): the dashboard's filters, then the figures.
 * Every chart is a list of labelled bars whose words and numbers are the chart itself, or comes
 * with a table, so nothing is shown only as a shape or a colour (WCAG 1.1.1, 1.4.1).
 */
export function AnalyticsFigures({ live, canExport }: { live: boolean; canExport: boolean }) {
  const t = useTranslations("analytics");
  const params = useSearchParams();
  const query = dashboardQuery(new URLSearchParams(params.toString()));
  const result = useQuery({
    queryKey: [...analyticsKeys.all, query],
    queryFn: () => getAnalytics(query),
    enabled: live,
  });
  if (result.isError) return <QueryFailed onRetry={() => void result.refetch()} />;
  if (!result.data) {
    return (
      <p className="text-muted-foreground text-sm" role="status">
        {live ? t("loading") : t("noData")}
      </p>
    );
  }
  return <AnalyticsView data={result.data} query={canExport ? query : null} />;
}

/** `query` is the filters for the CSV links; null for a reader who may not export. */
export function AnalyticsView({
  data,
  query,
}: {
  data: AnalyticsSummary;
  query: Record<string, string | undefined> | null;
}) {
  const t = useTranslations("analytics");
  const candidates = !data.withheld.includes("candidates");
  const proctoring = !data.withheld.includes("proctoring");
  return (
    <div className="flex flex-col gap-6">
      {data.withheld.length > 0 ? (
        <p className="text-muted-foreground text-sm" role="note">
          {t("withheld")}
        </p>
      ) : null}
      <Headline data={data} />
      {candidates ? (
        <div className="grid gap-6 xl:grid-cols-2">
          <Funnel data={data} query={query} />
          <Daily data={data} query={query} />
        </div>
      ) : null}
      <div className="grid gap-6 lg:grid-cols-2 xl:grid-cols-3">
        {candidates ? <Jobs data={data} query={query} /> : null}
        <Skills data={data} query={query} />
        {proctoring ? <Proctoring data={data} query={query} /> : null}
      </div>
      {candidates ? <Recruiters data={data} query={query} /> : null}
      <Kpis data={data} query={query} />
      {candidates ? <Impact data={data} query={query} /> : null}
    </div>
  );
}

function useValue() {
  const t = useTranslations("analytics.units");
  const format = useFormatter();
  return (value: number | null | undefined, unit: string): string => {
    if (value === null || value === undefined) return "—";
    switch (unit) {
      case "rate":
        return format.number(value, { style: "percent", maximumFractionDigits: 1 });
      case "hours":
      case "minutes":
      case "seconds":
      case "ms":
        return t(unit, { value: format.number(value, { maximumFractionDigits: 1 }) });
      case "score":
        return t("score", { value: format.number(value, { maximumFractionDigits: 1 }) });
      default:
        return format.number(value);
    }
  };
}

function Section({
  title,
  lead,
  table,
  query,
  children,
  className,
}: {
  title: string;
  lead?: ReactNode;
  table?: ExportTable;
  query: Record<string, string | undefined> | null;
  children: ReactNode;
  className?: string;
}) {
  const t = useTranslations("analytics");
  return (
    <Card className={className}>
      <CardHeader className="grid-cols-[1fr_auto] items-start gap-3">
        <div className="grid gap-1">
          <CardTitle>{title}</CardTitle>
          {lead ? <p className="text-muted-foreground text-sm">{lead}</p> : null}
        </div>
        {table && query ? (
          <a
            href={exportHref(table, query)}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 font-medium text-accent text-sm hover:bg-accent-subtle focus-visible:outline-2 focus-visible:outline-ring"
            download
          >
            <Download aria-hidden className="size-4" />
            {t("export")}
            <span className="sr-only">{t("exportOf", { name: title })}</span>
          </a>
        ) : null}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

/** Horizontal bars: the label and the number are text beside each bar. */
function Bars({
  rows,
  max,
  tone = "bg-chart-1",
}: {
  rows: { key: string; label: string; value: number; text: string; note?: string | undefined }[];
  max?: number;
  tone?: string;
}) {
  const t = useTranslations("analytics");
  if (rows.length === 0) return <p className="text-muted-foreground text-sm">{t("empty")}</p>;
  const top = max ?? Math.max(1, ...rows.map((row) => row.value));
  return (
    <ul className="grid gap-2.5">
      {rows.map((row) => (
        <li key={row.key} className="grid gap-1">
          <div className="flex items-baseline justify-between gap-3 text-sm">
            <span className="truncate">{row.label}</span>
            <span className="shrink-0 font-medium tabular-nums">
              {row.text}
              {row.note ? (
                <span className="ml-2 font-normal text-muted-foreground">{row.note}</span>
              ) : null}
            </span>
          </div>
          <div className="h-2 rounded-full bg-surface-sunken" aria-hidden>
            <div
              className={`h-2 rounded-full ${tone}`}
              style={{ width: `${Math.max(1.5, (row.value / top) * 100)}%` }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

function Headline({ data }: { data: AnalyticsSummary }) {
  const t = useTranslations("analytics.headline");
  const value = useValue();
  const headingId = useId();
  const kpi = (key: string) => data.kpis.find((item) => item.key === key);
  const tiles: [string, string][] = [
    ["applications", value(data.funnel[0]?.count, "count")],
    ["screeningConversion", value(data.rates.screening_conversion, "rate")],
    ["shortlistRate", value(data.rates.shortlist_rate, "rate")],
    ["interviewCompletion", value(data.rates.interview_completion, "rate")],
    ["timeToShortlist", value(data.times.time_to_shortlist, "hours")],
    ["timeSaved", value(kpi("recruiter_time_saved")?.value, "hours")],
  ];
  return (
    <section aria-labelledby={headingId}>
      <h2 id={headingId} className="sr-only">
        {t("title")}
      </h2>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {tiles.map(([key, shown]) => (
          <KpiTile
            key={key}
            label={t(key as "applications")}
            value={shown === "—" ? null : shown}
            noDataLabel="—"
          />
        ))}
      </div>
    </section>
  );
}

function Funnel({
  data,
  query,
}: {
  data: AnalyticsSummary;
  query: Record<string, string | undefined> | null;
}) {
  const t = useTranslations("analytics");
  const format = useFormatter();
  const first = data.funnel[0]?.count ?? 0;
  const rows = data.funnel.map((stage, index) => {
    const previous = index === 0 ? null : (data.funnel[index - 1]?.count ?? 0);
    return {
      key: stage.stage,
      label: t(`funnel.${stage.stage}` as "funnel.applications"),
      value: stage.count,
      text: format.number(stage.count),
      note:
        // A stage can't hold more than the one before (a resume read before parsing was
        // counted): then a share would read as nonsense, so none is shown.
        previous === null || previous === 0 || stage.count > previous
          ? undefined
          : t("funnel.ofPrevious", {
              share: format.number(stage.count / previous, { style: "percent" }),
            }),
    };
  });
  return (
    <Section title={t("funnel.title")} lead={t("funnel.lead")} table="funnel" query={query}>
      <Bars rows={rows} max={Math.max(1, first)} />
      <p className="mt-4 text-muted-foreground text-sm">
        {t("funnel.outcomes", {
          selected: data.outcomes.selected ?? 0,
          rejected: data.outcomes.rejected ?? 0,
          held: data.outcomes.on_hold ?? 0,
        })}
      </p>
    </Section>
  );
}

function Daily({
  data,
  query,
}: {
  data: AnalyticsSummary;
  query: Record<string, string | undefined> | null;
}) {
  const t = useTranslations("analytics.daily");
  const format = useFormatter();
  const tableId = useId();
  const top = Math.max(1, ...data.daily.map((day) => day.applications));
  const total = data.daily.reduce((sum, day) => sum + day.applications, 0);
  return (
    <Section title={t("title")} lead={t("lead")} table="daily" query={query}>
      <div
        role="img"
        aria-label={t("chartLabel", { days: data.daily.length, total })}
        className="flex h-36 items-end gap-px"
      >
        {data.daily.map((day) => (
          <span
            key={day.day}
            className="min-w-0 flex-1 rounded-t-sm bg-chart-1"
            style={{ height: `${Math.max(2, (day.applications / top) * 100)}%` }}
            title={`${day.day}: ${day.applications}`}
          />
        ))}
      </div>
      <details className="mt-3 text-sm">
        <summary className="cursor-pointer font-medium text-accent">{t("asTable")}</summary>
        <TableScroll label={t("title")} className="mt-2 max-h-64">
          <table id={tableId} className="w-full text-sm">
            <caption className="sr-only">{t("title")}</caption>
            <thead>
              <tr className="text-left text-muted-foreground">
                <th scope="col" className="py-1 font-medium">
                  {t("day")}
                </th>
                <th scope="col" className="py-1 text-right font-medium">
                  {t("applications")}
                </th>
                <th scope="col" className="py-1 text-right font-medium">
                  {t("screened")}
                </th>
                <th scope="col" className="py-1 text-right font-medium">
                  {t("completed")}
                </th>
              </tr>
            </thead>
            <tbody>
              {data.daily.map((day) => (
                <tr key={day.day} className="border-border/60 border-t">
                  <th scope="row" className="py-1 text-left font-normal">
                    {format.dateTime(new Date(`${day.day}T00:00:00Z`), {
                      dateStyle: "medium",
                      timeZone: "UTC",
                    })}
                  </th>
                  <td className="py-1 text-right tabular-nums">{day.applications}</td>
                  <td className="py-1 text-right tabular-nums">{day.screened}</td>
                  <td className="py-1 text-right tabular-nums">{day.completed}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      </details>
    </Section>
  );
}

function Jobs({
  data,
  query,
}: {
  data: AnalyticsSummary;
  query: Record<string, string | undefined> | null;
}) {
  const t = useTranslations("analytics.jobs");
  const format = useFormatter();
  return (
    <Section title={t("title")} lead={t("lead")} table="jobs" query={query}>
      <Bars
        rows={data.jobs.slice(0, 8).map((job) => ({
          key: job.job_id,
          label: t("job", { number: job.number, title: job.title }),
          value: job.applications,
          text: format.number(job.applications),
        }))}
      />
    </Section>
  );
}

function Skills({
  data,
  query,
}: {
  data: AnalyticsSummary;
  query: Record<string, string | undefined> | null;
}) {
  const t = useTranslations("analytics.skills");
  const value = useValue();
  return (
    <Section title={t("title")} lead={t("lead")} table="skills" query={query}>
      <Bars
        max={10}
        tone="bg-chart-2"
        rows={data.skills.slice(0, 8).map((skill) => ({
          key: skill.skill,
          label: skill.skill,
          value: skill.average,
          text: value(skill.average, "score"),
          note: t("interviews", { count: skill.interviews }),
        }))}
      />
      <p className="mt-4 text-muted-foreground text-sm">
        {data.coding.asked
          ? t("coding", {
              asked: Number(data.coding.asked),
              average: value(data.coding.average as number | null, "score"),
            })
          : t("noCoding")}
      </p>
      <p className="mt-1 text-muted-foreground text-sm">
        {t("duration", {
          median: value(data.duration.median_minutes as number | null, "minutes"),
          mean: value(data.duration.mean_minutes as number | null, "minutes"),
        })}
      </p>
    </Section>
  );
}

function Proctoring({
  data,
  query,
}: {
  data: AnalyticsSummary;
  query: Record<string, string | undefined> | null;
}) {
  const t = useTranslations("analytics.proctoring");
  const events = useTranslations("interviews.proctoring.events");
  const format = useFormatter();
  const severity = data.proctoring.by_severity;
  return (
    <Section title={t("title")} lead={t("lead")} table="proctoring" query={query}>
      <p className="mb-3 flex flex-wrap gap-2 text-sm">
        <Badge tone="danger">{t("critical", { count: severity.CRITICAL ?? 0 })}</Badge>
        <Badge tone="warning">{t("warning", { count: severity.WARNING ?? 0 })}</Badge>
        <Badge tone="neutral">{t("info", { count: severity.INFO ?? 0 })}</Badge>
      </p>
      <Bars
        tone="bg-chart-4"
        rows={data.proctoring.by_event.map((event) => ({
          key: event.event,
          label: events.has(event.event as "FACE_ABSENT")
            ? events(event.event as "FACE_ABSENT")
            : event.event,
          value: event.count,
          text: format.number(event.count),
        }))}
      />
      <p className="mt-4 text-muted-foreground text-sm">
        {t("reviews", {
          confirmed: data.proctoring.reviews.confirmed ?? 0,
          falsePositive: data.proctoring.reviews.false_positive ?? 0,
        })}
      </p>
    </Section>
  );
}

function Recruiters({
  data,
  query,
}: {
  data: AnalyticsSummary;
  query: Record<string, string | undefined> | null;
}) {
  const t = useTranslations("analytics.recruiters");
  return (
    <Section title={t("title")} lead={t("lead")} table="recruiters" query={query}>
      {data.recruiters.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("empty")}</p>
      ) : (
        <TableScroll label={t("title")}>
          <table className="w-full text-sm">
            <caption className="sr-only">{t("title")}</caption>
            <thead>
              <tr className="text-left text-muted-foreground">
                <th scope="col" className="py-2 font-medium">
                  {t("name")}
                </th>
                {(["statusChanges", "decisions", "scheduled", "reviews"] as const).map((key) => (
                  <th key={key} scope="col" className="py-2 text-right font-medium">
                    {t(key)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.recruiters.map((person) => (
                <tr key={person.user_id} className="border-border/60 border-t">
                  <th scope="row" className="py-2 text-left font-medium">
                    {person.name || t("unknown")}
                  </th>
                  <td className="py-2 text-right tabular-nums">{person.status_changes}</td>
                  <td className="py-2 text-right tabular-nums">{person.decisions}</td>
                  <td className="py-2 text-right tabular-nums">{person.interviews_scheduled}</td>
                  <td className="py-2 text-right tabular-nums">{person.reviews}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
    </Section>
  );
}

const GROUPS = ["recruitment", "interview", "proctoring", "platform"] as const;

function Kpis({
  data,
  query,
}: {
  data: AnalyticsSummary;
  query: Record<string, string | undefined> | null;
}) {
  const t = useTranslations("analytics.kpis");
  const value = useValue();
  const definitions = new Map(data.definitions.map((item) => [item.key, item.definition]));
  const shown = (kpi: AnalyticsKpi) =>
    kpi.measured_in
      ? t(`measuredIn.${kpi.measured_in}` as "measuredIn.health-dashboards")
      : value(kpi.value, kpi.unit);
  return (
    <Section title={t("title")} lead={t("lead")} table="kpis" query={query}>
      <div className="grid gap-6 lg:grid-cols-2">
        {GROUPS.map((group) => (
          <section key={group} aria-label={t(`groups.${group}`)}>
            <h3 className="mb-2 font-semibold text-[0.8rem] text-muted-foreground uppercase tracking-wide">
              {t(`groups.${group}`)}
            </h3>
            <dl className="grid gap-px overflow-hidden rounded-xl border border-border/70">
              {data.kpis
                .filter((kpi) => kpi.group === group)
                .map((kpi) => (
                  // One group per KPI: its name, its value, and its definition as a second dd.
                  <div
                    key={kpi.key}
                    className="grid grid-cols-[1fr_auto] items-baseline gap-x-3 gap-y-1 bg-surface px-4 py-3"
                  >
                    <dt className="font-medium text-sm">
                      {t(`names.${kpi.key}` as "names.screening_quality")}
                    </dt>
                    <dd
                      className={
                        kpi.measured_in
                          ? "text-right text-muted-foreground text-xs"
                          : "text-right font-semibold tabular-nums"
                      }
                    >
                      {shown(kpi)}
                    </dd>
                    <dd className="col-span-2 text-muted-foreground text-xs leading-relaxed">
                      {definitions.get(kpi.key)}
                    </dd>
                  </div>
                ))}
            </dl>
          </section>
        ))}
      </div>
    </Section>
  );
}

function Impact({
  data,
  query,
}: {
  data: AnalyticsSummary;
  query: Record<string, string | undefined> | null;
}) {
  const t = useTranslations("analytics.impact");
  const value = useValue();
  return (
    <Section title={t("title")} lead={data.adverse_impact_definition} table="impact" query={query}>
      {data.adverse_impact.length === 0 ? (
        <p className="text-muted-foreground text-sm">{t("empty")}</p>
      ) : (
        <TableScroll label={t("title")}>
          <table className="w-full text-sm">
            <caption className="sr-only">{t("title")}</caption>
            <thead>
              <tr className="text-left text-muted-foreground">
                {(["dimension", "group", "screened", "shortlisted", "rate", "ratio"] as const).map(
                  (key) => (
                    <th
                      key={key}
                      scope="col"
                      className={`py-2 font-medium ${key === "dimension" || key === "group" ? "" : "text-right"}`}
                    >
                      {t(key)}
                    </th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {data.adverse_impact.map((row) => (
                <tr key={`${row.dimension}-${row.group}`} className="border-border/60 border-t">
                  <td className="py-2">
                    {t(`dimensions.${row.dimension}` as "dimensions.location")}
                  </td>
                  <th scope="row" className="py-2 text-left font-medium">
                    {row.group}
                  </th>
                  <td className="py-2 text-right tabular-nums">{row.screened}</td>
                  <td className="py-2 text-right tabular-nums">{row.shortlisted}</td>
                  <td className="py-2 text-right tabular-nums">
                    {value(row.selection_rate, "rate")}
                  </td>
                  <td className="py-2 text-right tabular-nums">
                    {row.impact_ratio === null || row.impact_ratio === undefined ? (
                      <span className="text-muted-foreground">{t("tooFew")}</span>
                    ) : row.flagged ? (
                      <Badge tone="warning">{t("flagged", { ratio: row.impact_ratio })}</Badge>
                    ) : (
                      row.impact_ratio
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
    </Section>
  );
}
