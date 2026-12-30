"use client";

import { Button, Dialog, DialogClose, DialogContent, DialogTrigger } from "@hirevion/ui";
import { useTranslations } from "next-intl";

const POINTS = {
  screening: ["does", "misses", "accuracy", "you"],
  interview: ["does", "mishears", "signals", "accuracy", "you"],
} as const;

/**
 * What the AI's scores rest on, where they go wrong and what is left to the reader, one click from
 * the scores themselves (audit Q150, ADR-0145; EU AI Act Articles 13 and 14(4)). The long version is
 * docs/legal/eu-ai-act/instructions-for-use.md: the two say the same.
 */
export function AiLimits({ about }: { about: keyof typeof POINTS }) {
  const t = useTranslations("aiLimits");
  return (
    <Dialog>
      <DialogTrigger className="inline-flex min-h-6 items-center justify-self-start text-primary text-xs underline">
        {t(`${about}.open`)}
      </DialogTrigger>
      <DialogContent
        title={t(`${about}.title`)}
        closeLabel={t("close")}
        footer={
          <DialogClose asChild>
            <Button variant="secondary">{t("close")}</Button>
          </DialogClose>
        }
      >
        <dl className="grid gap-4 text-sm">
          {POINTS[about].map((point) => (
            <div key={point} className="grid gap-1">
              <dt className="font-semibold">{t(`points.${point}`)}</dt>
              <dd className="text-muted-foreground">{t(`${about}.${point}`)}</dd>
            </div>
          ))}
        </dl>
      </DialogContent>
    </Dialog>
  );
}
