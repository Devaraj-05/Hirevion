"use client";

import { Button } from "@hirevion/ui";
import { useRouter } from "next/navigation";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { changeFutureJobs, type FutureJobs, replyToInvitation } from "./api";

/** Being kept for future jobs (ADR-0144): the candidate's own yes or no, on its own and never a
 * condition of anything, and the jobs the company asked them about since. */
export function FutureJobsPanel({ state: first }: { state: FutureJobs }) {
  const t = useTranslations("portal.futureJobs");
  const format = useFormatter();
  const router = useRouter();
  const id = useId();
  const [state, setState] = useState(first);
  const [working, setWorking] = useState(false);
  const [told, setTold] = useState<"agreed" | "takenBack" | "applied" | "declined" | null>(null);
  const [problem, setProblem] = useState<"changed" | "closed" | "limited" | "unavailable" | null>(
    null,
  );
  const day = (value: string) => format.dateTime(new Date(value), { dateStyle: "long" });

  async function run(
    call: () => ReturnType<typeof changeFutureJobs>,
    done: "agreed" | "takenBack" | "applied" | "declined",
  ) {
    setWorking(true);
    setProblem(null);
    setTold(null);
    const result = await call();
    setWorking(false);
    if (result.ok) {
      setState(result.state);
      setTold(done);
    } else {
      setProblem(result.reason);
    }
    router.refresh();
  }

  return (
    <div className="grid gap-6">
      <p role="status" className="empty:hidden">
        {told ? t(`told.${told}`) : null}
      </p>
      {problem ? (
        <p role="alert" className="text-danger text-sm">
          {t(`problems.${problem}`)}
        </p>
      ) : null}
      {state.invitations.length > 0 ? (
        <section aria-labelledby={`${id}-asked`} className="grid gap-3">
          <h2 id={`${id}-asked`} className="font-semibold text-lg">
            {t("invitations")}
          </h2>
          <ul className="grid gap-3">
            {state.invitations.map((job) => (
              <li key={job.id} className="surface-card grid gap-3 bg-surface p-4 text-sm">
                <div className="grid gap-0.5">
                  <h3 className="font-semibold text-base">{job.job_title}</h3>
                  {job.location ? <p>{job.location}</p> : null}
                  <p className="text-muted-foreground">
                    {t("askedOn", { date: day(job.asked_at) })}
                  </p>
                </div>
                <p>{t("applyHint")}</p>
                <div className="flex flex-wrap gap-2">
                  <Button
                    disabled={working}
                    aria-label={t("applyTo", { job: job.job_title })}
                    onClick={() => void run(() => replyToInvitation(job.id, true), "applied")}
                  >
                    {t("apply")}
                  </Button>
                  <Button
                    variant="secondary"
                    disabled={working}
                    aria-label={t("declineTo", { job: job.job_title })}
                    onClick={() => void run(() => replyToInvitation(job.id, false), "declined")}
                  >
                    {t("decline")}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      <section
        aria-labelledby={`${id}-kept`}
        className="surface-card grid gap-3 bg-surface p-4 text-sm"
      >
        <h2 id={`${id}-kept`} className="font-semibold text-lg">
          {t(state.kept ? "keptTitle" : "askTitle")}
        </h2>
        <p className="max-w-prose">{state.wording}</p>
        {state.kept && state.given_at && state.keep_until ? (
          <p className="text-muted-foreground">
            {t("agreedOn", { date: day(state.given_at), until: day(state.keep_until) })}
          </p>
        ) : (
          <p className="text-muted-foreground">{t("free")}</p>
        )}
        <div className="flex flex-wrap gap-2">
          {state.kept ? (
            <Button
              variant="secondary"
              disabled={working}
              onClick={() => void run(() => changeFutureJobs(null), "takenBack")}
            >
              {t("takeBack")}
            </Button>
          ) : (
            <Button
              disabled={working}
              onClick={() => void run(() => changeFutureJobs(state.notice_version), "agreed")}
            >
              {t("agree")}
            </Button>
          )}
        </div>
      </section>
    </div>
  );
}
