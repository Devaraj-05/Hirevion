import { type ReactNode, useCallback, useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import type { Health, Indicators, ProblemKey } from "../interview/health";
import { type Connection, orbState } from "../interview/orb-state";
import type { PinnedText } from "../interview/question";
import type { Line } from "../interview/transcript";
import { layoutOf, type Workspace } from "../interview/workspace";
import type { VoiceState } from "../native/commands";
import { Notice } from "../ui/kit";
import { CameraTile, type TileStatus, type VideoSource } from "./interview/camera-tile";
import { PinnedQuestion } from "./interview/pinned-question";
import { Subtitles } from "./interview/subtitles";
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

/** Problems the candidate should hear about at once; the app is already repairing the others. */
const URGENT: readonly ProblemKey[] = ["voice", "phone"];
/** A question longer than this takes the room of the large orb. */
const LONG_QUESTION = 240;

/**
 * What the candidate sees during the interview, question first (owner, 2026-12-18; ADR-0104): a
 * floating bar with the interview's name, the status or what is wrong, the time left and End
 * Interview; under it every notice, whatever the layout; then the cards. The current question is
 * pinned in full, over the interviewer (a glowing sphere that moves with the voice, its state and
 * the live captions) or over the console or notes pad it opened; the interviewer then stays, small,
 * over the cameras on the right.
 */
export function InterviewStage({
  title,
  candidateName,
  jobTitle,
  connection,
  indicators,
  problems,
  remaining,
  voice,
  question,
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
  candidateSpeaking: shownSpeaking,
}: {
  title: string;
  candidateName?: string | undefined;
  jobTitle?: string | undefined;
  connection: Connection;
  indicators: Indicators;
  /** What is wrong now, and anything more to say about it (`problemsOf`). */
  problems: { key: ProblemKey; more?: string }[];
  remaining: number;
  voice: VoiceState;
  /** The question to keep on screen (`pinned`). */
  question: PinnedText | null;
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
  notices: ReactNode;
  onEnd: () => void;
  /** The gallery's way to show the candidate speaking without a microphone. */
  candidateSpeaking?: boolean;
}) {
  const t = useTranslations("interview");
  const id = useId();
  const [candidateSpeaking, setCandidateSpeaking] = useState(false);
  const onVoiced = useCallback((speaking: boolean) => setCandidateSpeaking(speaking), []);
  const orb = orbState(voice, connection, shownSpeaking ?? candidateSpeaking);
  const layout = layoutOf(workspace === null ? null : workspaceKind);
  // The picture speaks for the camera: a recording problem is said in words, not over a live one.
  const cameraStatus: TileStatus = camera ? "ok" : indicators.camera;
  const phoneStatus: TileStatus = indicators.phone ?? "off";

  const strip = useRef<HTMLDivElement>(null);
  const sessionWord = t(`connection.${connection === "off" ? "connected" : connection}`);
  // Nothing is spoken in text mode: no captions, and screen readers hear the question itself.
  const spoken = connection !== "off";
  const [announced, setAnnounced] = useState("");
  const words = question?.text ?? "";
  useEffect(() => setAnnounced(spoken ? "" : words), [spoken, words]);
  // The orb gives way first when the question, the answer box or a workspace needs the room.
  const compact = layout !== "talk" || answerBox !== null || words.length > LONG_QUESTION;
  const [problem] = problems;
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
      health: SESSION[connection],
      label: `${t("health.session")}: ${sessionWord}`,
    },
  ];

  return (
    <div className="stage">
      <TopBar
        titleId={`${id}-title`}
        title={title}
        name={candidateName}
        job={jobTitle}
        status={status}
        problem={
          problem
            ? problems.length > 1
              ? t("problems.count", { count: problems.length })
              : t(`problems.${problem.key}.short`)
            : null
        }
        remaining={remaining}
        onEnd={onEnd}
      />

      {/* What needs the candidate's attention: over the cards, so no layout hides it. */}
      <div className="stage-notices">
        {connection === "reconnecting" ? (
          <Notice role="status">{t("reconnectingNotice")}</Notice>
        ) : null}
        {problems.map(({ key, more }) => (
          <Notice key={key} role={URGENT.includes(key) ? "alert" : "status"}>
            {t(`problems.${key}.what`)}
            {more ? ` ${more}` : ""}
          </Notice>
        ))}
        {notices}
      </div>
      <p className="sr-only" aria-live="polite">
        {announced}
      </p>

      <main aria-labelledby={`${id}-title`} className="stage-grid" data-layout={layout}>
        {layout !== "talk" ? (
          <WorkspaceColumn kind={layout} question={question}>
            {workspace}
          </WorkspaceColumn>
        ) : null}

        <section
          className="card centre-column"
          aria-label={t("interviewer")}
          data-compact={compact || undefined}
        >
          {layout === "talk" ? <PinnedQuestion question={question} /> : null}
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
          </div>
          {spoken ? <Subtitles lines={lines} /> : null}
          {answerBox ? <div className="answer-pane">{answerBox}</div> : null}
          {compact ? null : <VoiceStrip ref={strip} />}
          <Waves />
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
