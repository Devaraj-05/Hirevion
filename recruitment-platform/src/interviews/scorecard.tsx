"use client";

import { Button, Card, CardContent, CardHeader, CardTitle, SeverityBadge } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { analyticsKeys, getInterviewAnalytics } from "./analytics-api";
import { splitDuration } from "./analytics-model";
import { evaluationKeys, getEvaluation } from "./evaluation-api";
import { criteriaAverages, topEvents } from "./report-model";

const SCORE_MAX = 10;
const FINDINGS_SHOWN = 5;

/**
 * The Overview tab's second half (C8-19): how the answers scored on each of the rubric's criteria,
 * what the evaluation found strong and missing, and the integrity events that matter most. The
 * headline figures and the skills come first, from the analytics.
 */
export function Scorecard({
  interviewId,
  onShowIntegrity,
}: {
  interviewId: string;
  /** Opens the Integrity tab; none when the reader can't see it. */
  onShowIntegrity?: (() => void) | undefined;
}) {
  const t = useTranslations("interviews.scorecard");
  const dimensions = useTranslations("interviews.evaluation.dimensions");
  const labels = useTranslations("interviews.proctoring.events");
  const format = useFormatter();
  const evaluation = useQuery({
    queryKey: evaluationKeys.detail(interviewId),
    queryFn: () => getEvaluation(interviewId),
  });
  const analytics = useQuery({
    queryKey: analyticsKeys.detail(interviewId),
    queryFn: () => getInterviewAnalytics(interviewId),
  });
  const body = evaluation.data?.evaluation ?? null;
  const criteria = body ? criteriaAverages(body.questions) : [];
  const integrity = analytics.data?.integrity ?? null;
  const top = integrity ? topEvents(integrity.events, 3) : [];
  const score = (value: number) => format.number(value, { maximumFractionDigits: 1 });
  const label = (event: string) =>
    labels.has(event as "FACE_ABSENT") ? labels(event as "FACE_ABSENT") : event;

  return (
    <div className="grid gap-4 xl:grid-cols-3">
      <Card>
        <CardHeader>
          <CardTitle>{t("criteria")}</CardTitle>
        </CardHeader>
        <CardContent>
          {criteria.length === 0 ? (
            <p className="text-muted-foreground text-sm">{t("noCriteria")}</p>
          ) : (
            <ul className="grid gap-3">
              {criteria.map((item) => (
                <li key={item.criterion} className="grid gap-1">
                  <div className="flex items-baseline justify-between gap-3 text-sm">
                    <span>{dimensions(item.criterion)}</span>
                    <span className="font-medium tabular-nums">{score(item.average)}</span>
                  </div>
                  <div
                    role="img"
                    aria-label={t("criterionBar", {
                      criterion: dimensions(item.criterion),
                      score: score(item.average),
                    })}
                    className="h-1.5 overflow-hidden rounded-full bg-surface-muted"
                  >
                    <div
                      className="h-full rounded-full bg-accent"
                      style={{ width: `${Math.min(100, (item.average / SCORE_MAX) * 100)}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("findings")}</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4">
          <Findings
            title={t("strengths")}
            empty={t("noStrengths")}
            items={body?.strengths ?? []}
            tone="bg-success"
          />
          <Findings
            title={t("concerns")}
            empty={t("noConcerns")}
            items={body?.knowledge_gaps ?? []}
            tone="bg-warning"
          />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t("integrity")}</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-3">
          {integrity ? (
            <>
              <ul className="flex flex-wrap gap-3" aria-label={t("countsLabel")}>
                {(["CRITICAL", "WARNING"] as const).map((severity) => (
                  <li key={severity} className="flex items-center gap-1.5 text-sm">
                    <SeverityBadge severity={severity} label={t(`severity.${severity}`)} />
                    <span className="tabular-nums">{integrity.counts[severity] ?? 0}</span>
                  </li>
                ))}
              </ul>
              {top.length === 0 ? (
                <p className="text-muted-foreground text-sm">{t("noEvents")}</p>
              ) : (
                <ol className="grid gap-2 text-sm">
                  {top.map(({ event, count }) => {
                    const at = splitDuration(event.offset_ms ?? null);
                    return (
                      <li key={event.id} className="flex items-center justify-between gap-3">
                        <span>
                          {label(event.event)}
                          {count > 1 ? (
                            <span className="ml-1 text-muted-foreground tabular-nums">
                              {t("times", { count })}
                            </span>
                          ) : null}
                        </span>
                        <span className="text-muted-foreground tabular-nums">
                          {at ? t("first", at) : "—"}
                        </span>
                      </li>
                    );
                  })}
                </ol>
              )}
              {onShowIntegrity ? (
                <Button size="sm" variant="secondary" className="w-fit" onClick={onShowIntegrity}>
                  {t("seePictures")}
                </Button>
              ) : null}
            </>
          ) : (
            <p className="text-muted-foreground text-sm">{t("integrityHidden")}</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function Findings({
  title,
  empty,
  items,
  tone,
}: {
  title: string;
  empty: string;
  items: readonly { text: string; skill: string | null }[];
  tone: string;
}) {
  return (
    <div className="grid gap-2">
      <p className="font-medium text-sm">{title}</p>
      {items.length === 0 ? (
        <p className="text-muted-foreground text-sm">{empty}</p>
      ) : (
        <ul className="grid gap-2">
          {items.slice(0, FINDINGS_SHOWN).map((item) => (
            <li key={item.text} className="flex gap-2 text-sm">
              <span aria-hidden className={`mt-1.5 size-1.5 shrink-0 rounded-full ${tone}`} />
              <span>
                {item.text}
                {item.skill ? (
                  <span className="ml-1 text-muted-foreground before:mr-1 before:content-['·']">
                    {item.skill}
                  </span>
                ) : null}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
