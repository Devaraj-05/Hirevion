"use client";

import { Button, Input, Label, Textarea, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import {
  getInterviewBriefing,
  type InterviewBriefing,
  saveInterviewBriefing,
  sessionKeys,
} from "@/interviews/session-api";
import { SaveBar } from "./save-bar";
import { SettingsPage } from "./settings-page";
import { SettingsSection } from "./settings-section";

const FAQ_MAX = 50;
const LINES_MAX = 20;

interface Entry {
  key: number;
  question: string;
  answer: string;
}

let made = 0;
const entriesOf = (saved: InterviewBriefing): Entry[] =>
  (saved.faq ?? []).map(({ question, answer }) => ({ key: ++made, question, answer }));
const lines = (text: string) =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
const same = (a: InterviewBriefing, b: InterviewBriefing) =>
  JSON.stringify([a.instructions, a.faq]) === JSON.stringify([b.instructions, b.faq]);

/** Settings > What candidates are told: the lines before the system check (PRD §30), and the
 * questions the AI interviewer may answer (§35): it never answers from anything else. */
export function BriefingSettings() {
  const t = useTranslations("admin.organization.interviewBriefing");
  const briefing = useQuery({ queryKey: sessionKeys.briefing, queryFn: getInterviewBriefing });
  return (
    <SettingsPage intro={t("intro")} query={briefing}>
      {(value) => <Form value={value} />}
    </SettingsPage>
  );
}

function Form({ value }: { value: InterviewBriefing }) {
  const t = useTranslations("admin.organization.interviewBriefing");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [saved, setSaved] = useState(value);
  const [text, setText] = useState((value.instructions ?? []).join("\n"));
  const [faq, setFaq] = useState(() => entriesOf(value));
  const [tried, setTried] = useState(false);
  const adding = useRef<number | null>(null);
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => {
    if (adding.current === null) return;
    list.current?.querySelector<HTMLElement>(`[data-entry="${adding.current}"] input`)?.focus();
    adding.current = null;
  });

  const draft: InterviewBriefing = {
    instructions: lines(text),
    faq: faq
      .map(({ question, answer }) => ({ question: question.trim(), answer: answer.trim() }))
      .filter((item) => item.question || item.answer),
  };
  const changed = !same(draft, {
    instructions: saved.instructions ?? [],
    faq: (saved.faq ?? []).map(({ question, answer }) => ({ question, answer })),
  });
  const half = (entry: Entry) => (entry.question.trim() === "") !== (entry.answer.trim() === "");
  const tooMany = lines(text).length > LINES_MAX;
  const wrong = faq.some(half) || tooMany;
  const save = useMutation({
    mutationFn: () => saveInterviewBriefing(draft),
    onSuccess: (next) => {
      queryClient.setQueryData(sessionKeys.briefing, next);
      setSaved(next);
      setText((next.instructions ?? []).join("\n"));
      setFaq(entriesOf(next));
      setTried(false);
      toast.success(t("saved"), {});
    },
    onError: problems.show,
  });
  const update = (key: number, part: Partial<Entry>) =>
    setFaq((all) => all.map((item) => (item.key === key ? { ...item, ...part } : item)));

  return (
    <form
      method="post"
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (changed && !wrong) save.mutate();
      }}
    >
      <SettingsSection title={t("instructions")}>
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-instructions`} className="sr-only">
            {t("instructions")}
          </Label>
          <Textarea
            id={`${id}-instructions`}
            rows={6}
            value={text}
            aria-invalid={tooMany || undefined}
            aria-describedby={`${id}-instructions-hint`}
            onChange={(event) => setText(event.target.value)}
          />
          <p
            id={`${id}-instructions-hint`}
            className={tooMany ? "text-danger text-xs" : "text-muted-foreground text-xs"}
          >
            {tooMany ? t("tooManyLines", { max: LINES_MAX }) : t("instructionsHint")}
          </p>
        </div>
      </SettingsSection>
      <SettingsSection title={t("faq")} hint={t("faqHint")}>
        <ol ref={list} className="grid gap-4 empty:hidden">
          {faq.map((item, index) => {
            const missing = tried && half(item);
            return (
              <li
                key={item.key}
                data-entry={item.key}
                className="grid gap-3 border-separator border-b pb-4"
              >
                <div className="grid gap-1.5">
                  <Label htmlFor={`${id}-q-${item.key}`}>
                    {t("question", { number: index + 1 })}
                  </Label>
                  <Input
                    id={`${id}-q-${item.key}`}
                    value={item.question}
                    maxLength={300}
                    aria-invalid={(missing && !item.question.trim()) || undefined}
                    aria-describedby={missing ? `${id}-half-${item.key}` : undefined}
                    onChange={(event) => update(item.key, { question: event.target.value })}
                  />
                </div>
                <div className="grid gap-1.5">
                  <Label htmlFor={`${id}-a-${item.key}`}>{t("answer")}</Label>
                  <Textarea
                    id={`${id}-a-${item.key}`}
                    value={item.answer}
                    maxLength={2000}
                    aria-invalid={(missing && !item.answer.trim()) || undefined}
                    aria-describedby={missing ? `${id}-half-${item.key}` : undefined}
                    onChange={(event) => update(item.key, { answer: event.target.value })}
                  />
                </div>
                {missing ? (
                  <p id={`${id}-half-${item.key}`} className="text-danger text-xs">
                    {t("half")}
                  </p>
                ) : null}
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="justify-self-start"
                  onClick={() => setFaq((all) => all.filter((other) => other.key !== item.key))}
                >
                  <Trash2 className="size-4" aria-hidden />
                  {t("remove", { number: index + 1 })}
                </Button>
              </li>
            );
          })}
        </ol>
        {faq.length === 0 ? <p className="text-sm">{t("noFaq")}</p> : null}
        <Button
          type="button"
          variant="secondary"
          className="justify-self-start"
          disabled={faq.length >= FAQ_MAX}
          onClick={() => {
            const entry = { key: ++made, question: "", answer: "" };
            adding.current = entry.key;
            setFaq((all) => [...all, entry]);
          }}
        >
          <Plus className="size-4" aria-hidden />
          {t("add")}
        </Button>
      </SettingsSection>
      <SaveBar changed={changed} pending={save.isPending} problem={tried && wrong} />
    </form>
  );
}
