"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@hirevion/ui";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { helpKeys, listInterviewHelp } from "./api";
import { Words } from "./help-dialog";

/** Every time the candidate asked for help about this interview, for whoever decides about it: it
 * explains a pause in the recording. Nothing in a score or a report uses it. */
export function HelpHistory({ interviewId }: { interviewId: string }) {
  const t = useTranslations("help");
  const format = useFormatter();
  const asked = useQuery({
    queryKey: helpKeys.interview(interviewId),
    queryFn: () => listInterviewHelp(interviewId),
  });
  if (!asked.data?.length) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("history.title")}</CardTitle>
      </CardHeader>
      <CardContent className="grid gap-5 text-sm">
        <p className="text-muted-foreground">{t("history.hint")}</p>
        {asked.data.map((help) => (
          <section key={help.id} className="grid gap-2">
            <h3 className="font-medium">
              {[
                t(`reasons.${help.reason}`),
                t(`when.${help.asked_when}`),
                format.dateTime(new Date(help.created_at), {
                  dateStyle: "medium",
                  timeStyle: "short",
                }),
              ].join(" · ")}
            </h3>
            <Words messages={help.messages} candidate={help.candidate_name} />
          </section>
        ))}
      </CardContent>
    </Card>
  );
}
