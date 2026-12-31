"use client";

import {
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Checkbox,
  Label,
  Skeleton,
  Textarea,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { getTranscript, sessionKeys } from "@/interviews/session-api";
import { getCodingReport, reportKeys } from "@/reports/api";
import { ReportView } from "@/reports/report-view";
import { addInterviewNote, listInterviewNotes, reviewKeys } from "./api";
import { clock } from "./sync";

/** The two-sided transcript (PRD §71 "view transcript"): each line is a button that moves the
 * player there, and the line being played is marked. */
export function TranscriptPanel({
  id,
  offset,
  onJump,
}: {
  id: string;
  offset: number;
  onJump: (ms: number) => void;
}) {
  const t = useTranslations("review.transcript");
  const speakers = useTranslations("interviews.proctoring.speaker");
  const transcript = useQuery({
    queryKey: sessionKeys.transcript(id),
    queryFn: () => getTranscript(id),
  });
  if (transcript.isPending) return <Skeleton className="h-40 w-full" />;
  const segments = transcript.data?.segments ?? [];
  const current = segments.reduce(
    (found, segment, index) => (segment.start_ms <= offset ? index : found),
    -1,
  );
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
      </CardHeader>
      <CardContent>
        {segments.length === 0 ? (
          <p className="text-muted-foreground text-sm">{t("empty")}</p>
        ) : (
          <ol aria-label={t("title")} className="grid max-h-96 gap-1 overflow-y-auto text-sm">
            {segments.map((segment, index) => (
              <li key={segment.seq}>
                <button
                  type="button"
                  aria-current={index === current ? "true" : undefined}
                  onClick={() => onJump(segment.start_ms)}
                  aria-label={t("jump", {
                    time: clock(segment.start_ms),
                    speaker: speakers(segment.speaker),
                  })}
                  className={`flex w-full gap-2 rounded-md px-2 py-1 text-left hover:bg-surface-muted ${
                    index === current ? "bg-accent-subtle" : ""
                  }`}
                >
                  <span className="tabular-nums text-muted-foreground">
                    {clock(segment.start_ms)}
                  </span>
                  <span className="font-medium">{speakers(segment.speaker)}</span>
                  <span className="min-w-0 flex-1 break-words">{segment.text}</span>
                </button>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

/** Notes (PRD §71 "add notes"), optionally pinned to the moment being watched. */
export function NotesPanel({ id, offset }: { id: string; offset: number }) {
  const t = useTranslations("review.notes");
  const format = useFormatter();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const field = useId();
  const [body, setBody] = useState("");
  const [pinned, setPinned] = useState(true);
  const notes = useQuery({ queryKey: reviewKeys.notes(id), queryFn: () => listInterviewNotes(id) });
  const add = useMutation({
    mutationFn: () =>
      addInterviewNote(id, {
        body: body.trim(),
        at_ms: pinned ? Math.max(0, Math.round(offset)) : null,
      }),
    onSuccess: () => {
      setBody("");
      toast.success(t("added"), {});
      void queryClient.invalidateQueries({ queryKey: reviewKeys.notes(id) });
    },
    onError: problems.show,
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
      </CardHeader>
      <CardContent className="grid gap-3">
        <form
          method="post"
          noValidate
          className="grid gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (body.trim()) add.mutate();
          }}
        >
          <Label htmlFor={field}>{t("label")}</Label>
          <Textarea
            id={field}
            rows={3}
            maxLength={4000}
            value={body}
            onChange={(e) => setBody(e.target.value)}
          />
          <div className="flex items-center gap-2">
            <Checkbox
              id={`${field}-pin`}
              checked={pinned}
              onCheckedChange={(checked) => setPinned(checked === true)}
            />
            <Label htmlFor={`${field}-pin`} className="font-normal">
              {t("pin", { time: clock(offset) })}
            </Label>
          </div>
          <div>
            <Button type="submit" size="sm" disabled={add.isPending || body.trim() === ""}>
              {t("add")}
            </Button>
          </div>
        </form>
        {notes.data && notes.data.length > 0 ? (
          <ul className="grid gap-2 text-sm">
            {notes.data.map((note) => (
              <li key={note.id} className="grid gap-0.5 border-border border-t pt-2">
                <span className="text-muted-foreground text-xs">
                  {t("by", {
                    name: note.author_name,
                    when: format.dateTime(new Date(note.created_at), {
                      dateStyle: "medium",
                      timeStyle: "short",
                    }),
                  })}
                  {note.at_ms !== null ? ` · ${t("at", { time: clock(note.at_ms) })}` : ""}
                </span>
                <span className="whitespace-pre-wrap break-words">{note.body}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground text-sm">{t("none")}</p>
        )}
      </CardContent>
    </Card>
  );
}

/** The candidate's final code, the AI's review of it and the console's integrity signals (PRD
 * §71 "review code"). The code was typed in a text box; how it did on the tests is with the
 * marks (`CodingReview`, ADR-0141). */
export function CodePanel({ id }: { id: string }) {
  const t = useTranslations("review.code");
  const coding = useQuery({ queryKey: reportKeys.coding(id), queryFn: () => getCodingReport(id) });
  if (coding.isPending) return <Skeleton className="h-24 w-full" />;
  if (!coding.data) return null;
  // The marks have a panel of their own on the page (C9), with the points and the reasons.
  const sections = coding.data.sections.filter((section) =>
    ["final_code", "integrity"].includes(section.key),
  );
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("title")}</CardTitle>
      </CardHeader>
      <CardContent>
        <ReportView compact document={{ ...coding.data, sections }} />
      </CardContent>
    </Card>
  );
}
