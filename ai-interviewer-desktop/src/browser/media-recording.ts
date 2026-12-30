import type { TrackReport } from "../recording/context";
import type { WebviewTrack } from "../recording/formats";
import { recordingCommands, storeInRust } from "../recording/native";
import type { MediaRecording, startMediaRecording as startInApp } from "../recording/recorder";
import { SEGMENT_MS, SegmentPlanner, ServerTime } from "../recording/timing";
import { fileLengthMs } from "./file-length";
import { FileRecorder } from "./file-recorder";
import { holdSoundClock } from "./sound-clock";

/**
 * The camera's and the microphone's recording in a browser. The build puts this in the place of
 * `recording/recorder.ts` (`vite.browser.config.ts`), so that the interview's screens start and
 * stop it as they do the app's; why it is another one is in `file-recorder.ts`.
 */
export const startMediaRecording: typeof startInApp = async (stream, options = {}) => {
  const [camera] = stream.getVideoTracks();
  const [mic] = stream.getAudioTracks();
  // Asked for at once: it takes a moment, and the microphone waits for it.
  const sound = mic ? holdSoundClock() : null;
  const letSoundGo = () => void sound?.then((letGo) => letGo());
  const clock =
    options.serverOffsetMs === undefined
      ? await recordingCommands.clock().catch((error: unknown) => {
          letSoundGo();
          throw error;
        })
      : null;
  const time = ServerTime.fromPerformance(options.serverOffsetMs ?? clock?.server_offset_ms ?? 0);
  const startedMs = time.nowMs();
  const sink = options.sink ?? storeInRust;
  const running = new Map<WebviewTrack, { recorder: FileRecorder; report: TrackReport }>();

  const start = (track: WebviewTrack, media: MediaStreamTrack | undefined) => {
    if (!media) return;
    const recorder = FileRecorder.start(track, media, {
      time,
      planner: new SegmentPlanner(startedMs, SEGMENT_MS, clock?.first_seq[track] ?? 0),
      bitsPerSecond: track === "mic" ? options.audioBitrate : options.videoBitrate,
      lengthMs: fileLengthMs,
      sink: async (file, bytes) => {
        await sink({ track, ...file }, bytes);
        report.segments += 1;
        report.bytes += bytes.length;
      },
      onError: (message) => {
        report.errors.push(message);
        options.onError?.(track, message);
      },
    });
    const { container, codec } = recorder.format;
    const report: TrackReport = {
      track,
      mode: "media-recorder",
      format: { container, codec },
      segments: 0,
      bytes: 0,
      dropped: 0,
      errors: [],
    };
    running.set(track, { recorder, report });
  };
  const end = async (track: WebviewTrack): Promise<TrackReport | null> => {
    const found = running.get(track);
    running.delete(track);
    await found?.recorder.stop();
    if (track === "mic") letSoundGo();
    return found?.report ?? null;
  };

  try {
    start("camera", camera);
    await sound;
    start("mic", mic);
  } catch (error) {
    letSoundGo();
    await Promise.allSettled([...running.keys()].map(end));
    throw error;
  }
  const recording: MediaRecording = {
    mode: "media-recorder",
    tracks: [...running.keys()],
    setServerOffset: (offsetMs) => time.setOffset(offsetMs),
    stopTrack: end,
    stop: async () =>
      (await Promise.all([...running.keys()].map(end))).filter((one) => one !== null),
  };
  return recording;
};
