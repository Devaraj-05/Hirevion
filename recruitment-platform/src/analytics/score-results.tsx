"use client";

import { Badge, type BadgeTone, TableScroll } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useId } from "react";
import { QueryFailed } from "@/data/query-failed";
import { analyticsKeys, getScoreValidity, type ScoreComparison, type ScoreValidity } from "./api";
import { Section } from "./section";

const TONES: Record<ScoreComparison["verdict"], BadgeTone> = {
  too_few: "neutral",
  goes_along: "success",
  no_link: "warning",
  opposite: "danger",
};

/**
 * Whether the resume scores match what happened later (audit Q32, ADR-0133): the interview, what
 * interviewers recommended, the decision and how the job went. Each says when there are too few
 * people to tell, and what bends the figures. Nothing here changes a weight.
 */
export function ScoreResults({ query }: { query: Record<string, string | undefined> }) {
  const t = useTranslations("analytics.scores");
  const result = useQuery({
    queryKey: [...analyticsKeys.all, "score-validity", query],
    queryFn: () => getScoreValidity(query),
  });
  return (
    <Section title={t("title")} lead={t("lead")} query={null}>
      {result.isError ? (
        <QueryFailed onRetry={() => void result.refetch()} />
      ) : !result.data ? (
        <p className="text-muted-foreground text-sm" role="status">
          {t("loading")}
        </p>
      ) : result.data.screened === 0 ? (
        <p className="text-muted-foreground text-sm">{t("empty")}</p>
      ) : (
        <ScoreResultsView data={result.data} />
      )}
    </Section>
  );
}

export function ScoreResultsView({ data }: { data: ScoreValidity }) {
  const t = useTranslations("analytics.scores");
  return (
    <div className="grid gap-6">
      <div className="divide-y divide-separator">
        {data.comparisons.map((one) => (
          <Comparison key={one.kind} one={one} data={data} />
        ))}
      </div>
      <details className="text-sm">
        <summary className="cursor-pointer font-medium">{t("how")}</summary>
        <p className="mt-2 max-w-[75ch] text-muted-foreground">{data.definition}</p>
      </details>
    </div>
  );
}

function Comparison({ one, data }: { one: ScoreComparison; data: ScoreValidity }) {
  const t = useTranslations("analytics.scores");
  const categories = useTranslations("screening.ranking.categories");
  const format = useFormatter();
  const headingId = useId();
  const found = one.correlation;
  const two = (value: number) => format.number(value, { maximumFractionDigits: 2 });
  const share = (value: number) => format.number(value, { style: "percent" });
  const bands = one.bands.filter((band) => band.known > 0);
  return (
    <section
      aria-labelledby={headingId}
      className="grid gap-x-8 gap-y-3 py-5 first:pt-0 last:pb-0 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]"
    >
      <div className="grid content-start gap-2 text-sm">
        <h3 id={headingId} className="font-semibold text-[0.9375rem]">
          {t(`kinds.${one.kind}`)}
        </h3>
        <p className="text-muted-foreground">{one.definition}</p>
        <p>
          <Badge tone={TONES[one.verdict]}>{t(`verdicts.${one.verdict}`)}</Badge>
        </p>
        <p>
          {found
            ? t("found", {
                value: two(found.value),
                low: two(found.low),
                high: two(found.high),
                people: found.people,
                jobs: found.jobs,
              })
            : t("tooFew", {
                people: one.people,
                least: data.least_people,
                each: one.kind === "interview" ? 0 : data.least_each,
              })}
        </p>
        {one.left_out > 0 ? (
          <p className="text-muted-foreground">{t("leftOut", { count: one.left_out })}</p>
        ) : null}
        {one.people > 0 && one.cautions.length > 0 ? (
          <ul className="grid list-disc gap-1 pl-5 text-muted-foreground">
            {one.cautions.map((caution) => (
              <li key={caution}>
                {caution === "who_is_known" &&
                one.score_known !== null &&
                one.score_unknown !== null
                  ? t("cautions.who_is_known", {
                      known: format.number(one.score_known, { maximumFractionDigits: 0 }),
                      unknown: format.number(one.score_unknown, { maximumFractionDigits: 0 }),
                    })
                  : caution === "who_is_known"
                    ? t("cautions.who_is_known_plain")
                    : t(`cautions.${caution}`)}
              </li>
            ))}
          </ul>
        ) : null}
      </div>
      {bands.length === 0 ? null : (
        <TableScroll label={t(`kinds.${one.kind}`)}>
          <table className="w-full text-sm">
            <caption className="sr-only">{t(`kinds.${one.kind}`)}</caption>
            <thead>
              <tr className="text-left text-muted-foreground">
                <th scope="col" className="py-2 font-medium">
                  {t("match")}
                </th>
                <th scope="col" className="py-2 text-right font-medium">
                  {t("ranked")}
                </th>
                <th scope="col" className="py-2 text-right font-medium">
                  {t("known")}
                </th>
                <th scope="col" className="py-2 text-right font-medium">
                  {one.kind === "interview" ? t("average") : t(`well.${one.kind}`)}
                </th>
              </tr>
            </thead>
            <tbody>
              {one.bands.map((band) => (
                <tr key={band.category} className="border-border/60 border-t">
                  <th scope="row" className="py-2 text-left font-medium">
                    {categories(band.category)}
                  </th>
                  <td className="py-2 text-right tabular-nums">{format.number(band.screened)}</td>
                  <td className="py-2 text-right tabular-nums">{format.number(band.known)}</td>
                  <td className="py-2 text-right tabular-nums">
                    {band.known === 0 ? (
                      "\u2014"
                    ) : band.average !== null ? (
                      format.number(band.average, { maximumFractionDigits: 1 })
                    ) : (
                      <>
                        {t("of", { hits: band.hits ?? 0, known: band.known })}
                        {band.low !== null && band.high !== null ? (
                          <span className="block text-muted-foreground text-xs">
                            {t("range", { low: share(band.low), high: share(band.high) })}
                          </span>
                        ) : null}
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
    </section>
  );
}
