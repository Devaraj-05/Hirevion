"use client";

import { Button, Dialog, DialogContent, toast } from "@hirevion/ui";
import { useTranslations } from "next-intl";

/** A secret shown this one time: only a fingerprint of it is kept. It closes by its buttons,
 * never by a click beside it or Escape, so nobody loses it by accident. */
export function ShownOnce({
  title,
  lead,
  secret,
  label,
  onDone,
}: {
  title: string;
  lead: string;
  secret: string;
  /** What the secret is, for a screen reader. */
  label: string;
  onDone: () => void;
}) {
  const t = useTranslations("settings.once");
  async function copy() {
    try {
      await navigator.clipboard.writeText(secret);
      toast.success(t("copied"), {});
    } catch {
      toast.error(t("copyFailed"), {});
    }
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onDone())}>
      <DialogContent
        title={title}
        description={lead}
        closeLabel={t("done")}
        onInteractOutside={(event) => event.preventDefault()}
        onEscapeKeyDown={(event) => event.preventDefault()}
      >
        <output
          aria-label={label}
          className="block select-all break-all rounded-md bg-surface-sunken px-3 py-2 font-mono text-xs"
        >
          {secret}
        </output>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={() => void copy()}>
            {t("copy")}
          </Button>
          <Button onClick={onDone}>{t("done")}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
