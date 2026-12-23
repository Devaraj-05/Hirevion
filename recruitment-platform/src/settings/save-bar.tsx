"use client";

import { Button } from "@hirevion/ui";
import { useTranslations } from "next-intl";
import { LeaveGuard } from "./leave-guard";

/** The foot of a settings form: whether something isn't saved yet or needs another look, and the
 * button that saves. It also asks before leaving with unsaved changes. */
export function SaveBar({
  changed,
  pending,
  problem = false,
  label,
}: {
  changed: boolean;
  pending: boolean;
  /** Saving was tried and something on the form is wrong. */
  problem?: boolean;
  label?: string;
}) {
  const t = useTranslations("settings.bar");
  return (
    <div className="flex flex-wrap items-center justify-end gap-3">
      <LeaveGuard changed={changed && !pending} />
      <p role="status" className="text-muted-foreground text-sm">
        {problem ? t("check") : changed ? t("unsaved") : null}
      </p>
      <Button type="submit" disabled={!changed || pending}>
        {label ?? t("save")}
      </Button>
    </div>
  );
}
