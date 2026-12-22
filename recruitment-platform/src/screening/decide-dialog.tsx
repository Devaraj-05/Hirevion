"use client";

import { Button, Dialog, DialogContent, Label, Textarea } from "@hirevion/ui";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";

/**
 * A decision about the chosen candidates that needs a reason (C8-44): a rejection always, a
 * shortlisting only when it goes against the ranking (PRD §18). It names them before asking.
 */
export function DecideDialog({
  action,
  names,
  pending,
  onDecide,
  onCancel,
}: {
  action: "shortlist" | "reject";
  names: readonly string[];
  pending: boolean;
  onDecide: (reason: string) => void;
  onCancel: () => void;
}) {
  const t = useTranslations("screening.ranking.decide");
  const field = useId();
  const [reason, setReason] = useState("");
  const words = { count: names.length, name: names[0] ?? "" };
  function submit(event: FormEvent) {
    event.preventDefault();
    if (reason.trim()) onDecide(reason.trim());
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <DialogContent
        title={t(`${action}.title`, words)}
        description={t(`${action}.body`)}
        closeLabel={t("cancel")}
      >
        <form method="post" noValidate onSubmit={submit} className="grid gap-4">
          {names.length > 1 ? (
            <ul
              aria-label={t("people")}
              className="max-h-40 list-disc overflow-y-auto rounded-xl bg-surface-muted py-3 pr-4 pl-8 text-sm"
            >
              {names.map((name, index) => (
                // Two candidates can share a name; the list never reorders.
                // biome-ignore lint/suspicious/noArrayIndexKey: see above
                <li key={index}>{name}</li>
              ))}
            </ul>
          ) : null}
          <div className="grid gap-1.5">
            <Label htmlFor={field}>{t("reason")}</Label>
            <Textarea
              id={field}
              rows={2}
              maxLength={1000}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
            <p className="text-muted-foreground text-xs">{t("reasonHint")}</p>
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onCancel}>
              {t("cancel")}
            </Button>
            <Button
              type="submit"
              variant={action === "reject" ? "danger" : "primary"}
              disabled={!reason.trim() || pending}
            >
              {t(`${action}.confirm`, words)}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
