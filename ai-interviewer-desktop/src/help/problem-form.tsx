import { Checkbox, Label, Textarea } from "@hirevion/ui";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { useFormatter, useTranslations } from "use-intl";
import { type AppInfo, commands } from "../native/commands";
import { type ErrorKey, errorKey } from "../screens/errors";
import { Button, Notice } from "../ui/kit";
import { useScrolls } from "../ui/scroll-text";
import { HELP_TEXT_MAX } from "./live-help";
import { Choice } from "./person";
import { canSend, type ProblemSent, problemReport, shownLog } from "./problem";
import type { HelpTopic } from "./provider";

interface Shown {
  info: AppInfo;
  log: string;
}

/** The app and its log, read once: what the candidate reads here is what is sent. */
function useShown(): Shown | "failed" | null {
  const [shown, setShown] = useState<Shown | "failed" | null>(null);
  useEffect(() => {
    let live = true;
    Promise.all([commands.appInfo(), commands.problemLog()]).then(
      ([info, log]) => {
        if (live) setShown({ info, log: shownLog(log) });
      },
      () => {
        if (live) setShown("failed");
      },
    );
    return () => {
      live = false;
    };
  }, []);
  return shown;
}

function Log({ shown }: { shown: Shown }) {
  const t = useTranslations("help.problem");
  const place = useRef<HTMLPreElement>(null);
  const scrolls = useScrolls(place);
  return (
    <pre
      ref={place}
      role="log"
      aria-live="off"
      aria-label={t("log")}
      tabIndex={scrolls ? 0 : undefined}
      className="max-h-48 select-all overflow-auto whitespace-pre-wrap break-words rounded-[4px] border border-border bg-muted p-3 font-mono text-[0.8rem] leading-snug"
    >
      {`${t("app", { version: shown.info.version, os: shown.info.os })}\n${shown.log}`}
    </pre>
  );
}

/**
 * A technical problem for the hiring team, with the app's log (ADR-0174): the candidate reads
 * what would be sent, agrees, and gets a reference to quote. Asking a person is another thing:
 * this waits for no answer and doesn't pause the interview.
 */
export function ProblemForm({
  topics,
  company,
  onDone,
}: {
  topics: readonly HelpTopic[];
  company: string;
  onDone: () => void;
}) {
  const t = useTranslations("help.problem");
  const which = useTranslations("help.person");
  const errors = useTranslations("errors");
  const format = useFormatter();
  const id = useId();
  const shown = useShown();
  const [about, setAbout] = useState(topics[0]?.id ?? "");
  const [note, setNote] = useState("");
  const [agreed, setAgreed] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<ErrorKey | null>(null);
  const [sent, setSent] = useState<ProblemSent | null>(null);

  if (sent) {
    return (
      <div className="grid gap-4">
        <Notice role="status" tone="success">
          {t("sent", { company })}
        </Notice>
        <p>
          {t("reference")}{" "}
          <span className="select-all font-semibold tabular-nums">{sent.reference}</span>
        </p>
        <p className="text-muted-foreground">
          {t("kept", { date: format.dateTime(new Date(sent.kept_until), { dateStyle: "long" }) })}
        </p>
        <Button className="w-fit" onClick={onDone}>
          {t("done")}
        </Button>
      </div>
    );
  }
  if (shown === null) return <p className="text-muted-foreground">{t("reading")}</p>;
  const log = shown === "failed" ? "" : shown.log;

  async function send(event: FormEvent) {
    event.preventDefault();
    if (shown === null || shown === "failed" || !canSend(agreed, note, log)) return;
    setSending(true);
    setError(null);
    try {
      setSent(await commands.reportProblem(about, problemReport(shown.info, note, log)));
    } catch (failure) {
      setError(errorKey(failure));
    } finally {
      setSending(false);
    }
  }

  return (
    <form className="grid gap-4" onSubmit={(event) => void send(event)}>
      <p className="text-muted-foreground">{t("body", { company })}</p>
      {topics.length > 1 ? (
        <Choice
          legend={which("which")}
          name={`${id}-about`}
          value={about}
          onChange={setAbout}
          options={topics.map((topic) => ({ value: topic.id, label: topic.jobTitle }))}
        />
      ) : null}
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-note`}>{which("note")}</Label>
        <Textarea
          id={`${id}-note`}
          rows={2}
          maxLength={HELP_TEXT_MAX}
          className="rounded-[4px] text-[0.95rem]"
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </div>
      {shown === "failed" ? (
        <Notice role="alert" tone="danger">
          {t("noLog")}
        </Notice>
      ) : (
        <div className="grid gap-1.5">
          <p className="font-medium">{t("shown")}</p>
          <Log shown={shown} />
        </div>
      )}
      <div className="flex items-start gap-3">
        <Checkbox
          id={`${id}-agree`}
          className="mt-0.5 size-5"
          checked={agreed}
          onCheckedChange={(checked) => setAgreed(checked === true)}
        />
        <Label htmlFor={`${id}-agree`} className="font-normal text-[0.95rem] leading-snug">
          {t("agree", { company })}
        </Label>
      </div>
      {error ? (
        <Notice role="alert" tone="danger">
          {errors(error)}
        </Notice>
      ) : null}
      <div className="flex gap-2">
        <Button
          type="submit"
          disabled={sending || shown === "failed" || !canSend(agreed, note, log)}
        >
          {t(sending ? "sending" : "send")}
        </Button>
        <Button variant="secondary" onClick={onDone}>
          {t("cancel")}
        </Button>
      </div>
    </form>
  );
}

/** Before signing in nobody can be told who it is from: the same text, to put in an email. */
export function ProblemText({ onDone }: { onDone: () => void }) {
  const t = useTranslations("help.problem");
  const shown = useShown();
  return (
    <div className="grid gap-4">
      <p className="text-muted-foreground">{t("copy")}</p>
      {shown === null ? (
        <p className="text-muted-foreground">{t("reading")}</p>
      ) : shown === "failed" ? (
        <Notice role="alert" tone="danger">
          {t("noLog")}
        </Notice>
      ) : (
        <Log shown={shown} />
      )}
      <Button variant="secondary" className="w-fit" onClick={onDone}>
        {t("cancel")}
      </Button>
    </div>
  );
}
