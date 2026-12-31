import { cn, Label, RadioGroup, RadioItem, Textarea } from "@hirevion/ui";
import { type FormEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useFormatter, useTranslations } from "use-intl";
import type { SupportContact } from "../checks/app-list";
import { HELP_REASONS, type HelpReason, type HelpRequest } from "../native/commands";
import { type ErrorKey, errorKey } from "../screens/errors";
import { Button, Notice } from "../ui/kit";
import { useScrolls } from "../ui/scroll-text";
import { HELP_TEXT_MAX } from "./live-help";
import type { LiveHelp } from "./provider";

/** Runs one call at a time and keeps what went wrong with it. */
function useSending() {
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<ErrorKey | null>(null);
  const run = async (call: () => Promise<void>): Promise<boolean> => {
    setSending(true);
    setError(null);
    try {
      await call();
      return true;
    } catch (failure) {
      setError(errorKey(failure));
      return false;
    } finally {
      setSending(false);
    }
  };
  return { sending, error, run };
}

function Failed({ error }: { error: ErrorKey | null }) {
  const errors = useTranslations("errors");
  return error ? (
    <Notice role="alert" tone="danger">
      {errors(error)}
    </Notice>
  ) : null;
}

/** Asking a person: what it is about, in one choice, and a few words if they like. */
export function AskForm({
  help,
  interview,
  onSent,
  onCancel,
}: {
  help: LiveHelp;
  interview: boolean;
  onSent: () => void;
  onCancel: () => void;
}) {
  const t = useTranslations("help.person");
  const id = useId();
  const [about, setAbout] = useState(help.topics[0]?.id ?? "");
  const [reason, setReason] = useState<HelpReason | null>(null);
  const [note, setNote] = useState("");
  const { sending, error, run } = useSending();

  async function send(event: FormEvent) {
    event.preventDefault();
    if (reason && (await run(() => help.ask(about, reason, note.trim())))) onSent();
  }

  return (
    <form className="grid gap-4" onSubmit={(event) => void send(event)}>
      <p className="text-muted-foreground">{t("body", { company: help.company })}</p>
      {help.topics.length > 1 ? (
        <Choice
          legend={t("which")}
          name={`${id}-about`}
          value={about}
          onChange={setAbout}
          options={help.topics.map((topic) => ({ value: topic.id, label: topic.jobTitle }))}
        />
      ) : null}
      <Choice
        legend={t("what")}
        name={`${id}-reason`}
        value={reason ?? ""}
        onChange={(value) => setReason(value as HelpReason)}
        options={HELP_REASONS.map((value) => ({ value, label: t(`reasons.${value}`) }))}
      />
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-note`}>{t("note")}</Label>
        <Textarea
          id={`${id}-note`}
          rows={2}
          maxLength={HELP_TEXT_MAX}
          className="rounded-[4px] text-[0.95rem]"
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </div>
      {interview ? <p className="text-muted-foreground">{t("pauses")}</p> : null}
      <Failed error={error} />
      <div className="flex gap-2">
        <Button type="submit" disabled={sending || !reason}>
          {t(sending ? "sending" : "ask")}
        </Button>
        <Button variant="secondary" onClick={onCancel}>
          {t("cancel")}
        </Button>
      </div>
    </form>
  );
}

export function Choice({
  legend,
  name,
  value,
  onChange,
  options,
}: {
  legend: string;
  name: string;
  value: string;
  onChange: (value: string) => void;
  options: { value: string; label: string }[];
}) {
  return (
    <fieldset>
      <legend className="mb-2 font-medium">{legend}</legend>
      <RadioGroup value={value} onValueChange={onChange} aria-label={legend} className="gap-2.5">
        {options.map((option) => (
          <div key={option.value} className="flex items-start gap-2.5">
            <RadioItem
              id={`${name}-${option.value}`}
              value={option.value}
              className="mt-[0.2rem] flex-none"
            />
            <Label
              htmlFor={`${name}-${option.value}`}
              className="font-normal text-[0.95rem] leading-snug"
            >
              {option.label}
            </Label>
          </div>
        ))}
      </RadioGroup>
    </fieldset>
  );
}

/** What was written. New words are said to a screen reader, and the keyboard can scroll them. */
function Messages({ label, children }: { label: string; children: ReactNode }) {
  const place = useRef<HTMLDivElement>(null);
  const scrolls = useScrolls(place);
  return (
    <div
      ref={place}
      role="log"
      aria-label={label}
      {...(scrolls ? { tabIndex: 0 } : {})}
      className="max-h-[34vh] overflow-y-auto overscroll-contain border-border border-y py-3"
    >
      <ol className="grid gap-3">{children}</ol>
    </div>
  );
}

/**
 * The conversation with the hiring team: whether they were told, have seen it and answered, what
 * was written, and the ways on. The interview's own state (it waits, until when) is said first.
 */
export function Conversation({
  help,
  request,
  support,
}: {
  help: LiveHelp;
  request: HelpRequest;
  support: SupportContact | null;
}) {
  const t = useTranslations("help.person");
  const format = useFormatter();
  const { stage, waitingUntil } = help;
  const company = help.answer?.company ?? help.company;
  const email = help.answer?.support_email ?? support?.email;
  const name = request.messages.findLast((message) => message.sender === "team")?.author;
  const { sending, error, run } = useSending();
  // What was just asked is said where the form was: the reader and the keyboard go there.
  const status = useRef<HTMLParagraphElement>(null);
  useEffect(() => status.current?.focus(), []);

  const said =
    stage === "answered" && name ? t("answeredBy", { name, company }) : t(stage, { company });
  return (
    <div className="grid gap-4">
      <div className="grid gap-1">
        <p ref={status} tabIndex={-1} role="status" className="font-medium outline-none">
          {said}
        </p>
        {waitingUntil ? (
          <p className="text-muted-foreground">
            {t("paused", {
              time: format.dateTime(new Date(waitingUntil), { timeStyle: "short" }),
            })}
          </p>
        ) : null}
      </div>
      {request.overdue && stage !== "answered" && stage !== "solved" ? (
        <Notice>
          {email ? t.rich("overdue", { email, address: Address }) : t("overdueNoAddress")}
        </Notice>
      ) : null}
      {request.messages.length > 0 ? (
        <Messages label={t("messages")}>
          {request.messages.map((message) => (
            <li key={message.id} className="grid gap-0.5">
              <p className="text-[0.85rem] text-muted-foreground">
                <span
                  className={cn("font-semibold", message.sender === "team" && "text-foreground")}
                >
                  {message.sender === "candidate" ? t("you") : (message.author ?? company)}
                </span>{" "}
                <time dateTime={message.sent_at}>
                  {format.dateTime(new Date(message.sent_at), { timeStyle: "short" })}
                </time>
              </p>
              <p className="whitespace-pre-wrap break-words">{message.text}</p>
            </li>
          ))}
        </Messages>
      ) : null}
      {stage === "solved" ? null : <WriteForm help={help} company={company} />}
      <Failed error={error} />
      <div className="flex flex-wrap gap-2">
        {waitingUntil ? (
          <Button
            disabled={sending}
            onClick={() =>
              void run(help.carryOn).then((done) => {
                if (done) help.setOpen(false);
              })
            }
          >
            {t("continue")}
          </Button>
        ) : null}
        {stage === "solved" ? (
          <Button variant="secondary" onClick={help.again}>
            {t("again")}
          </Button>
        ) : (
          <Button
            variant="secondary"
            disabled={sending}
            onClick={() =>
              void run(help.close).then((done) => {
                if (done) help.setOpen(false);
              })
            }
          >
            {t("done")}
          </Button>
        )}
      </div>
    </div>
  );
}

/** The company's own address, whole, to copy: the app opens no mail program. */
const Address = (chunks: React.ReactNode) => (
  <span className="select-all break-all font-medium">{chunks}</span>
);

function WriteForm({ help, company }: { help: LiveHelp; company: string }) {
  const t = useTranslations("help.person");
  const id = useId();
  const [text, setText] = useState("");
  const { sending, error, run } = useSending();

  async function send() {
    const words = text.trim();
    if (words && !sending && (await run(() => help.write(words)))) setText("");
  }

  return (
    <form
      className="grid gap-1.5"
      onSubmit={(event) => {
        event.preventDefault();
        void send();
      }}
    >
      <Label htmlFor={id}>{t("write", { company })}</Label>
      <div className="flex items-end gap-2">
        <Textarea
          id={id}
          rows={2}
          maxLength={HELP_TEXT_MAX}
          className="min-w-0 flex-1 rounded-[4px] text-[0.95rem]"
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            // Enter sends, as in every chat; Shift+Enter is a new line.
            if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            void send();
          }}
        />
        <Button type="submit" variant="secondary" disabled={sending || !text.trim()}>
          {t(sending ? "sending" : "send")}
        </Button>
      </div>
      <Failed error={error} />
    </form>
  );
}
