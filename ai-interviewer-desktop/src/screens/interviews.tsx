import { Dialog, DialogContent } from "@hirevion/ui";
import { useEffect, useState } from "react";
import { useFormatter, useTranslations } from "use-intl";
import { type SupportContact, supportContact } from "../checks/app-list";
import { due, formatRejoin, listed, offerFor, rejoinSecondsLeft } from "../interview/attempt";
import { organizationLabel } from "../native/brand";
import { commands, type InterviewSummary, type Profile } from "../native/commands";
import { Expectations, SupportLine } from "../ui/help";
import { Button, Panel, ScreenTitle, TextButton } from "../ui/kit";
import { AdjustmentForm } from "./adjustment";

/** Whether an interview can be started now, and how long until it opens. */
export function windowState(interview: InterviewSummary, nowMs: number) {
  const opens = Date.parse(interview.starts_at);
  const closes = Date.parse(interview.expires_at);
  if (nowMs >= closes) return { open: false, closed: true, msUntilOpen: 0 } as const;
  return { open: nowMs >= opens, closed: false, msUntilOpen: Math.max(0, opens - nowMs) } as const;
}

/** "2 h 05 min", "4 min 10 s": the countdown on a window that hasn't opened. */
export function formatCountdown(ms: number): string {
  const seconds = Math.ceil(ms / 1000);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  if (hours >= 48) return `${Math.round(seconds / 86_400)} days`;
  if (hours > 0) return `${hours} h ${String(minutes).padStart(2, "0")} min`;
  return `${minutes} min ${String(rest).padStart(2, "0")} s`;
}

const CHOOSING_MS = 15_000;
const OPENING_MS = 2_000;

function useNow(intervalMs: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);
  return now;
}

/** The candidate's interviews with their windows (PRD §26 "Load Interview"). */
export function InterviewsScreen({
  profile,
  onStart,
  onRejoin,
  onProfile,
  onError,
}: {
  profile: Profile;
  onStart: (interviewId: string) => void;
  onRejoin: (interviewId: string) => void;
  onProfile: (profile: Profile) => void;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("interviews");
  const now = useNow(1000);
  // The list is the server's every time it shows (C8-9): a submitted interview drops out of it.
  useEffect(() => {
    let live = true;
    commands
      .profile()
      .then((fresh) => {
        if (live) onProfile(fresh);
      })
      .catch((error: unknown) => {
        if (live) onError(error); // a lost session goes back to sign-in
      });
    return () => {
      live = false;
    };
  }, [onProfile, onError]);
  const open = profile.interviews.filter((interview) => listed(interview, now));
  // A time chosen in the browser meanwhile shows here by itself.
  const choosing = open.some((interview) => offerFor(interview, now) === "choose");
  useEffect(() => {
    if (!choosing) return;
    const timer = window.setInterval(() => {
      commands.profile().then(onProfile, () => undefined);
    }, CHOOSING_MS);
    return () => window.clearInterval(timer);
  }, [choosing, onProfile]);
  // When its time comes, the server says whether it is open. It is asked until it does: this
  // computer's clock may be a little ahead of it.
  const opening = open.some((interview) => due(interview, now));
  useEffect(() => {
    if (!opening) return;
    const ask = () => void commands.profile().then(onProfile, () => undefined);
    ask();
    const timer = window.setInterval(ask, OPENING_MS);
    return () => window.clearInterval(timer);
  }, [opening, onProfile]);

  const company = organizationLabel(profile.organization);
  const support = supportContact(profile.organization);

  return (
    <div className="grid gap-8">
      <ScreenTitle
        title={t("title")}
        lead={t("lead", { name: profile.candidate.name, count: open.length })}
      />
      {open.length === 0 ? (
        <Panel className="grid gap-1 p-6">
          <h2 className="font-semibold">{t("emptyTitle")}</h2>
          <p className="text-muted-foreground">{t("empty")}</p>
          <p className="text-muted-foreground">
            <SupportLine support={support} />
          </p>
        </Panel>
      ) : (
        <Panel>
          <ul className="divide-y divide-border">
            {open.map((interview) => (
              <InterviewRow
                key={interview.id}
                interview={interview}
                company={company}
                support={support}
                now={now}
                onStart={onStart}
                onRejoin={onRejoin}
                onError={onError}
              />
            ))}
          </ul>
        </Panel>
      )}
      {open.length > 0 ? (
        <section aria-labelledby="expect-title" className="grid gap-4">
          <h2 id="expect-title" className="font-semibold text-[1.15rem]">
            {t("expect")}
          </h2>
          <Expectations className="md:grid-cols-2 md:gap-x-10" />
        </section>
      ) : null}
    </div>
  );
}

/** One interview: what it is, when, what it needs, what the candidate may do now, and a way to ask
 * for an adjustment before they prepare (C8-43). */
function InterviewRow({
  interview,
  company,
  support,
  now,
  onStart,
  onRejoin,
  onError,
}: {
  interview: InterviewSummary;
  company: string;
  support: SupportContact | null;
  now: number;
  onStart: (interviewId: string) => void;
  onRejoin: (interviewId: string) => void;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("interviews");
  const format = useFormatter();
  const [asking, setAsking] = useState(false);
  const window = windowState(interview, now);
  const offer = offerFor(interview, now);
  const when = (iso: string) =>
    format.dateTime(new Date(iso), { dateStyle: "medium", timeStyle: "short" });
  const facts = [
    company,
    t("duration", { minutes: interview.duration_minutes }),
    interview.coding ? t("coding") : null,
    interview.third_eye === "required" ? t("thirdEyeRequired") : null,
    interview.third_eye === "optional" ? t("thirdEyeOptional") : null,
  ].filter((fact) => fact !== null);
  return (
    <li className="grid gap-5 p-6 md:grid-cols-[minmax(0,1fr)_auto] md:items-center">
      <div className="grid gap-2.5">
        <h2 className="font-semibold text-[1.2rem] leading-snug">{interview.job_title}</h2>
        <ul className="flex flex-wrap gap-x-5 gap-y-1 text-muted-foreground">
          {facts.map((fact) => (
            <li key={fact}>{fact}</li>
          ))}
        </ul>
        <p>
          {offer === "choose"
            ? t("chooseUntil", { date: when(interview.expires_at) })
            : window.open
              ? t("closes", { date: when(interview.expires_at) })
              : t("opens", { date: when(interview.starts_at) })}
        </p>
        {offer === "choose" && interview.choose_time_at ? (
          <p className="max-w-[46ch] text-muted-foreground">
            {t.rich("chooseHow", {
              site: () => (
                <strong className="select-text font-medium text-foreground">
                  {new URL(interview.choose_time_at ?? "").host}
                </strong>
              ),
            })}
          </p>
        ) : null}
        {offer === "start" || offer === "wait" ? (
          <TextButton onClick={() => setAsking(true)}>{t("adjust")}</TextButton>
        ) : null}
      </div>
      <InterviewAction
        interview={interview}
        now={now}
        msUntilOpen={window.msUntilOpen}
        onStart={onStart}
        onRejoin={onRejoin}
      />
      <Dialog open={asking} onOpenChange={setAsking}>
        <DialogContent
          title={t("adjustTitle")}
          description={t("adjustLead", { company })}
          closeLabel={t("closeDialog")}
        >
          {/* The request goes with the interview's own session, which exists only once its
              window is open; before that the company is a message away. */}
          {offer === "start" ? (
            <AdjustmentForm interviewId={interview.id} onError={onError} />
          ) : (
            <p>
              {t("adjustLater")} <SupportLine support={support} />
            </p>
          )}
        </DialogContent>
      </Dialog>
    </li>
  );
}

/** The row's action, from what the server allows (one attempt, C8-9). */
function InterviewAction({
  interview,
  now,
  msUntilOpen,
  onStart,
  onRejoin,
}: {
  interview: InterviewSummary;
  now: number;
  msUntilOpen: number;
  onStart: (interviewId: string) => void;
  onRejoin: (interviewId: string) => void;
}) {
  const t = useTranslations("interviews");
  const offer = offerFor(interview, now);
  if (offer === "start") {
    return (
      <Button size="lg" onClick={() => onStart(interview.id)}>
        {t("start")}
      </Button>
    );
  }
  if (offer === "rejoin") {
    const left = rejoinSecondsLeft(interview, now);
    return (
      <div className="grid justify-items-end gap-1.5">
        <Button size="lg" onClick={() => onRejoin(interview.id)}>
          {t("rejoin")}
        </Button>
        {left !== null ? (
          <p className="text-muted-foreground tabular-nums" aria-live="polite">
            {t("rejoinWithin", { time: formatRejoin(left) })}
          </p>
        ) : null}
      </div>
    );
  }
  if (offer === "elsewhere") {
    return <p className="font-medium text-muted-foreground">{t("elsewhere")}</p>;
  }
  if (offer === "needs-app") {
    return <p className="font-medium text-muted-foreground">{t("needsApp")}</p>;
  }
  if (offer === "choose") {
    return <p className="font-medium">{t("chooseFirst")}</p>;
  }
  return (
    <p className="font-medium tabular-nums" aria-live="polite">
      {t("startsIn", { time: formatCountdown(msUntilOpen) })}
    </p>
  );
}
