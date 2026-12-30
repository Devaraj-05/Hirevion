import { Label, NativeSelect } from "@hirevion/ui";
import {
  type ClipboardEvent,
  type KeyboardEvent,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { useTranslations } from "use-intl";
import {
  CodingTelemetry,
  codeBytes,
  DraftSaver,
  indentation,
  languageName,
  MAX_CODE_BYTES,
  openingCode,
  questionSecondsLeft,
  type RegisterFlush,
  type SaveStatus,
  switchLanguage,
} from "../interview/coding";
import { formatClock } from "../interview/session";
import {
  type CodeRun,
  type CodingQuestion,
  commands,
  type InterviewState,
  isCommandError,
} from "../native/commands";
import { recordingCommands } from "../recording/native";
import { Button, Notice, Spinner } from "../ui/kit";
import { DraftStatus } from "./draft-status";
import { ExampleResults } from "./example-results";
import { ErrorText } from "./shell";

/** In the question's last seconds the draft is saved every second, and once more at zero:
 * the server keeps the last saved draft when time runs out. */
const SAVE_BEFORE_LIMIT_SECONDS = 5;
/** The server's clock offset is read again this often (a failed read keeps the last one). */
const CLOCK_SYNC_MS = 30_000;
const SUBMIT_ERRORS = [
  "question-not-current",
  "not-a-coding-question",
  "language-not-offered",
  "code-too-large",
  "interview-not-in-progress",
  "network",
] as const;
type Timing = Pick<CodingQuestion, "asked_at" | "time_limit_seconds">;
type SubmitError = (typeof SUBMIT_ERRORS)[number] | "unknown" | "load" | "closed";
/** Keys that change the text; only whether one went down is noted, never which. */
const EDITING_KEYS = new Set(["Backspace", "Delete", "Enter", "Tab"]);

function submitError(failure: unknown): SubmitError {
  if (!isCommandError(failure)) return "unknown";
  return (SUBMIT_ERRORS as readonly string[]).includes(failure.code)
    ? (failure.code as SubmitError)
    : "unknown";
}

/** "1\n2\n3": one number for each line of the code. */
function lineNumbers(code: string): string {
  return Array.from({ length: code.split("\n").length }, (_, n) => n + 1).join("\n");
}

/**
 * PRD §45, ADR-0033: the coding question's console, the one place in the interview where the
 * candidate types (ADR-0104); they talk it through at the same time. Plain text with a language,
 * the code saved as a draft while the candidate types, a run on the question's examples when the
 * interview has it (ADR-0141), and one Submit. No completion, no debugger, no highlighting. Its integrity events note typing, clipboard lengths and focus, never keys or text.
 */
export function CodingConsole({
  interviewId,
  questionId,
  onSubmitted,
  onClosed,
  registerFlush,
  waits = false,
}: {
  interviewId: string;
  questionId: string;
  /** The submission was taken; the interview's next state. */
  onSubmitted: (next: InterviewState) => void;
  /** The question closed elsewhere (its time ran out, or it was answered): refresh the state. */
  onClosed: () => void;
  /** Lets the interview screen save the unsaved draft before it ends the interview. */
  registerFlush: RegisterFlush;
  /** The interview waits for a person's help (ADR-0116): the question's clock stands still. */
  waits?: boolean;
}) {
  const t = useTranslations("coding");
  const id = useId();
  const box = useRef<HTMLTextAreaElement | null>(null);
  const numbers = useRef<HTMLDivElement | null>(null);
  const [question, setQuestion] = useState<CodingQuestion | null>(null);
  // The question's time as the server last gave it: a wait for help moves it.
  const [timing, setTiming] = useState<Timing | null>(null);
  const [language, setLanguage] = useState("");
  const [content, setContent] = useState("");
  const [status, setStatus] = useState<SaveStatus>({ kind: "idle" });
  const [secondsLeft, setSecondsLeft] = useState<number | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [running, setRunning] = useState(false);
  const [lastRun, setLastRun] = useState<CodeRun | null>(null);
  const [error, setError] = useState<SubmitError | null>(null);
  const [selection, setSelection] = useState<{ start: number; end: number } | null>(null);
  const offset = useRef(0);
  const drafts = useRef<DraftSaver | null>(null);
  const telemetry = useRef<CodingTelemetry | null>(null);
  const escaped = useRef(false);
  const savedAtSecond = useRef<number | null>(null);
  // The latest callback, so a new one from the parent never reloads the box (and the code).
  const closed = useRef(onClosed);
  useEffect(() => {
    closed.current = onClosed;
  });

  const syncClock = useCallback(async () => {
    try {
      offset.current = (await recordingCommands.clock()).server_offset_ms;
    } catch {
      // Keep the last offset; the next read may work.
    }
  }, []);

  const load = useCallback(async () => {
    setError(null);
    await syncClock();
    try {
      const answer = await commands.coding(interviewId);
      const open = answer.question;
      if (open === null || open.question_id !== questionId) {
        // The state is behind the server: refresh it, and let the candidate try again.
        setError("closed");
        closed.current();
        return;
      }
      const opening = openingCode(open);
      setLanguage(opening.language);
      setContent(opening.content);
      setTiming(open);
      setQuestion(open);
    } catch {
      setError("load");
    }
  }, [interviewId, questionId, syncClock]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const timer = window.setInterval(() => void syncClock(), CLOCK_SYNC_MS);
    return () => window.clearInterval(timer);
  }, [syncClock]);

  // The draft saver and the integrity events live as long as the question is open here.
  useEffect(() => {
    if (question === null) return;
    const saver = new DraftSaver({
      save: (draft) =>
        commands
          .saveCode(interviewId, question.question_id, draft.language, draft.content)
          .then(() => undefined),
      onStatus: setStatus,
    });
    const events = new CodingTelemetry({
      send: (batch) =>
        commands.codingTelemetry(interviewId, question.question_id, batch).then(() => undefined),
      clock: () => Date.now() + offset.current,
    });
    events.start();
    drafts.current = saver;
    telemetry.current = events;
    const unregister = registerFlush(() => saver.flush());
    return () => {
      unregister();
      void saver.flush().finally(() => saver.dispose());
      // Closing mid-typing still records that typing stopped.
      void events.end();
      if (drafts.current === saver) drafts.current = null;
      if (telemetry.current === events) telemetry.current = null;
    };
  }, [interviewId, question, registerFlush]);

  // The question's own clock, by the server's time. The time a wait took is given back, so it is
  // read again after one.
  const waited = useRef(false);
  useEffect(() => {
    if (waits) {
      waited.current = true;
      return;
    }
    if (!waited.current) return;
    waited.current = false;
    void commands
      .coding(interviewId)
      .then(({ question: open }) => {
        if (open?.question_id === questionId) setTiming(open);
      })
      .catch(() => undefined);
  }, [waits, interviewId, questionId]);
  useEffect(() => {
    if (timing === null || waits) return;
    const update = () => setSecondsLeft(questionSecondsLeft(timing, Date.now(), offset.current));
    update();
    const timer = window.setInterval(update, 1000);
    return () => window.clearInterval(timer);
  }, [timing, waits]);

  // In the last seconds, save what is in the box every second (and once at zero): it becomes
  // the final code if time runs out. A save with nothing new sends nothing.
  useEffect(() => {
    if (secondsLeft === null || secondsLeft > SAVE_BEFORE_LIMIT_SECONDS) return;
    if (savedAtSecond.current === secondsLeft) return;
    savedAtSecond.current = secondsLeft;
    void drafts.current?.flush();
  }, [secondsLeft]);

  // When the browser couldn't insert the indent itself, restore the selection after React.
  useLayoutEffect(() => {
    if (selection === null || box.current === null) return;
    box.current.setSelectionRange(selection.start, selection.end);
    setSelection(null);
  }, [selection]);

  /** Code over the server's limit isn't saved (it would be refused); the box says why. */
  function remember(nextLanguage: string, next: string) {
    if (codeBytes(next) <= MAX_CODE_BYTES) drafts.current?.change(nextLanguage, next);
  }

  function edit(next: string) {
    setContent(next);
    remember(language, next);
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    const shortcut = event.ctrlKey || event.metaKey || event.altKey;
    if (!shortcut && (event.key.length === 1 || EDITING_KEYS.has(event.key))) {
      // Esc, then Tab, leaves the box as usual.
      if (!(event.key === "Tab" && escaped.current)) telemetry.current?.keyPressed();
    }
    if (event.key === "Escape") {
      escaped.current = true;
      return;
    }
    if (event.key === "Tab" && !event.shiftKey && !shortcut && !escaped.current) {
      event.preventDefault();
      const target = event.currentTarget;
      const change = indentation(target.value, target.selectionStart, target.selectionEnd);
      target.setSelectionRange(change.from, change.to);
      // insertText keeps the box's undo history (Ctrl+Z) and reaches React as normal input.
      if (document.execCommand("insertText", false, change.text)) {
        target.setSelectionRange(change.selectionStart, change.selectionEnd);
      } else {
        edit(target.value.slice(0, change.from) + change.text + target.value.slice(change.to));
        setSelection({ start: change.selectionStart, end: change.selectionEnd });
      }
    }
    escaped.current = false;
  }

  function onClipboard(kind: "copy" | "cut", event: ClipboardEvent<HTMLTextAreaElement>) {
    const target = event.currentTarget;
    telemetry.current?.clipboard(kind, target.selectionEnd - target.selectionStart);
  }

  function onPaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    // Only the pasted text's length is kept; the text itself is never stored or sent.
    telemetry.current?.clipboard("paste", event.clipboardData.getData("text/plain").length);
  }

  function chooseLanguage(next: string) {
    if (question === null || next === language) return;
    const replaced = switchLanguage(question, content, language, next);
    setLanguage(next);
    setContent(replaced);
    remember(next, replaced);
  }

  /** The examples only; the code stays as it is, and what comes back is shown, not kept. */
  async function runExamples() {
    if (question === null) return;
    setRunning(true);
    setLastRun(null);
    setError(null);
    try {
      setLastRun(await commands.runCode(interviewId, question.question_id, language, content));
    } catch (failure) {
      const code = submitError(failure);
      if (code === "question-not-current" || code === "not-a-coding-question") {
        setError(code);
        closed.current();
      } else {
        // The server or the way to it: the same words as a sandbox that is away.
        setLastRun({ status: "not_run", error: "", printed: "", examples: [] });
      }
    } finally {
      setRunning(false);
    }
  }

  async function submit() {
    if (question === null) return;
    setSubmitting(true);
    setError(null);
    await telemetry.current?.flush();
    try {
      const answer = await commands.submitCode(
        interviewId,
        question.question_id,
        language,
        content,
      );
      // The question is closed: nothing more to save for it.
      drafts.current?.dispose();
      onSubmitted(answer.state);
    } catch (failure) {
      const code = submitError(failure);
      setError(code);
      setSubmitting(false);
      setConfirming(false);
      if (code === "question-not-current" || code === "not-a-coding-question") closed.current();
    }
  }

  if (question === null) {
    return error === "load" || error === "closed" ? (
      <div className="grid content-start gap-3">
        <ErrorText>{t(`errors.${error}`)}</ErrorText>
        <Button variant="secondary" className="w-fit" onClick={() => void load()}>
          {t("retry")}
        </Button>
      </div>
    ) : (
      <p role="status" className="flex items-start gap-3 text-muted-foreground">
        <Spinner />
        {t("loading")}
      </p>
    );
  }

  const tooLarge = codeBytes(content) > MAX_CODE_BYTES;
  const canSubmit = content.trim() !== "" && !tooLarge && !submitting;
  return (
    <section className="console" aria-labelledby={`${id}-title`}>
      <div className="console-bar">
        <h3 id={`${id}-title`} className="sr-only">
          {t("title")}
        </h3>
        <div className="flex items-center gap-2">
          <Label htmlFor={`${id}-language`} className="text-muted-foreground">
            {t("language")}
          </Label>
          <NativeSelect
            id={`${id}-language`}
            className="w-40 rounded-[4px] border-input"
            value={language}
            onChange={(event) => chooseLanguage(event.target.value)}
            options={question.languages.map((value) => ({ value, label: languageName(value) }))}
          />
        </div>
        <p className="console-hint min-w-0 flex-1 basis-64">
          {t(question.examples?.length ? "howToRun" : "howTo")}
        </p>
        {/* The interview has its own clock in the bar: this one says whose time it is. */}
        {secondsLeft !== null ? (
          <p className="console-clock">
            <time className="console-time">{formatClock(secondsLeft)}</time> {t("questionTimeLeft")}
          </p>
        ) : null}
      </div>

      <div className="console-field">
        <Label htmlFor={`${id}-code`} className="sr-only">
          {t("codeLabel")}
        </Label>
        <div ref={numbers} aria-hidden className="console-lines">
          {lineNumbers(content)}
        </div>
        <textarea
          id={`${id}-code`}
          ref={box}
          className="console-text"
          onScroll={(event) => {
            if (numbers.current) numbers.current.scrollTop = event.currentTarget.scrollTop;
          }}
          value={content}
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
          autoComplete="off"
          wrap="off"
          aria-describedby={`${id}-hint ${id}-status`}
          onChange={(event) => edit(event.target.value)}
          onKeyDown={onKeyDown}
          onPaste={onPaste}
          onCopy={(event) => onClipboard("copy", event)}
          onCut={(event) => onClipboard("cut", event)}
          onFocus={() => telemetry.current?.focus()}
          onBlur={() => {
            telemetry.current?.blur();
            void drafts.current?.flush();
          }}
        />
      </div>

      {/* Always in view, under the code: the interviewer is waiting for Submit. */}
      <div className="console-foot">
        {secondsLeft === 0 ? (
          <Notice role="alert" className="w-full">
            {t("timeUp")}
          </Notice>
        ) : null}
        {tooLarge ? <ErrorText>{t("errors.code-too-large")}</ErrorText> : null}
        {error ? <ErrorText>{t(`errors.${error}`)}</ErrorText> : null}
        {lastRun ? <ExampleResults run={lastRun} /> : null}
        {confirming ? (
          <>
            <p className="w-full font-medium">{t("submitWarning")}</p>
            <Button disabled={submitting} onClick={() => void submit()}>
              {t("submitConfirm")}
            </Button>
            <Button variant="secondary" disabled={submitting} onClick={() => setConfirming(false)}>
              {t("keepEditing")}
            </Button>
          </>
        ) : (
          <>
            <Button disabled={!canSubmit} onClick={() => setConfirming(true)}>
              {t("submit")}
            </Button>
            {question.examples?.length ? (
              <Button
                variant="secondary"
                disabled={!canSubmit || running}
                onClick={() => void runExamples()}
              >
                {running ? t("run.running") : t("run.start")}
              </Button>
            ) : null}
            <DraftStatus id={`${id}-status`} status={status} />
          </>
        )}
        <p id={`${id}-hint`} className="console-hint">
          {t("tabHint")}
        </p>
      </div>
    </section>
  );
}
