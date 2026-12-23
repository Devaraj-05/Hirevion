"use client";

import type { components } from "@hirevion/api-client";
import { Card, CardContent, CardHeader, CardTitle } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { apiClient } from "@/data/api";
import type { Interview } from "@/interviews/assigned-api";
import { type Disclosure, isDisclosure } from "@/portal/disclosures";

type ConsentRecord = components["schemas"]["ConsentRecord"];

async function getConsent(interviewId: string): Promise<ConsentRecord | null> {
  const { data } = await apiClient().GET("/api/v1/interviews/{interview_id}/consent", {
    params: { path: { interview_id: interviewId } },
  });
  return data ?? null;
}

function useNames() {
  const t = useTranslations("portal.consent.purposes");
  const format = useFormatter();
  const name = (purpose: string) =>
    isDisclosure(purpose) ? t(purpose as Disclosure) : purpose.replaceAll("_", " ");
  return { name, list: (purposes: readonly string[]) => format.list(purposes.map(name)) };
}

/** What the candidate agreed to before the interview, refused, and took back since (ADR-0128).
 * Nothing in a score or a report uses it; it explains what is missing and what may be kept. */
export function ConsentGiven({ interviewId }: { interviewId: string }) {
  const t = useTranslations("evaluation.consent");
  const format = useFormatter();
  const { name, list } = useNames();
  const consent = useQuery({
    queryKey: ["interviews", interviewId, "consent"],
    queryFn: () => getConsent(interviewId),
    retry: false,
  });
  const record = consent.data;
  if (!record) return null;
  const when = (value: string) =>
    format.dateTime(new Date(value), { dateStyle: "medium", timeStyle: "short" });
  const of = (keep: (item: ConsentRecord["items"][number]) => boolean) =>
    record.items.filter(keep).map((item) => item.purpose);
  const agreed = of((item) => item.accepted);
  const back = of((item) => item.withdrawn);
  const refused = of((item) => !item.accepted && !item.withdrawn);
  const { deleted, asked = [], not_deleted: kept } = record.effects;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <p className="text-muted-foreground">
          {t(record.basis === "combined" ? "answeredOnce" : "answered", {
            date: when(record.asked_at),
            version: record.notice_version,
          })}
        </p>
        <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[10rem_minmax(0,1fr)]">
          {agreed.length > 0 ? (
            <>
              <dt className="text-muted-foreground">{t("agreed")}</dt>
              <dd>{list(agreed)}</dd>
            </>
          ) : null}
          {refused.length > 0 ? (
            <>
              <dt className="text-muted-foreground">{t("refused")}</dt>
              <dd>{t("refusedHint", { what: list(refused) })}</dd>
            </>
          ) : null}
          {back.length > 0 && record.withdrawn_at ? (
            <>
              <dt className="text-muted-foreground">{t("withdrawn")}</dt>
              <dd className="grid gap-1">
                <span>
                  {t("withdrawnAt", { what: list(back), date: when(record.withdrawn_at) })}
                </span>
                {deleted ? <span>{t("deleted", { what: list(deleted.purposes) })}</span> : null}
                {asked.length > 0 ? (
                  <span className="font-medium">{t("toDelete", { what: list(asked) })}</span>
                ) : null}
                {kept ? <span>{t(`kept.${kept}`)}</span> : null}
              </dd>
            </>
          ) : null}
        </dl>
        <details className="group">
          <summary className="w-fit cursor-pointer font-medium text-accent">{t("words")}</summary>
          <dl className="mt-2 grid gap-2">
            {record.items.map((item) => (
              <div key={item.purpose}>
                <dt className="font-medium">{name(item.purpose)}</dt>
                <dd className="max-w-prose text-muted-foreground">{item.text ?? t("noWords")}</dd>
              </div>
            ))}
          </dl>
        </details>
      </CardContent>
    </Card>
  );
}

const RECORDINGS = ["screen", "video", "audio", "third_eye"] as const;

/** Beside the recordings: which of them don't exist because the candidate said no or took their
 * consent back, so nobody looks for a fault. */
export function NotRecorded({ policy }: { policy: Interview["policy"] }) {
  const t = useTranslations("evaluation.consent");
  const { list } = useNames();
  const named = (key: string) => {
    const value = policy[key];
    return RECORDINGS.filter((purpose) => Array.isArray(value) && value.includes(purpose));
  };
  const back = named("withdrawn");
  const refused = named("declined").filter((purpose) => !back.includes(purpose));
  if (back.length + refused.length === 0) return null;
  return (
    <p className="surface-card px-5 py-3 text-muted-foreground text-sm">
      {[
        refused.length > 0 ? t("notRecorded", { what: list(refused) }) : null,
        back.length > 0 ? t("noLonger", { what: list(back) }) : null,
      ]
        .filter(Boolean)
        .join(" ")}
    </p>
  );
}
