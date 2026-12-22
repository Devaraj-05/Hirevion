"use client";

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Dialog,
  DialogContent,
  Label,
  NativeSelect,
  Skeleton,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import { useJobChoices } from "@/jobs/queries";
import {
  cancelScoreSheet,
  listScoreSheets,
  openScoreSheet,
  type SheetStatus,
  scoringKeys,
} from "./api";

/**
 * Who else is scoring the interview (Q73), at the end of its summary: asking a colleague to score
 * the answers by themselves, and whether they're done. Never their scores, so the decision above
 * isn't distracted by them. Without anything asked, and for a reader who can't ask, nothing shows.
 */
export function ScoreSheets({ id, canChoose }: { id: string; canChoose: boolean }) {
  const t = useTranslations("scoring.sheets");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [asking, setAsking] = useState(false);
  const sheets = useQuery({ queryKey: scoringKeys.sheets(id), queryFn: () => listScoreSheets(id) });
  const cancel = useMutation({
    mutationFn: (sheet: SheetStatus) => cancelScoreSheet(id, sheet.id),
    onSuccess: () => {
      toast.success(t("takenBack"), {});
      void queryClient.invalidateQueries({ queryKey: scoringKeys.sheets(id) });
    },
    onError: problems.show,
  });
  if (sheets.isPending) return <Skeleton className="h-24 w-full" />;
  if (!sheets.data) return <QueryFailed onRetry={() => void sheets.refetch()} />;
  const { items, can_ask: mayAsk } = sheets.data;
  const canAsk = mayAsk && canChoose;
  if (items.length === 0 && !canAsk) return null;
  const day = (when: string) => format.dateTime(new Date(when), { dateStyle: "medium" });
  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle>{t("title")}</CardTitle>
        {canAsk ? (
          <Button size="sm" variant="secondary" onClick={() => setAsking(true)}>
            {t("ask")}
          </Button>
        ) : null}
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        <p className="text-muted-foreground">{t("intro")}</p>
        {items.length > 0 ? (
          <ul className="divide-y divide-separator">
            {items.map((sheet) => (
              <li
                key={sheet.id}
                className="flex min-h-11 flex-wrap items-center justify-between gap-2 py-1.5"
              >
                <span className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{sheet.reviewer_name}</span>
                  <Badge tone={sheet.status === "submitted" ? "success" : "neutral"}>
                    {t(sheet.status)}
                  </Badge>
                  <span className="text-muted-foreground text-xs">
                    {sheet.submitted_at
                      ? t("sentOn", { when: day(sheet.submitted_at) })
                      : t("askedOn", { when: day(sheet.created_at) })}
                  </span>
                </span>
                {sheet.status === "open" && mayAsk ? (
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={cancel.isPending}
                    aria-label={t("takeBackFrom", { name: sheet.reviewer_name })}
                    onClick={() => cancel.mutate(sheet)}
                  >
                    {t("takeBack")}
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}
      </CardContent>
      {asking ? (
        <AskDialog
          id={id}
          taken={new Set(items.map((sheet) => sheet.reviewer_id))}
          onClose={() => setAsking(false)}
        />
      ) : null}
    </Card>
  );
}

function AskDialog({
  id,
  taken,
  onClose,
}: {
  id: string;
  /** People who are scoring it already, or have. */
  taken: ReadonlySet<string>;
  onClose: () => void;
}) {
  const t = useTranslations("scoring.sheets");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const field = useId();
  const choices = useJobChoices();
  const [chosen, setChosen] = useState("");
  const people = (choices.data?.people ?? []).filter((person) => !taken.has(person.id));
  const ask = useMutation({
    mutationFn: () => openScoreSheet(id, chosen),
    onSuccess: (sheet) => {
      toast.success(t("asked", { name: sheet.reviewer_name }), {});
      void queryClient.invalidateQueries({ queryKey: scoringKeys.sheets(id) });
      onClose();
    },
    onError: problems.show,
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    if (chosen) ask.mutate();
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent title={t("askTitle")} description={t("askHint")} closeLabel={t("cancel")}>
        <form method="post" noValidate onSubmit={submit} className="grid gap-4">
          {choices.isError ? (
            <QueryFailed onRetry={() => void choices.refetch()} />
          ) : (
            <div className="grid gap-1.5">
              <Label htmlFor={field}>{t("person")}</Label>
              <NativeSelect
                id={field}
                value={chosen}
                disabled={choices.isPending}
                onChange={(event) => setChosen(event.target.value)}
                options={[
                  { value: "", label: t("choose") },
                  ...people.map((person) => ({ value: person.id, label: person.name })),
                ]}
              />
            </div>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={!chosen || ask.isPending}>
              {t("askConfirm")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
