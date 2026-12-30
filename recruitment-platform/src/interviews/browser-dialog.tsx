"use client";

import { Button, Dialog, DialogContent } from "@hirevion/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useAdminProblem } from "@/admin/problems";
import { defaultsKey, getInterviewDefaults } from "./api";
import { type Interview, type InterviewSummary, setInterviewBrowser } from "./assigned-api";

/**
 * Lets one candidate without Windows take the interview in a browser, or takes that back
 * (ADR-0164). It says what is lost before it is chosen; the organisation has to offer it.
 */
export function BrowserDialog({
  interview,
  onCancel,
  onSaved,
}: {
  interview: Pick<InterviewSummary, "id" | "browser">;
  onCancel: () => void;
  onSaved: (interview: Interview) => void;
}) {
  const t = useTranslations("interviews.browser");
  const problems = useAdminProblem();
  const defaults = useQuery({ queryKey: defaultsKey, queryFn: getInterviewDefaults });
  const allow = !interview.browser;
  const offered = !allow || defaults.data?.browser_interviews === true;
  const save = useMutation({
    mutationFn: () => setInterviewBrowser(interview.id, allow),
    onSuccess: onSaved,
    onError: problems.show,
  });
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <DialogContent
        title={t(allow ? "allowTitle" : "stopTitle")}
        description={t(allow ? "allowText" : "stopText")}
        closeLabel={t("cancel")}
      >
        {defaults.data && !offered ? (
          <p role="note" className="rounded-xl bg-warning-subtle px-4 py-3 text-sm">
            {t("notOffered")}
          </p>
        ) : null}
        {allow ? <p className="text-muted-foreground text-sm">{t("tell")}</p> : null}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onCancel}>
            {t("cancel")}
          </Button>
          <Button type="button" disabled={save.isPending || !offered} onClick={() => save.mutate()}>
            {t(allow ? "allow" : "stop")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
