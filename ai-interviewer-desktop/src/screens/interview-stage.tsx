import { type ReactNode, useId, useRef } from "react";
import { useTranslations } from "use-intl";
import type { SupportContact } from "../checks/app-list";
import type { Indicators } from "../interview/health";
import type { StageNotice } from "../interview/notices";
import { questionLine } from "../interview/question";
import type { Connection } from "../interview/speech";
import { statusChip } from "../interview/status-chip";
import { type Line, spokenTurn } from "../interview/transcript";
import { layoutOf } from "../interview/workspace";
import type { Question, VoiceState } from "../native/commands";
import { ScrollText, useScrolls } from "../ui/scroll-text";
import { CameraTile, type VideoSource } from "./interview/camera-tile";
import { QuestionCard } from "./interview/question-card";
import { SessionList } from "./interview/session-list";
import { StageNotices } from "./interview/stage-notices";
import { TopBar } from "./interview/top-bar";
import { type Lost, VoiceLost } from "./interview/voice-lost";
import { Voices } from "./interview/voices";

/**
 * What the candidate sees during the interview (C8-12, C8-14, C8-42; ADR-0104, owner 2026-12-22).
 * Two panes under one bar. The wide one is for the interview itself: the current question in full,
 * the largest words on the screen, and both voices under it. The narrow one is what else is
 * running: the cameras and the session, in words. A coding question's console opens under its
 * question, and both voices stay below it, because code is explained aloud too.
 */
export function InterviewStage({
  title,
  company,
  jobTitle,
  question,
  connection,
  indicators,
  remaining,
  voice,
  lines,
  console: work,
  camera,
  phone,
  phoneNote,
  interviewerAudio,
  microphone,
  notices,
  support,
  lost = null,
  onRetry,
  onEnd,
  candidateSpeaking,
}: {
  title: string;
  company?: string | undefined;
  jobTitle?: string | undefined;
  /** The question being answered; null before the first and once the last is answered. */
  question: Question | null;
  connection: Connection;
  indicators: Indicators;
  remaining: number;
  voice: VoiceState;
  lines: Line[];
  /** The open coding question's console. */
  console: ReactNode | null;
  camera: VideoSource | null;
  /** The phone's camera; `undefined` when the interview doesn't use one. */
  phone: VideoSource | null | undefined;
  /** What the phone's tile says when it has no picture. */
  phoneNote: string;
  interviewerAudio: MediaStreamTrack | null;
  microphone: MediaStreamTrack | null;
  notices: StageNotice[];
  support: SupportContact | null;
  /** The voice connection is gone: its place says so, with a way back. */
  lost?: Lost | null;
  onRetry: () => void;
  onEnd: () => void;
  /** The gallery's way to show the candidate speaking without a microphone. */
  candidateSpeaking?: boolean | undefined;
}) {
  const t = useTranslations("interview");
  const id = useId();
  const layout = work === null ? "talk" : layoutOf(question);
  const last = useRef<Question | null>(null);
  const side = useRef<HTMLElement>(null);
  const sideScrolls = useScrolls(side);
  const line = questionLine(question, last.current);
  if (question?.text.trim()) last.current = question;

  return (
    <div className="stage">
      <TopBar
        titleId={`${id}-title`}
        title={title}
        company={company}
        job={jobTitle}
        chip={statusChip(indicators, connection, lost !== null)}
        remaining={remaining}
        support={support}
        onEnd={onEnd}
      />

      <StageNotices
        notices={[
          ...(connection === "reconnecting"
            ? [{ kind: "reconnecting" as const, text: t("reconnectingNotice") }]
            : []),
          ...notices,
        ]}
      />

      <main aria-labelledby={`${id}-title`} className="stage-body" data-layout={layout}>
        <div className="stage-main">
          {layout === "code" && line.kind === "question" ? (
            <section className="work" aria-labelledby={`${id}-question`}>
              <h2 id={`${id}-question`} className="question-number">
                {t("question.coding", { n: line.number })}
              </h2>
              <ScrollText
                key={line.id}
                className="work-question"
                label={t("question.coding", { n: line.number })}
              >
                {line.text}
              </ScrollText>
              <div className="work-body">{work}</div>
            </section>
          ) : (
            <QuestionCard line={line} />
          )}
          {lost ? (
            <VoiceLost lost={lost} support={support} onRetry={onRetry} />
          ) : (
            <Voices
              voice={voice}
              connection={connection}
              coding={layout === "code"}
              lines={lines}
              interviewer={interviewerAudio}
              microphone={microphone}
              candidateSpeaking={candidateSpeaking}
            />
          )}
          {/* Said once to a screen reader, in every layout: the interviewer's whole turn. */}
          <p className="sr-only" aria-live="polite">
            {spokenTurn(lines)}
          </p>
        </div>

        <aside
          ref={side}
          className="stage-side"
          aria-label={t("side")}
          // Only in a small window: then the keyboard has to reach it to scroll (WCAG 2.1.1).
          {...(sideScrolls ? { tabIndex: 0 } : {})}
        >
          <CameraTile
            kind="main"
            source={camera}
            status={indicators.camera}
            note={t(
              indicators.camera === "problem" ? "cameras.main.problem" : "cameras.main.empty",
            )}
          />
          {phone !== undefined ? (
            <CameraTile
              kind="side"
              source={phone}
              status={indicators.phone ?? "off"}
              note={phoneNote}
            />
          ) : null}
          <SessionList indicators={indicators} connection={connection} />
        </aside>
      </main>
    </div>
  );
}
