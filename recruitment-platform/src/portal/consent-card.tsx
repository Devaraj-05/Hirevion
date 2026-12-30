"use client";

import { Badge, Button, Dialog, DialogContent } from "@hirevion/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { type ConsentRecord, withdrawConsent } from "./api";
import { type Disclosure, isDisclosure } from "./disclosures";

type Item = ConsentRecord["items"][number];

/** The purposes whose files are deleted the moment they are taken back; a person deletes the rest. */
const RECORDINGS = new Set([
  "screen",
  "video",
  "audio",
  "third_eye",
  "identity_photo",
  "identity_document",
]);
const BEFORE = new Set(["scheduled", "invited"]);

/** One interview's consent: each thing the candidate agreed to or refused, with one button to take
 * it back, and what taking it back did. */
export function ConsentCard({ record: first }: { record: ConsentRecord }) {
  const t = useTranslations("portal.consent");
  const names = useTranslations("portal.consent.purposes");
  const format = useFormatter();
  const router = useRouter();
  const id = useId();
  const [record, setRecord] = useState(first);
  const [asking, setAsking] = useState<string[] | null>(null);
  const [working, setWorking] = useState(false);
  const [problem, setProblem] = useState<"running" | "limited" | "unavailable" | null>(null);
  const [done, setDone] = useState(false);

  const before = BEFORE.has(record.interview_status);
  const agreed = record.items.filter((item) => item.accepted).map((item) => item.purpose);
  const name = (purpose: string) =>
    isDisclosure(purpose) ? names(purpose as Disclosure) : purpose.replaceAll("_", " ");
  const list = (purposes: readonly string[]) => format.list(purposes.map(name));
  const when = (value: string) =>
    format.dateTime(new Date(value), { dateStyle: "medium", timeStyle: "short" });

  async function takeBack(purposes: string[]) {
    setWorking(true);
    setProblem(null);
    const result = await withdrawConsent(record.interview_id, purposes);
    setWorking(false);
    if (result.ok) {
      setRecord(result.record);
      setDone(true);
      setAsking(null);
      router.refresh();
    } else setProblem(result.reason);
  }

  const { deleted, asked = [], not_deleted: kept } = record.effects;
  const outcome: string[] = [];
  if (deleted) {
    outcome.push(
      t("deleted", {
        what: list(deleted.purposes),
        recordings: deleted.recordings,
        pictures: deleted.pictures,
      }),
    );
  }
  if (kept) outcome.push(t(`kept.${kept}`));
  if (asked.length > 0) outcome.push(t("asked", { what: list(asked) }));
  if (outcome.length === 0 && record.withdrawn_at) outcome.push(t("switchedOff"));

  return (
    <article aria-labelledby={`${id}-title`} className="surface-card bg-surface">
      <header className="grid gap-1 p-4">
        <h2 id={`${id}-title`} className="font-semibold text-lg">
          {t("title", { job: record.job_title, reference: record.interview_reference })}
        </h2>
        <p className="text-muted-foreground text-sm">
          {t("askedAt", { date: when(record.asked_at) })}
        </p>
        {record.basis === "combined" ? (
          <p className="max-w-prose text-muted-foreground text-sm">{t("combined")}</p>
        ) : null}
      </header>
      {record.withdrawn_at ? (
        <div
          role={done ? "status" : undefined}
          className="grid gap-1 border-border border-t bg-surface-muted px-4 py-3 text-sm"
        >
          <p className="font-medium">{t("withdrawnAt", { date: when(record.withdrawn_at) })}</p>
          {outcome.map((line) => (
            <p key={line}>{line}</p>
          ))}
          {record.effects.request ? (
            <p>
              <Link href="/requests" className="font-medium text-primary underline">
                {t("followRequest")}
              </Link>
            </p>
          ) : null}
        </div>
      ) : null}
      <ul className="grid border-border border-t">
        {record.items.map((item) => (
          <Row
            key={item.purpose}
            item={item}
            name={name(item.purpose)}
            canWithdraw={record.can_withdraw && !working}
            onWithdraw={() => {
              setProblem(null);
              setAsking([item.purpose]);
            }}
          />
        ))}
      </ul>
      <footer className="grid gap-3 p-4 text-sm">
        {Object.keys(record.policies).length > 0 ? <Shown record={record} /> : null}
        {record.can_withdraw ? null : <p>{t("running")}</p>}
        {record.can_withdraw && agreed.length > 1 ? (
          <div>
            <Button
              variant="secondary"
              onClick={() => {
                setProblem(null);
                setAsking(agreed);
              }}
            >
              {t("takeAllBack")}
            </Button>
          </div>
        ) : null}
      </footer>
      <Dialog open={asking !== null} onOpenChange={(open) => (open ? undefined : setAsking(null))}>
        {asking ? (
          <DialogContent
            title={t("confirmTitle", {
              what: asking.length === 1 ? name(asking[0] ?? "") : t("all"),
            })}
            closeLabel={t("cancel")}
            footer={
              <>
                <Button variant="secondary" onClick={() => setAsking(null)}>
                  {t("cancel")}
                </Button>
                <Button variant="danger" disabled={working} onClick={() => void takeBack(asking)}>
                  {t("confirm")}
                </Button>
              </>
            }
          >
            <ul className="grid list-disc gap-1.5 pl-5 text-sm">
              {effectsOf(asking, record, before).map((line) => (
                <li key={line}>{t(`will.${line}`)}</li>
              ))}
            </ul>
            {problem ? (
              <p role="alert" className="text-danger text-sm">
                {t(`problems.${problem}`)}
              </p>
            ) : null}
          </DialogContent>
        ) : null}
      </Dialog>
    </article>
  );
}

type Effect = "off" | "blocks" | "deletes" | "asks" | "lawful";

/** What taking `purposes` back will do, said before it is done. */
export function effectsOf(
  purposes: readonly string[],
  record: Pick<ConsentRecord, "items">,
  before: boolean,
): Effect[] {
  const needed = record.items.some((item) => item.required && purposes.includes(item.purpose));
  if (before) return needed ? ["blocks"] : ["off"];
  const effects: Effect[] = [];
  if (purposes.some((purpose) => RECORDINGS.has(purpose))) effects.push("deletes");
  if (purposes.some((purpose) => !RECORDINGS.has(purpose))) effects.push("asks");
  return [...effects, "lawful"];
}

function Row({
  item,
  name,
  canWithdraw,
  onWithdraw,
}: {
  item: Item;
  name: string;
  canWithdraw: boolean;
  onWithdraw: () => void;
}) {
  const t = useTranslations("portal.consent");
  const state = item.accepted ? "agreed" : item.withdrawn ? "withdrawn" : "refused";
  return (
    <li className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2 border-border border-b px-4 py-3 text-sm">
      <div className="grid min-w-0 flex-1 basis-72 gap-0.5">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-medium">{name}</h3>
          <Badge tone={item.accepted ? "info" : "neutral"}>{t(`state.${state}`)}</Badge>
        </div>
        {item.text ? <p className="max-w-prose text-muted-foreground">{item.text}</p> : null}
      </div>
      {item.accepted ? (
        <Button
          variant="secondary"
          size="sm"
          disabled={!canWithdraw}
          aria-label={t("takeBackName", { what: name })}
          onClick={onWithdraw}
        >
          {t("takeBack")}
        </Button>
      ) : null}
    </li>
  );
}

/** The policies as they were when the candidate answered, each opening that version. */
function Shown({ record }: { record: ConsentRecord }) {
  const t = useTranslations("portal.consent");
  const titles = useTranslations("portal.policyPage.titles");
  return (
    <div className="grid gap-1">
      <p className="text-muted-foreground">{t("policies")}</p>
      <ul className="flex flex-wrap gap-x-5 gap-y-1">
        {Object.entries(record.policies).map(([key, version]) => (
          <li key={key}>
            <Link
              href={`/notices/${key}?version=${version}`}
              className="inline-flex min-h-6 items-center text-primary underline"
            >
              {titles(key as "privacy")}
            </Link>
            {record.changed_policies.includes(key) ? (
              <span className="text-muted-foreground"> {t("changedSince")}</span>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
