import { cn } from "@hirevion/ui";
import { useEffect, useRef } from "react";
import { useTranslations } from "use-intl";
import type { Health } from "../../interview/health";
import { Icon } from "../../ui/icons";

/** Anything that can show itself in a `<video>`: a LiveKit track, or a plain camera track. */
export interface VideoSource {
  attach(element: HTMLVideoElement): unknown;
  detach(element: HTMLVideoElement): unknown;
}

/** A camera the app opened itself (no voice room), shown like a LiveKit track. */
export function mediaSource(track: MediaStreamTrack): VideoSource {
  return {
    attach: (element) => {
      element.srcObject = new MediaStream([track]);
    },
    detach: (element) => {
      element.srcObject = null;
    },
  };
}

export type TileStatus = Health | "off";

/**
 * One camera (C8-12): its picture, the candidate's own mirrored as in a mirror, and under it the
 * camera's name and how it is doing. Nothing is drawn over the picture (C8-43): "Confidential"
 * across a candidate's own face read as an accusation.
 */
export function CameraTile({
  kind,
  source,
  status,
  note,
}: {
  kind: "main" | "side";
  source: VideoSource | null;
  status: TileStatus;
  /** What to say when there's no picture to show. */
  note: string;
}) {
  const t = useTranslations("interview.cameras");
  const video = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    const element = video.current;
    if (!element || !source) return;
    source.attach(element);
    void element.play().catch(() => undefined);
    return () => void source.detach(element);
  }, [source]);

  // A picture that shows while the recording is down: the camera works, so say what doesn't.
  const word = status === "problem" && source ? "notRecording" : status;
  return (
    <figure className="camera-tile grid gap-1.5" data-kind={kind} data-status={status}>
      <div className="camera-frame">
        {source ? (
          <video
            ref={video}
            className={cn("camera-video", kind === "main" && "camera-mirrored")}
            autoPlay
            muted
            playsInline
            aria-label={t(`${kind}.video`)}
          />
        ) : (
          <div className="camera-empty">
            <Icon name={kind === "main" ? "Camera" : "Phone"} />
            <p>{note}</p>
          </div>
        )}
      </div>
      <figcaption className="side-line" data-status={status}>
        <span className="font-medium">{t(`${kind}.label`)}</span>
        <span className="side-state">{t(`status.${word}`)}</span>
      </figcaption>
    </figure>
  );
}
