"use client";

import { Badge } from "@hirevion/ui";
import { useFormatter, useTranslations } from "next-intl";
import type { InterviewSummary } from "./assigned-api";

type When = Pick<InterviewSummary, "starts_at" | "expires_at" | "booking" | "status">;

/** Whether its candidate still has to choose the time. */
export function awaitsTime(interview: When): boolean {
  return Boolean(interview.booking && !interview.booking.booked);
}

/** When an interview is, in one line: its window, the time its candidate chose, or until when
 * they can still choose one. */
export function useInterviewWhen(): (interview: When) => string {
  const t = useTranslations("interviews.booking.when");
  const format = useFormatter();
  return (interview) => {
    const [from, to] = [new Date(interview.starts_at), new Date(interview.expires_at)];
    if (!awaitsTime(interview)) {
      return format.dateTimeRange(from, to, { dateStyle: "medium", timeStyle: "short" });
    }
    if (interview.status !== "scheduled" && interview.status !== "invited") return t("never");
    return t("choosing", {
      until: format.dateTime(to, { dateStyle: "medium", timeStyle: "short" }),
    });
  };
}

/** The same for a table, with what the candidate said when no time suited them. */
export function InterviewWhen({ interview }: { interview: When }) {
  const t = useTranslations("interviews.booking.when");
  const when = useInterviewWhen();
  const booking = interview.booking;
  return (
    <div className="grid justify-items-start gap-1">
      <span>{when(interview)}</span>
      {booking?.no_time_at ? (
        <>
          <Badge tone="warning">{t("noTime")}</Badge>
          {booking.no_time_note ? (
            <span className="max-w-64 text-muted-foreground text-xs">
              {t("quote", { text: booking.no_time_note })}
            </span>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
