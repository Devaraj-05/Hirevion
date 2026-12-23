import type { components } from "@hirevion/api-client";
import { useTranslations } from "next-intl";

export type CalendarLinks = components["schemas"]["CalendarLinksBody"];

/** Ways to put the interview in the candidate's own calendar (Q40): two that open with it filled
 * in, and a file for any other. */
export function CalendarAdd({ interviewId, links }: { interviewId: string; links: CalendarLinks }) {
  const t = useTranslations("portal.interviews");
  const style = "font-medium text-primary underline";
  return (
    <p className="flex flex-wrap gap-x-4 gap-y-1">
      <span className="text-muted-foreground">{t("calendar")}</span>
      <a href={links.google} target="_blank" rel="noreferrer" className={style}>
        {t("google")}
      </a>
      <a href={links.outlook} target="_blank" rel="noreferrer" className={style}>
        {t("outlook")}
      </a>
      <a
        href={`/api/v1/portal/interviews/${encodeURIComponent(interviewId)}/calendar.ics`}
        className={style}
      >
        {t("file")}
      </a>
    </p>
  );
}
