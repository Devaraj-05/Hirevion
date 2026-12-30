"use client";

import { Button, Dialog, DialogContent, Label, NativeSelect } from "@hirevion/ui";
import { useMutation } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { useLanguageName } from "@/candidates/resume-language";
import {
  INTERVIEW_LANGUAGES,
  type Interview,
  type InterviewLanguage,
  type InterviewSummary,
  setInterviewLanguage,
} from "./assigned-api";

/** Holds one interview that hasn't started in another language (ADR-0161). Its questions are
 * translated, not written again: what was approved stays approved. */
export function LanguageDialog({
  interview,
  onCancel,
  onSaved,
}: {
  interview: Pick<InterviewSummary, "id" | "language">;
  onCancel: () => void;
  onSaved: (interview: Interview) => void;
}) {
  const t = useTranslations("interviews.language");
  const languageName = useLanguageName();
  const problems = useAdminProblem();
  const id = useId();
  const [language, setLanguage] = useState<InterviewLanguage>(interview.language);
  const save = useMutation({
    mutationFn: () => setInterviewLanguage(interview.id, language),
    onSuccess: onSaved,
    onError: problems.show,
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <DialogContent title={t("title")} description={t("text")} closeLabel={t("cancel")}>
        <form method="post" onSubmit={submit} className="grid gap-5">
          <div className="grid gap-1.5">
            <Label htmlFor={id}>{t("label")}</Label>
            <NativeSelect
              id={id}
              value={language}
              onChange={(event) => setLanguage(event.target.value as InterviewLanguage)}
              options={INTERVIEW_LANGUAGES.map((one) => ({ value: one, label: languageName(one) }))}
            />
          </div>
          <p className="text-muted-foreground text-sm">{t("tell")}</p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onCancel}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={save.isPending || language === interview.language}>
              {t("save")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
