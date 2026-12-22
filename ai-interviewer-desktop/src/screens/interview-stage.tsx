import { type ReactNode, useCallback, useId, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import type { Health, Indicators } from "../interview/health";
import type { StageNotice } from "../interview/notices";
import { type Connection, orbState } from "../interview/orb-state";
import { questionLine } from "../interview/question";
import { type Line, spokenTurn } from "../interview/transcript";
import { layoutOf, type Workspace } from "../interview/workspace";
import type { Question, VoiceState } from "../native/commands";
import { useMedia } from "../ui/use-media";
import { CameraTile, type TileStatus, type VideoSource } from "./interview/camera-tile";
import { QuestionCard } from "./interview/question-card";
import { StageNotices } from "./interview/stage-notices";
import { CaptionLine, Subtitles } from "./interview/subtitles";
import { type StatusItem, TopBar } from "./interview/top-bar";
import { VoiceOrb, VoiceStrip } from "./interview/voice-orb";
import { Waves, WorkspaceColumn } from "./interview/workspace-column";

export type { Connection } from "../interview/orb-state";

const SESSION: Record<Connection, Health> = {
  connecting: "starting",
  connected: "ok",
  reconnecting: "starting",
  off: "ok",
};

/** Below this width there's no room for the notes pad, the interviewer and the cameras abreast. */
const NARROW = "(max-width: 1023px)";

/**
 * What the candidate sees during the interview (C8-12; owner 2026-11-22; C8-14, owner 2026-12-02;
 * C8-42, owner 2026-12-18: the question leads). A floating bar names the company and the job and
 * keeps the time and End interview; what needs attention sits under it. Then the cards: the
 * interviewer, a small glowing sphere that moves with the voice beside its state; the current
 * question, in full, the largest words on the screen; and both speakers' captions. The cameras are
 * on the right. A design question's notes pad opens on the left. A coding question's console takes
 * the room, under a slim bar that still shows the interviewer, its state and the last words.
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
  workspaceKind,
  workspace,
  answerBox,
  camera,
  phone,
  phoneNote,
  interviewerAudio,
  microphone,
  notices,
  onEnd,
  voiceFailed = false,
  candidateSpeaking: shownSpeaking,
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
  /** The open question's workspace kind (`workspaceOf`), and its content. */
  workspaceKind: Workspace;
  workspace: ReactNode | null;
  /** Typed answers, where speech can't be used. */
  answerBox: ReactNode | null;
  camera: VideoSource | null;
  /** The phone's camera; `undefined` when the interview doesn't use one. */
  phone: VideoSource | null | undefined;
  /** What the side tile says when it has no picture. */
  phoneNote: string;
  interviewerAudio: MediaStreamTrack | null;
  microphone: MediaStreamTrack | null;
  notices: StageNotice[];
  onEnd: () => void;
  /** The voice room failed (not an approved text mode): the session row says so. */
  voiceFailed?: boolean;
  /** The gallery's way to show the candidate speaking without a microphone. */
  candidateSpeaking?: boolean;
}) {
  const t = useTranslations("interview");
  const id = useId();
  const [candidateSpeaking, setCandidateSpeaking] = useState(false);
  const onVoiced = useCallback((speaking: boolean) => setCandidateSpeaking(speaking), []);
  const orb = orbState(voice, connection, shownSpeaking ?? candidateSpeaking);
  const layout = layoutOf(workspace === null ? null : workspaceKind);
  const narrow = useMedia(NARROW);
  // Nothing is spoken: an approved text mode, or a voice that couldn't connect.
  const silent = connection === "off";
  // The interviewer as a slim bar, where the work needs the room.
  const compact = layout === "code" || (layout === "notes" && (narrow || silent));
  const last = useRef<Question | null>(null);
  const line = questionLine(question, last.current, silent);
  if (question?.text.trim()) last.current = question;
  const cameraStatus: TileStatus = indicators.camera;
  const phoneStatus: TileStatus = indicators.phone ?? "off";

  const strip = useRef<HTMLDivElement>(null);
  const sessionHealth: Health = voiceFailed ? "problem" : SESSION[connection];
  const sessionWord = voiceFailed
    ? t("health.voiceUnavailable")
    : t(`connection.${connection === "off" ? "connected" : connection}`);
  const status: StatusItem[] = [
    {
      key: "microphone",
      health: indicators.microphone,
      label: `${t("health.microphone")}: ${t(`health.${indicators.microphone}`)}`,
    },
    {
      key: "screen",
      health: indicators.screen,
      label: `${t("health.screen")}: ${t(`health.${indicators.screen}`)}`,
    },
    {
      key: "face",
      health: indicators.face,
      label: `${t("health.face")}: ${t(`health.${indicators.face}`)}`,
    },
    {
      key: "session",
      health: sessionHealth,
      label: `${t("health.session")}: ${sessionWord}`,
    },
  ];

  return (
    <div className="stage">
      <TopBar
        titleId={`${id}-title`}
        title={title}
        company={company}
        job={jobTitle}
        status={status}
        remaining={remaining}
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

      <main
        aria-labelledby={`${id}-title`}
        className="stage-grid"
        data-layout={layout}
        data-compact={compact || undefined}
      >
        {layout !== "talk" ? (
          <WorkspaceColumn kind={layout} question={line.kind === "question" ? line.text : ""}>
            {workspace}
            {answerBox}
          </WorkspaceColumn>
        ) : null}

        <section
          className="card centre-column"
          aria-label={t("interviewer")}
          data-voice={silent ? (voiceFailed ? "failed" : "text") : "on"}
        >
          <div className="orb-stage">
            <VoiceOrb
              state={orb}
              interviewer={interviewerAudio}
              microphone={microphone}
              onVoiced={onVoiced}
              strip={strip}
            />
            <p className="orb-label" data-state={orb} aria-live="polite">
              <span aria-hidden className="status-dot" />
              {t(`orb.${orb}`)}
            </p>
            {compact && !silent ? <CaptionLine lines={lines} /> : null}
          </div>
          {layout === "talk" ? <QuestionCard line={line} /> : null}
          {layout === "talk" && answerBox ? <div className="answer-pane">{answerBox}</div> : null}
          {silent || compact ? null : (
            <>
              <Subtitles lines={lines} />
              <VoiceStrip ref={strip} />
              <Waves />
            </>
          )}
          {/* Said once to a screen reader, in every layout: the AI's whole turn, or in text mode
              the question that arrived. */}
          <p className="sr-only" aria-live="polite">
            {silent ? (line.kind === "question" ? line.text : "") : spokenTurn(lines)}
          </p>
        </section>

        <section className="camera-column" aria-label={t("cameras.title")}>
          <CameraTile
            kind="main"
            source={camera}
            status={cameraStatus}
            note={cameraStatus === "problem" ? t("cameras.main.problem") : t("cameras.main.empty")}
          />
          {phone !== undefined ? (
            <CameraTile kind="side" source={phone} status={phoneStatus} note={phoneNote} />
          ) : null}
        </section>
      </main>
    </div>
  );
}
