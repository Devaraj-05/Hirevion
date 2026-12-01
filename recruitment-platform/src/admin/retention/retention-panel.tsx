"use client";

import {
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Dialog,
  DialogContent,
  EmptyState,
  Input,
  Label,
  NativeSelect,
  Skeleton,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import {
  getRetention,
  type HoldSubject,
  type LegalHold,
  listHolds,
  placeHold,
  RETENTION_CLASSES,
  type RetentionPolicy,
  releaseHold,
  retentionKeys,
  saveRetention,
} from "./api";

/** Administration → Retention (D5-1 SP-22; PRD §84): how long each class of data is kept, and
 * the legal holds that keep a candidate's or an interview's data past it. */
export function RetentionPanel() {
  return (
    <div className="grid gap-6">
      <PolicyCard />
      <HoldsCard />
    </div>
  );
}

function PolicyCard() {
  const t = useTranslations("admin.retention");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const policy = useQuery({ queryKey: retentionKeys.policy, queryFn: getRetention });
  const [draft, setDraft] = useState<RetentionPolicy | null>(null);
  useEffect(() => {
    if (policy.data) setDraft(policy.data);
  }, [policy.data]);
  const save = useMutation({
    mutationFn: (next: RetentionPolicy) => saveRetention(next),
    onSuccess: (saved) => {
      queryClient.setQueryData(retentionKeys.policy, saved);
      toast.success(t("saved"), {});
    },
    onError: problems.show,
  });
  return (
    <Card className="max-w-3xl">
      <CardHeader>
        <CardTitle>{t("policyTitle")}</CardTitle>
        <p className="text-muted-foreground text-sm">{t("policyLead")}</p>
      </CardHeader>
      <CardContent>
        {!draft ? (
          <Skeleton className="h-48 w-full" />
        ) : (
          <form
            className="grid gap-4"
            onSubmit={(event) => {
              event.preventDefault();
              save.mutate(draft);
            }}
          >
            <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2">
              {RETENTION_CLASSES.map((key) => (
                <div key={key} className="grid gap-1">
                  <Label htmlFor={`${id}-${key}`}>{t(`classes.${key}`)}</Label>
                  <div className="flex items-center gap-2">
                    <Input
                      id={`${id}-${key}`}
                      type="number"
                      inputMode="numeric"
                      min={key === "audit_logs" ? 365 : 1}
                      max={3650}
                      required
                      value={draft[key]}
                      onChange={(event) =>
                        setDraft({ ...draft, [key]: Number(event.target.value) })
                      }
                      className="w-28"
                      aria-describedby={key === "audit_logs" ? `${id}-audit` : undefined}
                    />
                    <span className="text-muted-foreground text-sm">{t("days")}</span>
                  </div>
                  {key === "audit_logs" ? (
                    <p id={`${id}-audit`} className="text-muted-foreground text-xs">
                      {t("auditNote")}
                    </p>
                  ) : null}
                </div>
              ))}
            </div>
            <div>
              <Button type="submit" disabled={save.isPending}>
                {t("save")}
              </Button>
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

function HoldsCard() {
  const t = useTranslations("admin.retention.holds");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const format = useFormatter();
  const id = useId();
  const holds = useQuery({ queryKey: retentionKeys.holds, queryFn: listHolds });
  const [subjectType, setSubjectType] = useState<HoldSubject>("candidate");
  const [subjectId, setSubjectId] = useState("");
  const [reason, setReason] = useState("");
  const [releasing, setReleasing] = useState<LegalHold | null>(null);
  const place = useMutation({
    mutationFn: () => placeHold(subjectType, subjectId.trim(), reason.trim()),
    onSuccess: () => {
      setSubjectId("");
      setReason("");
      toast.success(t("placed"), {});
      void queryClient.invalidateQueries({ queryKey: retentionKeys.holds });
    },
    onError: problems.show,
  });
  return (
    <Card className="max-w-3xl">
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
        <p className="text-muted-foreground text-sm">{t("lead")}</p>
      </CardHeader>
      <CardContent className="grid gap-5">
        {holds.isPending ? (
          <Skeleton className="h-16 w-full" />
        ) : (holds.data ?? []).length === 0 ? (
          <EmptyState icon={<ShieldCheck />} title={t("empty")} description={t("emptyHint")} />
        ) : (
          <ul className="grid gap-2">
            {(holds.data ?? []).map((hold) => (
              <li
                key={hold.id}
                className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-border/70 p-3"
              >
                <div className="grid gap-0.5 text-sm">
                  <span className="font-medium">
                    {t(`subjects.${hold.subject_type as HoldSubject}`)}{" "}
                    <span className="font-mono text-muted-foreground text-xs">
                      {hold.subject_id}
                    </span>
                  </span>
                  <span>{hold.reason}</span>
                  <span className="text-muted-foreground text-xs">
                    {t("since", {
                      date: format.dateTime(new Date(hold.created_at), { dateStyle: "medium" }),
                    })}
                  </span>
                </div>
                <Button size="sm" variant="secondary" onClick={() => setReleasing(hold)}>
                  {t("release")}
                </Button>
              </li>
            ))}
          </ul>
        )}
        <form
          className="grid gap-3 border-border/70 border-t pt-4"
          onSubmit={(event) => {
            event.preventDefault();
            place.mutate();
          }}
        >
          <h3 className="font-semibold text-sm">{t("placeTitle")}</h3>
          <div className="grid gap-3 sm:grid-cols-[12rem_1fr]">
            <div className="grid gap-1">
              <Label htmlFor={`${id}-type`}>{t("subjectType")}</Label>
              <NativeSelect
                id={`${id}-type`}
                value={subjectType}
                onChange={(event) => setSubjectType(event.target.value as HoldSubject)}
                options={[
                  { value: "candidate", label: t("subjects.candidate") },
                  { value: "interview", label: t("subjects.interview") },
                ]}
              />
            </div>
            <div className="grid gap-1">
              <Label htmlFor={`${id}-subject`}>{t("subjectId")}</Label>
              <Input
                id={`${id}-subject`}
                required
                value={subjectId}
                onChange={(event) => setSubjectId(event.target.value)}
                className="font-mono"
              />
            </div>
          </div>
          <div className="grid gap-1">
            <Label htmlFor={`${id}-reason`}>{t("reason")}</Label>
            <Textarea
              id={`${id}-reason`}
              required
              maxLength={1000}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </div>
          <div>
            <Button type="submit" disabled={place.isPending || !subjectId.trim() || !reason.trim()}>
              {t("place")}
            </Button>
          </div>
        </form>
      </CardContent>
      {releasing ? <ReleaseDialog hold={releasing} onClose={() => setReleasing(null)} /> : null}
    </Card>
  );
}

function ReleaseDialog({ hold, onClose }: { hold: LegalHold; onClose: () => void }) {
  const t = useTranslations("admin.retention.holds");
  const shell = useTranslations("shell");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [reason, setReason] = useState("");
  const release = useMutation({
    mutationFn: () => releaseHold(hold.id, reason.trim()),
    onSuccess: () => {
      toast.success(t("released"), {});
      void queryClient.invalidateQueries({ queryKey: retentionKeys.holds });
      onClose();
    },
    onError: problems.show,
  });
  return (
    <Dialog open onOpenChange={(open) => (open ? null : onClose())}>
      <DialogContent title={t("releaseTitle")} closeLabel={shell("close")}>
        <p className="text-muted-foreground text-sm">{t("releaseLead")}</p>
        <div className="grid gap-1">
          <Label htmlFor={`${id}-why`}>{t("reason")}</Label>
          <Textarea
            id={`${id}-why`}
            maxLength={1000}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>
            {t("cancel")}
          </Button>
          <Button disabled={!reason.trim() || release.isPending} onClick={() => release.mutate()}>
            {t("releaseConfirm")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
