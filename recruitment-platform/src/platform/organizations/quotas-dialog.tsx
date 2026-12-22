"use client";

import { Button, Dialog, DialogContent, Input, Label, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { type FormEvent, useEffect, useId, useState } from "react";
import { meterKey } from "@/admin/ai/ai-panel";
import { aiKeys, getQuotas, saveQuotas } from "@/admin/ai/api";
import type { OrganizationListing } from "@/admin/api";
import { useAdminProblem } from "@/admin/problems";

/** The meters the platform can limit per month (ADR-0058). */
export const QUOTA_METERS = [
  "ai.cost.usd",
  "ai.llm.input_tokens",
  "ai.llm.output_tokens",
  "storage.bytes",
] as const;
type QuotaMeter = (typeof QUOTA_METERS)[number];
type Draft = Record<QuotaMeter, string>;

const EMPTY: Draft = {
  "ai.cost.usd": "",
  "ai.llm.input_tokens": "",
  "ai.llm.output_tokens": "",
  "storage.bytes": "",
};

/** A limit as typed: no grouping and no exponent (1e-7 reads as 0.0000001). */
export function plain(value: number): string {
  return value.toLocaleString("en-US", { useGrouping: false, maximumFractionDigits: 20 });
}

/** Empty means no limit; otherwise a number of zero or more. */
export function validLimit(value: string): boolean {
  const trimmed = value.trim();
  return trimmed === "" || (/^\d+(\.\d+)?$/.test(trimmed) && Number(trimmed) <= 1e12);
}

/** The platform sets an organisation's monthly limits (D5-3 SP-22), seeing this month's use. */
export function QuotasDialog({
  organization,
  onClose,
}: {
  organization: OrganizationListing;
  onClose: () => void;
}) {
  const t = useTranslations("platform.quotas");
  const usageT = useTranslations("admin.usage");
  const common = useTranslations("admin.common");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const usage = useQuery({
    queryKey: aiKeys.quotas(organization.id),
    queryFn: () => getQuotas(organization.id),
  });
  const [draft, setDraft] = useState<Draft | null>(null);
  useEffect(() => {
    if (!usage.data || draft !== null) return;
    const next = { ...EMPTY };
    for (const meter of usage.data.meters) {
      if ((QUOTA_METERS as readonly string[]).includes(meter.meter) && meter.limit != null) {
        next[meter.meter as QuotaMeter] = plain(meter.limit);
      }
    }
    setDraft(next);
  }, [usage.data, draft]);
  const save = useMutation({
    mutationFn: (limits: Record<string, string | null>) => saveQuotas(organization.id, limits),
    onSuccess: () => {
      toast.success(t("saved", { name: organization.name }), {});
      void queryClient.invalidateQueries({ queryKey: aiKeys.quotas(organization.id) });
      onClose();
    },
    onError: problems.show,
  });
  const used = (meter: QuotaMeter) =>
    usage.data?.meters.find((entry) => entry.meter === meter)?.this_month ?? 0;
  const valid = draft !== null && QUOTA_METERS.every((meter) => validLimit(draft[meter]));

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!draft || !valid) return;
    save.mutate(
      Object.fromEntries(
        QUOTA_METERS.map((meter) => [
          meter,
          draft[meter].trim() === "" ? null : draft[meter].trim(),
        ]),
      ),
    );
  }

  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("title", { name: organization.name })}
        description={t("description")}
        closeLabel={common("close")}
      >
        {draft === null ? (
          <Skeleton className="h-48 w-full" />
        ) : (
          <form method="post" className="grid gap-4" onSubmit={submit}>
            {QUOTA_METERS.map((meter) => (
              <div key={meter} className="grid gap-1">
                <Label htmlFor={`${id}-${meter}`}>{usageT(meterKey(meter))}</Label>
                <Input
                  id={`${id}-${meter}`}
                  type="text"
                  inputMode="decimal"
                  placeholder={t("noLimit")}
                  value={draft[meter]}
                  aria-invalid={!validLimit(draft[meter])}
                  aria-describedby={`${id}-${meter}-used`}
                  onChange={(event) => setDraft({ ...draft, [meter]: event.target.value })}
                />
                <span id={`${id}-${meter}-used`} className="text-muted-foreground text-xs">
                  {t("usedThisMonth", { used: format.number(used(meter)) })}
                </span>
              </div>
            ))}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={onClose}>
                {common("cancel")}
              </Button>
              <Button type="submit" disabled={!valid || save.isPending}>
                {common("save")}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
