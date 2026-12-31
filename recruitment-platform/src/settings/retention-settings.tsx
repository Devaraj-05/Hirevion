"use client";

import {
  Button,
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
import { useId, useState } from "react";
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
} from "@/admin/retention/api";
import { searchCandidates } from "@/candidates/api";
import { QueryFailed } from "@/data/query-failed";
import { listInterviews } from "@/interviews/assigned-api";
import { NumberField } from "./fields";
import { SaveBar } from "./save-bar";
import { SettingsPage } from "./settings-page";
import { SettingsSection } from "./settings-section";

type RetentionClass = (typeof RETENTION_CLASSES)[number];
const LOWEST: Partial<Record<RetentionClass, number>> = { audit_logs: 365 };
// The photos of who took an interview are kept for days, never years (ADR-0162).
const HIGHEST: Partial<Record<RetentionClass, number>> = { identity_photos: 30 };
const mostOf = (key: RetentionClass) => HIGHEST[key] ?? 3650;
const FOUND_MAX = 8;

/** Settings > Data retention (D5-1 SP-22; PRD §84): how long each class of data is kept, and the
 * legal holds that keep a candidate's or an interview's data past it. */
export function RetentionSettings() {
  const t = useTranslations("admin.retention");
  const policy = useQuery({ queryKey: retentionKeys.policy, queryFn: getRetention });
  return (
    <SettingsPage intro={t("policyLead")} query={policy}>
      {(value) => (
        <>
          <Policy value={value} />
          <Holds />
        </>
      )}
    </SettingsPage>
  );
}

type Draft = Record<RetentionClass, string>;
const draftOf = (policy: RetentionPolicy): Draft =>
  Object.fromEntries(RETENTION_CLASSES.map((key) => [key, String(policy[key])])) as Draft;

function Policy({ value }: { value: RetentionPolicy }) {
  const t = useTranslations("admin.retention");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const [saved, setSaved] = useState(value);
  const [draft, setDraft] = useState(() => draftOf(value));
  const [tried, setTried] = useState(false);
  const [asking, setAsking] = useState(false);

  const wrong = (key: RetentionClass) => {
    const days = Number(draft[key]);
    return !/^\d+$/.test(draft[key].trim()) || days < (LOWEST[key] ?? 1) || days > mostOf(key);
  };
  const changed = RETENTION_CLASSES.some((key) => draft[key].trim() !== String(saved[key]));
  const anyWrong = RETENTION_CLASSES.some(wrong);
  const next = Object.fromEntries(
    RETENTION_CLASSES.map((key) => [key, Number(draft[key])]),
  ) as RetentionPolicy;
  // Keeping something for less long deletes what is already older: that can't be taken back.
  const shorter = RETENTION_CLASSES.filter((key) => !wrong(key) && next[key] < (saved[key] ?? 0));
  const save = useMutation({
    mutationFn: () => saveRetention(next),
    onSuccess: (stored) => {
      queryClient.setQueryData(retentionKeys.policy, stored);
      setSaved(stored);
      setDraft(draftOf(stored));
      setTried(false);
      setAsking(false);
      toast.success(t("saved"), {});
    },
    onError: (error) => {
      setAsking(false);
      problems.show(error);
    },
  });
  return (
    <form
      method="post"
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (!changed || anyWrong) return;
        if (shorter.length > 0) setAsking(true);
        else save.mutate();
      }}
    >
      <SettingsSection title={t("policyTitle")}>
        <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2">
          {RETENTION_CLASSES.map((key) => (
            <NumberField
              key={key}
              label={t("inDays", { what: t(`classes.${key}`) })}
              min={LOWEST[key] ?? 1}
              max={mostOf(key)}
              value={draft[key]}
              {...(key === "audit_logs" ? { hint: t("auditNote") } : {})}
              error={
                wrong(key) ? t("range", { low: LOWEST[key] ?? 1, high: mostOf(key) }) : undefined
              }
              onChange={(days) => setDraft((now) => ({ ...now, [key]: days }))}
            />
          ))}
        </div>
        <p className="text-muted-foreground text-sm">{t("notCovered")}</p>
      </SettingsSection>
      <SaveBar changed={changed} pending={save.isPending} problem={tried && anyWrong} />
      {asking ? (
        <Dialog open onOpenChange={(open) => (open ? undefined : setAsking(false))}>
          <DialogContent
            title={t("shorter.title")}
            description={t("shorter.lead")}
            closeLabel={t("shorter.cancel")}
          >
            <ul className="grid list-disc gap-1 pl-5 text-sm">
              {shorter.map((key) => (
                <li key={key}>
                  {t("shorter.line", {
                    what: t(`classes.${key}`),
                    from: saved[key] ?? 0,
                    to: next[key] ?? 0,
                  })}
                </li>
              ))}
            </ul>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => setAsking(false)}>
                {t("shorter.cancel")}
              </Button>
              <Button
                type="button"
                variant="danger"
                disabled={save.isPending}
                onClick={() => save.mutate()}
              >
                {t("shorter.confirm")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      ) : null}
    </form>
  );
}

function useSubject() {
  const t = useTranslations("admin.retention.holds");
  return (hold: LegalHold) =>
    hold.interview_reference
      ? t("interviewOf", {
          reference: hold.interview_reference,
          name: hold.candidate_name ?? t("erased"),
        })
      : t("everythingOf", { name: hold.candidate_name ?? t("erased") });
}

function Holds() {
  const t = useTranslations("admin.retention.holds");
  const format = useFormatter();
  const subject = useSubject();
  const holds = useQuery({ queryKey: retentionKeys.holds, queryFn: listHolds });
  const [placing, setPlacing] = useState(false);
  const [releasing, setReleasing] = useState<LegalHold | null>(null);
  return (
    <SettingsSection title={t("title")} hint={t("lead")}>
      {holds.isError ? (
        <QueryFailed onRetry={() => void holds.refetch()} />
      ) : !holds.data ? (
        <Skeleton className="h-16 w-full" />
      ) : holds.data.length === 0 ? (
        <EmptyState icon={<ShieldCheck />} title={t("empty")} description={t("emptyHint")} />
      ) : (
        <ul className="divide-y divide-separator text-sm">
          {holds.data.map((hold) => (
            <li key={hold.id} className="flex flex-wrap items-start justify-between gap-3 py-3">
              <div className="grid min-w-0 gap-0.5">
                <span className="font-medium">{subject(hold)}</span>
                <span className="whitespace-pre-wrap">{hold.reason}</span>
                <span className="text-muted-foreground text-xs">
                  {t("since", {
                    date: format.dateTime(new Date(hold.created_at), { dateStyle: "medium" }),
                  })}
                </span>
              </div>
              <Button
                size="sm"
                variant="secondary"
                aria-label={t("releaseOf", { subject: subject(hold) })}
                onClick={() => setReleasing(hold)}
              >
                {t("release")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      <Button variant="secondary" className="justify-self-start" onClick={() => setPlacing(true)}>
        {t("placeTitle")}
      </Button>
      {placing ? <PlaceDialog onClose={() => setPlacing(false)} /> : null}
      {releasing ? <ReleaseDialog hold={releasing} onClose={() => setReleasing(null)} /> : null}
    </SettingsSection>
  );
}

/** Finds the candidate or the interview by name, email or reference: nobody knows an id. */
function PlaceDialog({ onClose }: { onClose: () => void }) {
  const t = useTranslations("admin.retention.holds");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [kind, setKind] = useState<HoldSubject>("candidate");
  const [words, setWords] = useState("");
  const [asked, setAsked] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const found = useQuery({
    queryKey: ["legal-holds", "find", kind, asked],
    enabled: asked !== "",
    queryFn: async () => {
      if (kind === "candidate") {
        const page = await searchCandidates({ words: asked, limit: FOUND_MAX });
        return page.items.map((one) => ({ id: one.id, name: one.name, note: one.email ?? "" }));
      }
      const page = await listInterviews({ q: asked, limit: FOUND_MAX });
      return page.items.map((one) => ({
        id: one.id,
        name: `${one.reference} · ${one.candidate.name}`,
        note: one.job_title,
      }));
    },
  });
  const place = useMutation({
    mutationFn: () => placeHold(kind, chosen ?? "", reason.trim()),
    onSuccess: () => {
      toast.success(t("placed"), {});
      void queryClient.invalidateQueries({ queryKey: retentionKeys.holds });
      onClose();
    },
    onError: problems.show,
  });
  const find = () => {
    setChosen(null);
    setAsked(words.trim());
  };
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent title={t("placeTitle")} description={t("placeLead")} closeLabel={t("cancel")}>
        <form
          method="post"
          noValidate
          className="grid gap-4 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            setTried(true);
            if (chosen && reason.trim()) place.mutate();
          }}
        >
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-kind`}>{t("subjectType")}</Label>
            <NativeSelect
              id={`${id}-kind`}
              value={kind}
              onChange={(event) => {
                setKind(event.target.value as HoldSubject);
                setChosen(null);
                setAsked("");
              }}
              options={(["candidate", "interview"] as const).map((value) => ({
                value,
                label: t(`subjects.${value}`),
              }))}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-find`}>{t(`find.${kind}`)}</Label>
            <div className="flex gap-2">
              <Input
                id={`${id}-find`}
                type="search"
                value={words}
                maxLength={200}
                onChange={(event) => setWords(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key !== "Enter") return;
                  event.preventDefault();
                  find();
                }}
              />
              <Button
                type="button"
                variant="secondary"
                disabled={!words.trim() || found.isFetching}
                onClick={find}
              >
                {t("search")}
              </Button>
            </div>
          </div>
          {found.isError ? (
            <QueryFailed onRetry={() => void found.refetch()} />
          ) : found.data?.length === 0 ? (
            <p role="status">{t("nobody")}</p>
          ) : found.data ? (
            <fieldset className="grid gap-1">
              <legend className="mb-1.5 font-medium">{t(`choose.${kind}`)}</legend>
              {found.data.map((one) => (
                <label
                  key={one.id}
                  className="flex min-h-10 cursor-pointer items-center gap-3 rounded-md px-2 hover:bg-surface-muted"
                >
                  <input
                    type="radio"
                    name={`${id}-subject`}
                    className="size-4 accent-accent"
                    checked={chosen === one.id}
                    onChange={() => setChosen(one.id)}
                  />
                  <span className="grid min-w-0">
                    <span className="truncate">{one.name}</span>
                    <span className="truncate text-muted-foreground text-xs">{one.note}</span>
                  </span>
                </label>
              ))}
              {found.data.length === FOUND_MAX ? (
                <p className="text-muted-foreground text-xs">{t("moreFound")}</p>
              ) : null}
            </fieldset>
          ) : null}
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-reason`}>{t("reason")}</Label>
            <Textarea
              id={`${id}-reason`}
              maxLength={1000}
              value={reason}
              aria-invalid={(tried && !reason.trim()) || undefined}
              onChange={(event) => setReason(event.target.value)}
            />
          </div>
          {tried && (!chosen || !reason.trim()) ? (
            <p role="alert" className="text-danger text-xs">
              {t(chosen ? "reasonNeeded" : "subjectNeeded")}
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={place.isPending}>
              {t("place")}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ReleaseDialog({ hold, onClose }: { hold: LegalHold; onClose: () => void }) {
  const t = useTranslations("admin.retention.holds");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const subject = useSubject();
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
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        title={t("releaseTitle")}
        description={`${subject(hold)}. ${t("releaseLead")}`}
        closeLabel={t("cancel")}
      >
        <div className="grid gap-1.5">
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
