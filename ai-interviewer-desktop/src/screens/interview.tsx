import { listen } from "@tauri-apps/api/event";
import { ConnectionQuality, type RemoteTrack, Room, RoomEvent, Track } from "livekit-client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useFormatter, useTranslations } from "use-intl";
import type { SupportContact } from "../checks/app-list";
import { measuredUpload } from "../checks/measure-network";
import { useLiveHelp } from "../help/provider";
import { useStills } from "../identity/use-stills";
import { type AudioRoom, isPhoneCamera, playInterviewerAudio } from "../interview/audio";
import { reconcile } from "../interview/countdown";
import { endInterview } from "../interview/ending";
import { eyeChecks } from "../interview/eye-check-store";
import {
  indicators,
  phoneNote,
  type ServicePart,
  noticeKey as servicesNoticeKey,
} from "../interview/health";
import { LIVE_PUBLISH, LinkWatch, VideoThrottle } from "../interview/link-watch";
import { LookAway, type LookNudge, lookOf } from "../interview/look-away";
import {
  livekitTracks,
  nativeDeps,
  nativeOptions,
  openLocalTracks,
} from "../interview/native-services";
import type { StageNotice } from "../interview/notices";
import { followReconnects } from "../interview/reconnects";
import { InterviewServices, type LocalTracks } from "../interview/services";
import {
  audioGapMessage,
  CONTROL_TOPIC,
  controlMessage,
  mergeState,
  parseStateMessage,
  STATE_TOPIC,
} from "../interview/session";
import type { Connection } from "../interview/speech";
import {
  isFinalSegment,
  type Line,
  SEGMENT_ID,
  speakerOf,
  TRANSCRIBED_TRACK,
  upsert,
} from "../interview/transcript";
import { interviewOver, retryDelay } from "../interview/voice-retry";
import { layoutOf } from "../interview/workspace";
import {
  CLOSE_REQUESTED_EVENT,
  commands,
  type InterviewState,
  isCommandError,
  type StartResult,
} from "../native/commands";
import { holdCloseGuard, holdFullscreen } from "../native/hold";
import { type LiveThirdEye, liveView } from "../third-eye/pairing";
import { CodingConsole } from "./coding-console";
import { mediaSource, type VideoSource } from "./interview/camera-tile";
import { EndDialog } from "./interview/end-dialog";
import { type Lost, lostBecause } from "./interview/voice-lost";
import { InterviewStage } from "./interview-stage";

const CAPTION_TOPIC = "lk.transcription";
/** How often the screen reads the third eye's status from Rust (its watcher reads every 5 s). */
const PHONE_POLL_MS = 5_000;
/** A reminder from the proctoring engine stays this long. */
const NOTICE_MS = 12_000;
/** After how long without a word from the interviewer's side the server is asked for the state. */
const UNHEARD_MS = 10_000;
/** How long after the clock reaches zero the app submits an interview the server hasn't. */
const TIME_UP_GRACE_MS = 30_000;

/**
 * PRD §32–33: the interview itself, in the whole window. The candidate talks with the
 * interviewer, reads the current question in full (C8-42) and both voices as they're spoken
 * (C8-12, owner 2026-11-22), and sees the time left, End interview and both cameras. Every answer
 * is spoken (owner 2026-12-22, ADR-0104); a coding question also opens its console, the one place
 * the candidate types. Without a voice connection there is no interview, so the app keeps making
 * it again, here, with the question, the code and the clock still on the screen.
 */
export function InterviewScreen({
  interviewId,
  start,
  company,
  jobTitle,
  support,
  onRestarted,
  onCompleted,
  onError,
}: {
  interviewId: string;
  /** The voice room to join. A new one joins again (`onRestarted`). */
  start: StartResult;
  /** The hiring company, by the name the candidate knows. */
  company?: string | undefined;
  jobTitle?: string | undefined;
  /** Who to write to when something won't work. */
  support: SupportContact | null;
  /** The voice was lost and the server gave a new place in the room. */
  onRestarted: (start: StartResult) => void;
  onCompleted: () => void;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("interview");
  const helpText = useTranslations("help.person");
  const format = useFormatter();
  const [state, setState] = useState<InterviewState>(start.state);
  const [remaining, setRemaining] = useState(start.state.remaining_seconds);
  const [lines, setLines] = useState<Line[]>([]);
  const [camera, setCamera] = useState<VideoSource | null>(null);
  const [phoneVideo, setPhoneVideo] = useState<VideoSource | null>(null);
  const [interviewerAudio, setInterviewerAudio] = useState<MediaStreamTrack | null>(null);
  const [microphone, setMicrophone] = useState<MediaStreamTrack | null>(null);
  const [connection, setConnection] = useState<Connection>(
    start.livekit_url ? "connecting" : "connected",
  );
  // No voice connection (null while there is one, or one is being made for the first time).
  const [lost, setLost] = useState<Lost | null>(null);
  // Joined, but the microphone didn't open: nobody can hear the candidate.
  const [unheard, setUnheard] = useState(false);
  // The app uses its own camera and microphone while there is no room to publish them in.
  const [own, setOwn] = useState(!start.livekit_url);
  const failures = useRef(0);
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [ending, setEnding] = useState(false);
  // Which parts of the monitoring and recording reported a problem; `null` until they first
  // all started.
  const [problems, setProblems] = useState<Set<ServicePart> | null>(null);
  const [soundBlocked, setSoundBlocked] = useState(false);
  // The interviewer's voice went missing for a moment (Q21); each gap shows its own notice.
  const [gap, setGap] = useState(0);
  const [phone, setPhone] = useState<LiveThirdEye | null>(null);
  const room = useRef<Room | null>(null);
  // The camera in use, for the three stills of an identity check (ADR-0162).
  const cameraTrack = useRef<MediaStreamTrack | null>(null);
  const readCamera = useCallback(() => cameraTrack.current, []);
  useStills(interviewId, state, remaining, readCamera);
  const speaker = useRef<HTMLDivElement>(null);
  const speaking = useRef(false);
  speaking.current = state.voice === "speaking";
  const services = useRef<InterviewServices | null>(null);
  // The candidate's look-away warning (C8-16): from the face module's frames, at the
  // server's own 10 s and never before it (C8-43).
  const nudges = useTranslations("vision.nudges");
  const [lookNudge, setLookNudge] = useState<LookNudge | null>(null);
  const ended = useRef(false);
  // The console's unsaved code, saved before the interview ends (a save after `complete` is
  // refused).
  const flushers = useRef(new Set<() => Promise<void>>());
  const registerFlush = useCallback((flush: () => Promise<void>) => {
    flushers.current.add(flush);
    return () => {
      flushers.current.delete(flush);
    };
  }, []);

  const finish = useCallback(
    async (reason: "finished" | "candidate_ended") => {
      if (ended.current) return;
      ended.current = true;
      setEnding(true);
      // Monitoring, the face module and the recording stop first, so their last events and
      // segments are saved while the interview is still open; the upload carries on after.
      // Every step has a time limit: a stuck one can't keep the candidate in (ending.ts).
      await endInterview(
        {
          flush: () =>
            Promise.all([...flushers.current].map((flush) => flush().catch(() => undefined))),
          stopServices: async () => services.current?.stop(),
          complete: () => commands.complete(interviewId, reason),
          disconnect: async () => room.current?.disconnect(),
        },
        onError,
      );
      onCompleted();
    },
    [interviewId, onCompleted, onError],
  );

  // Closing the window mid-interview ends it for good (one attempt, C8-9): ask first, as End
  // Interview does. A crash or a killed app is a lost connection, which may rejoin once. The
  // app holds the window and asks this page (src-tauri close_guard.rs); a reloaded or stuck
  // page releases it, so the window can always be closed.
  useEffect(() => {
    let unlisten: (() => void) | undefined;
    let release: (() => void) | undefined;
    let live = true;
    void listen(CLOSE_REQUESTED_EVENT, () => {
      // While the interview ends, the page doesn't answer: a second close then closes.
      if (ended.current) return;
      void commands.closeGuardAnswered().catch(() => undefined);
      setConfirmEnd(true);
    })
      .then((stop) => {
        if (!live) {
          stop();
          return;
        }
        unlisten = stop;
        // Held only once someone listens, so no close is held with nobody to ask.
        release = holdCloseGuard();
      })
      .catch(() => undefined);
    return () => {
      live = false;
      unlisten?.();
      release?.();
    };
  }, []);

  // Fullscreen for the whole interview (PRD §31); restored when it ends.
  useEffect(() => holdFullscreen(), []);

  // The clock counts down locally; the agent's time moves it only when they disagree (C8-12).
  // Every server message that carries the time resyncs it, even an unchanged value (a paused
  // clock repeats itself).
  const [clockSync, setClockSync] = useState(0);
  const adopt = useCallback((next: InterviewState) => {
    setState(next);
    setClockSync((count) => count + 1);
  }, []);
  // biome-ignore lint/correctness/useExhaustiveDependencies: clockSync marks each server message.
  useEffect(
    () => setRemaining((local) => reconcile(local, state.remaining_seconds)),
    [state.remaining_seconds, clockSync],
  );
  // Not while the interview waits for a person's help or for its interviewer: the server's clock
  // stands still too.
  const waitingUntil = state.waiting_until ?? null;
  const away = state.interviewer_away === true;
  const waits = waitingUntil !== null || away;
  useEffect(() => {
    if (waits) return;
    const timer = window.setInterval(
      () => setRemaining((seconds) => Math.max(0, seconds - 1)),
      1000,
    );
    return () => window.clearInterval(timer);
  }, [waits]);

  // The interviewer sends the state every few seconds. When nothing comes, there may be none yet
  // (all are in other interviews), or it crashed: the server knows, and is asked.
  const [asked, setAsked] = useState(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: each message and each answer starts the wait again.
  useEffect(() => {
    if (connection !== "connected") return;
    const timer = window.setTimeout(() => {
      commands
        .session(interviewId)
        .then((now) => adopt(now.state))
        .catch(() => setAsked((count) => count + 1));
    }, UNHEARD_MS);
    return () => window.clearTimeout(timer);
  }, [connection, clockSync, asked, interviewId, adopt]);

  // Live help (ADR-0116): the server's answer about the wait may come by the Help window or by
  // the interviewer's own messages, whichever is first. After the candidate asks for help or is
  // ready to go on, the interviewer is told to look at once.
  const help = useLiveHelp();
  const helpKnown = help?.answer != null;
  const helpUntil = help?.waitingUntil ?? null;
  const helpChanges = help?.changes ?? 0;
  useEffect(() => {
    if (helpKnown) setState((now) => ({ ...now, waiting_until: helpUntil }));
  }, [helpKnown, helpUntil]);
  useEffect(() => {
    if (helpChanges === 0) return;
    void room.current?.localParticipant
      .publishData(controlMessage("help"), { reliable: true, topic: CONTROL_TOPIC })
      .catch((failure) => console.warn("interview: the interviewer wasn't told", failure));
  }, [helpChanges]);
  const [goingOn, setGoingOn] = useState(false);
  async function goOn() {
    if (!help || goingOn) return;
    setGoingOn(true);
    try {
      await help.carryOn();
    } catch (failure) {
      onError(failure);
    } finally {
      setGoingOn(false);
    }
  }

  useEffect(() => {
    if (state.status === "completed" || state.voice === "ended") void finish("finished");
  }, [state.status, state.voice, finish]);

  // The interview lasts its set time, then is submitted (product owner, 2026-11-16). The
  // server closes it when its clock runs out; should that not arrive (no voice room, a lost
  // agent), the app submits it itself, after the interviewer's closing words.
  // Not while the room reconnects: the server may pause the clock and give the time back.
  useEffect(() => {
    if (remaining > 0 || waits) return;
    if (connection === "connecting" || connection === "reconnecting") return;
    const timer = window.setTimeout(async () => {
      const now = await commands.session(interviewId).catch(() => null);
      if (now && now.state.status === "in_progress" && now.state.remaining_seconds > 0) {
        adopt(now.state);
        return;
      }
      void finish("finished");
    }, TIME_UP_GRACE_MS);
    return () => window.clearTimeout(timer);
  }, [remaining, waits, connection, interviewId, finish, adopt]);

  // Without a room the app opens the camera and microphone itself; the screen shows the same tracks.
  const openShown = useCallback(async (): Promise<LocalTracks> => {
    const tracks = await openLocalTracks();
    if (tracks.camera) setCamera(mediaSource(tracks.camera));
    cameraTrack.current = tracks.camera;
    setMicrophone(tracks.mic);
    return tracks;
  }, []);

  // The interview services (SP-08b): Rust's monitor, proctoring queue and recording, and the
  // webview's face module and camera/microphone recording that feed them.
  useEffect(() => {
    const lookAway = new LookAway();
    let shown: LookNudge | null = null;
    const created = new InterviewServices(interviewId, nativeDeps, {
      ...nativeOptions,
      // Only what the candidate agreed to is recorded, from the first moment (ADR-0128).
      records: () => start.state.records ?? null,
      eyeCheck: eyeChecks.load(interviewId),
      onEyeCheckSent: () => eyeChecks.markSent(interviewId),
      onObservation: (observation) => {
        const nudge = lookAway.update(
          observation.t,
          lookOf(observation.faces.length, observation.gaze),
        );
        if (nudge !== shown) {
          shown = nudge;
          setLookNudge(nudge);
        }
      },
      onProblem: (part) => setProblems((now) => new Set(now ?? []).add(part)),
      onRecovered: (part) =>
        setProblems((now) => {
          const next = new Set(now ?? []);
          next.delete(part);
          return next;
        }),
      onReady: () => setProblems(new Set()),
    });
    services.current = created;
    // Without a room to wait for, the services start now, on a camera and microphone the app opens
    // itself: a lost voice never stops the monitoring or the recording.
    if (own) void created.start(openShown);
    return () => {
      created.dispose();
      if (services.current === created) services.current = null;
    };
    // A new place in the room (`start`) brings new tracks, so the services begin again on them.
  }, [interviewId, start, own, openShown]);

  // The voice couldn't connect, or it dropped and LiveKit gave up on it. The app joins again by
  // itself (`retryDelay`), and "Try again" does it at once. The server decides whether there is
  // still an interview to join (one reconnect within two minutes, C8-9).
  const timer = useRef<number | undefined>(undefined);
  const joining = useRef(false);
  const rejoin = useRef<() => Promise<void>>(async () => undefined);
  const loseVoice = useCallback((failure: unknown) => {
    console.warn("interview: no voice connection", failure);
    failures.current += 1;
    const delay = retryDelay(failures.current);
    setConnection("off");
    setInterviewerAudio(null);
    setLost(lostBecause(failure, delay !== null));
    setOwn(true);
    window.clearTimeout(timer.current);
    if (delay !== null) timer.current = window.setTimeout(() => void rejoin.current(), delay);
  }, []);
  rejoin.current = async () => {
    if (ended.current || joining.current) return;
    joining.current = true;
    window.clearTimeout(timer.current);
    setLost((now) => now && { ...now, retrying: true });
    try {
      const next = await commands.start(interviewId);
      if (ended.current) return;
      adopt(next.state);
      setOwn(!next.livekit_url);
      onRestarted(next);
    } catch (failure) {
      onError(failure);
      if (isCommandError(failure) && interviewOver(failure.code)) void finish("finished");
      else loseVoice(failure);
    } finally {
      joining.current = false;
    }
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);

  // Voice: join the room, publish the microphone and camera, hear the interviewer, and see the
  // phone's camera at its low layer (C8-12).
  useEffect(() => {
    if (!start.livekit_url || !start.participant_token) return;
    // No adaptive stream: the only video taken is the phone's, at the layer asked for (with
    // adaptive stream on, LiveKit ignores a requested quality).
    const next = new Room({
      adaptiveStream: false,
      dynacast: true,
      publishDefaults: LIVE_PUBLISH,
    });
    room.current = next;
    // The recordings and the live picture give way to the voice (Q136), and a gap in the
    // interviewer's voice is told to the interviewer, once (Q21).
    let interviewer: RemoteTrack | null = null;
    const video = new VideoThrottle();
    const watch = new LinkWatch(measuredUpload(), {
      microphone: async () =>
        next.localParticipant
          .getTrackPublication(Track.Source.Microphone)
          ?.track?.getRTCStatsReport(),
      interviewer: async () => interviewer?.getRTCStatsReport(),
      speaking: () => speaking.current,
      poor: () => {
        const quality = next.localParticipant.connectionQuality;
        return quality === ConnectionQuality.Poor || quality === ConnectionQuality.Lost;
      },
      apply: (plan) => {
        void commands.recordingUploadLimit(plan.uploadKbps).catch(() => undefined);
        const camera = next.localParticipant.getTrackPublication(Track.Source.Camera)?.track;
        void video.set(camera?.sender, plan.video).catch(() => undefined);
      },
      onGap: (seconds) => {
        setGap((count) => count + 1);
        void next.localParticipant
          .publishData(audioGapMessage(seconds), { reliable: true, topic: CONTROL_TOPIC })
          .catch((failure) => console.warn("interview: the gap couldn't be told", failure));
      },
      now: () => performance.now(),
      repeat: (run, ms) => {
        const timer = window.setInterval(run, ms);
        return () => window.clearInterval(timer);
      },
    });
    // One loss per joining: a failed join also reports itself as disconnected.
    let over = false;
    const lose = (failure: unknown) => {
      if (over || ended.current) return;
      over = true;
      quiet();
      loseVoice(failure);
    };
    const stopAudio = speaker.current
      ? playInterviewerAudio(next as unknown as AudioRoom, speaker.current, (track) =>
          setPhoneVideo(track as unknown as VideoSource | null),
        )
      : () => undefined;
    // The interviewer's voice also drives its level meter.
    const heard = (track: RemoteTrack, _: unknown, from: { identity: string }) => {
      if (track.kind === "audio" && !isPhoneCamera("video", from.identity)) {
        interviewer = track;
        setInterviewerAudio(track.mediaStreamTrack);
      }
    };
    const gone = (track: RemoteTrack) => {
      if (track.kind === "audio") {
        if (interviewer === track) interviewer = null;
        setInterviewerAudio((now) => (now === track.mediaStreamTrack ? null : now));
      }
    };
    next.on(RoomEvent.TrackSubscribed, heard);
    next.on(RoomEvent.TrackUnsubscribed, gone);
    next.on(RoomEvent.DataReceived, (payload, _participant, _kind, topic) => {
      if (topic !== STATE_TOPIC) return;
      const patch = parseStateMessage(payload);
      if (!patch) return;
      setState((current) => mergeState(current, patch));
      if (patch.remaining_seconds !== undefined) setClockSync((count) => count + 1);
    });
    const quiet = followReconnects(next, {
      away: () => setConnection("reconnecting"),
      voiceAway: () => watch.reconnecting(),
      back: () => {
        setConnection("connected");
        watch.reconnected();
      },
    });
    // LiveKit stopped trying (the screen used to say "reconnecting" for ever here).
    next.on(RoomEvent.Disconnected, (reason) => lose({ code: "network", reason }));
    next.on(RoomEvent.AudioPlaybackStatusChanged, () => setSoundBlocked(!next.canPlaybackAudio));
    // Both voices, written as they're spoken: each utterance is a stream named by its segment.
    next.registerTextStreamHandler(CAPTION_TOPIC, async (reader, sender) => {
      const attributes = reader.info.attributes ?? {};
      const local = next.localParticipant;
      const speaker = speakerOf(
        sender.identity,
        local.identity,
        attributes[TRANSCRIBED_TRACK],
        [...local.trackPublications.values()].map((publication) => publication.trackSid),
      );
      const segment = attributes[SEGMENT_ID] ?? reader.info.id;
      const final = isFinalSegment(attributes);
      let spoken = "";
      for await (const chunk of reader) {
        spoken += chunk;
        const text = spoken;
        setLines((now) => upsert(now, { id: segment, speaker, text, final }));
      }
      // The final flag may come as the stream's trailer; the interviewer's words are complete
      // when its stream ends.
      const ended = isFinalSegment(reader.info.attributes) || speaker === "interviewer";
      if (ended && !final) {
        setLines((now) => upsert(now, { id: segment, speaker, text: spoken, final: true }));
      }
    });
    next
      // Audio only (`playInterviewerAudio`): the phone's video stays out of the laptop's download.
      .connect(start.livekit_url, start.participant_token, { autoSubscribe: false })
      .then(async () => {
        if (over) return;
        failures.current = 0;
        setLost(null);
        setConnection("connected");
        watch.start();
        // One that won't open is no reason to leave the room and spend the one reconnect.
        const heard = await publish(next, "microphone");
        await publish(next, "camera");
        if (over || room.current !== next) return;
        setUnheard(!heard);
        const published = next.localParticipant.getTrackPublication(Track.Source.Camera)?.track;
        setCamera(published ?? null);
        cameraTrack.current = livekitTracks(next).camera;
        setMicrophone(livekitTracks(next).mic);
        // The same camera and microphone tracks go to the face module and the recorder.
        void services.current?.start(async () => livekitTracks(next));
      })
      .catch(lose);
    return () => {
      over = true;
      quiet();
      watch.stop();
      stopAudio();
      next.off(RoomEvent.TrackSubscribed, heard);
      next.off(RoomEvent.TrackUnsubscribed, gone);
      next.unregisterTextStreamHandler(CAPTION_TOPIC);
      void next.disconnect();
    };
  }, [start, loseVoice]);

  // The phone's camera, as Rust's watcher reports it to the server (every 5 s).
  const usesPhone = state.third_eye !== undefined && state.third_eye !== "off";
  useEffect(() => {
    if (!usesPhone) {
      setPhone(null);
      return;
    }
    let cancelled = false;
    let timer: number | undefined;
    const read = async () => {
      const value = await commands.thirdEyeLive().catch(() => null);
      if (cancelled) return;
      setPhone(value);
      timer = window.setTimeout(() => void read(), PHONE_POLL_MS);
    };
    void read();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [usesPhone]);

  // A reminder shows for a while, then leaves; the next one shows again.
  // Every state message repeats the open notice: it shows once per nudge (its id).
  const notice = state.notice;
  const noticeKey = notice ? (notice.id ?? notice.kind) : null;
  const [noticeShown, setNoticeShown] = useState(false);
  useEffect(() => {
    if (!noticeKey) return;
    setNoticeShown(true);
    const timer = window.setTimeout(() => setNoticeShown(false), NOTICE_MS);
    return () => window.clearTimeout(timer);
  }, [noticeKey]);

  const [gapShown, setGapShown] = useState(false);
  useEffect(() => {
    if (gap === 0) return;
    setGapShown(true);
    const timer = window.setTimeout(() => setGapShown(false), NOTICE_MS);
    return () => window.clearTimeout(timer);
  }, [gap]);

  // A coding question closed elsewhere (answered, or its time ran out): fetch the state.
  const refresh = useCallback(async () => {
    try {
      adopt((await commands.session(interviewId)).state);
    } catch (failure) {
      // The next state message puts the screen right.
      onError(failure);
    }
  }, [interviewId, onError, adopt]);

  /** Tries the microphone again, after the candidate connected or allowed one. */
  async function openMicrophone() {
    const joined = room.current;
    if (!joined || !(await publish(joined, "microphone"))) return;
    setUnheard(false);
    setMicrophone(livekitTracks(joined).mic);
  }

  const question = state.question;
  const title = company && jobTitle ? t("barTitle", { company, job: jobTitle }) : t("title");
  const phoneView = phone ? liveView(phone) : null;
  const sideNote = t(`cameras.side.${phoneNote(phone)}`);
  const servicesNotice = servicesNoticeKey(problems);
  const notices: StageNotice[] = [];
  if (waitingUntil) {
    notices.push({
      kind: "waiting",
      text: helpText("paused", {
        time: format.dateTime(new Date(waitingUntil), { timeStyle: "short" }),
      }),
      action: { label: helpText("continue"), run: () => void goOn() },
    });
  }
  if (away) {
    notices.push({
      kind: "interviewer",
      text: t(state.stage === "start" ? "interviewerComing" : "interviewerAway"),
    });
  }
  if (help?.unread) {
    notices.push({
      kind: "answer",
      text: helpText("answeredBy", {
        name: help.unread.author ?? help.company,
        company: help.company,
      }),
      action: { label: helpText("read"), run: () => help.setOpen(true) },
    });
  }
  if (soundBlocked) {
    notices.push({
      kind: "sound",
      text: t("soundBlocked"),
      action: { label: t("turnOnSound"), run: () => void room.current?.startAudio() },
    });
  }
  if (unheard && !lost) {
    notices.push({
      kind: "microphone",
      text: t("unheard"),
      action: { label: t("openMicrophone"), run: () => void openMicrophone() },
    });
  }
  if (gapShown && connection === "connected") notices.push({ kind: "gap", text: t("gap") });
  if (phoneView?.alert) notices.push({ kind: "phone", text: t("phoneLost") });
  if (servicesNotice) notices.push({ kind: "services", text: t(servicesNotice) });
  if (lookNudge) notices.push({ kind: "look", text: nudges(lookNudge) });
  if (notice && noticeShown) {
    notices.push({ kind: "nudge", text: notice.text ?? t("noticeFallback") });
  }

  // A coding question is spoken about and written in its console (ADR-0033, ADR-0104).
  const work =
    question && layoutOf(question) === "code" ? (
      <CodingConsole
        key={question.id}
        interviewId={interviewId}
        questionId={question.id}
        onSubmitted={adopt}
        registerFlush={registerFlush}
        waits={waits}
        onClosed={() => void refresh()}
      />
    ) : null;

  return (
    <>
      <InterviewStage
        title={title}
        company={company}
        jobTitle={jobTitle}
        question={question}
        connection={connection}
        indicators={indicators(problems, phone)}
        remaining={remaining}
        voice={state.voice}
        lines={lines}
        console={work}
        camera={camera}
        phone={usesPhone ? phoneVideo : undefined}
        phoneNote={sideNote}
        interviewerAudio={interviewerAudio}
        microphone={microphone}
        notices={notices}
        support={support}
        lost={lost}
        onRetry={() => void rejoin.current()}
        onEnd={() => setConfirmEnd(true)}
      />

      {/* The interviewer's voice plays through here. */}
      <div ref={speaker} hidden />

      <EndDialog
        open={confirmEnd}
        onOpenChange={setConfirmEnd}
        ending={ending}
        onEnd={() => void finish("candidate_ended")}
      />
    </>
  );
}

/** Opens and publishes the candidate's microphone or camera; false when it didn't open. */
async function publish(room: Room, kind: "microphone" | "camera"): Promise<boolean> {
  try {
    if (kind === "microphone") await room.localParticipant.setMicrophoneEnabled(true);
    else await room.localParticipant.setCameraEnabled(true);
    return true;
  } catch (failure) {
    console.warn(`interview: the ${kind} didn't open`, failure);
    return false;
  }
}
