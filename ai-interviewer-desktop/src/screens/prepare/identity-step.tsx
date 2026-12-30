import { cn, Label } from "@hirevion/ui";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "use-intl";
import { nextPhoto } from "../../identity/asked";
import { type Box, between, firstBox, withKey } from "../../identity/cover";
import { encode, measureCanvas, openCamera, takeFrame } from "../../identity/picture";
import {
  documentIssues,
  faceIssues,
  type Measures,
  mayUse,
  type PhotoIssue,
} from "../../identity/quality";
import { startFaceOnCamera } from "../../interview/native-services";
import {
  commands,
  type IdentityAsked,
  type IdentityDocument,
  isCommandError,
} from "../../native/commands";
import { Icon } from "../../ui/icons";
import { Button, Notice, Spinner } from "../../ui/kit";
import type { FaceObservation } from "../../vision/types";

/** The seconds of the camera's picture the face advice looks back on. */
const WATCHED_MS = 2_000;

interface Shot {
  photo: HTMLCanvasElement;
  url: string;
  measures: Measures;
  issues: PhotoIssue[];
}

/**
 * The photo of the candidate and, when it's asked for, of their ID (Q124, ADR-0162). The company's
 * own people compare them later; nothing here or on the server compares faces. The number on the
 * ID is covered here, before the photo leaves this computer. Whoever can't or won't take a photo
 * says so with one button, and still takes the interview.
 */
export function IdentityStep({
  interviewId,
  asked,
  onChanged,
  onDone,
  onError,
}: {
  interviewId: string;
  asked: IdentityAsked;
  /** What has arrived, as the server says after each photo. */
  onChanged: (asked: IdentityAsked) => void;
  onDone: (anotherWay: boolean) => void;
  onError: (error: unknown) => void;
}) {
  const t = useTranslations("prepare.identity");
  const advice = useTranslations("vision.guidance");
  const id = useId();
  const kind = nextPhoto(asked);
  const [access, setAccess] = useState<"idle" | "asking" | "on" | "blocked">("idle");
  const [documentType, setDocumentType] = useState<IdentityDocument | null>(null);
  const [shot, setShot] = useState<Shot | null>(null);
  const [tries, setTries] = useState(0);
  const [covers, setCovers] = useState<Box[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const mounted = useRef(true);
  const watched = useRef<FaceObservation[]>([]);

  const letGo = useCallback(() => {
    for (const track of stream.current?.getTracks() ?? []) track.stop();
    stream.current = null;
  }, []);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      letGo();
    };
  }, [letGo]);

  async function open() {
    setAccess("asking");
    try {
      const opened = await openCamera();
      if (!mounted.current) {
        for (const track of opened.getTracks()) track.stop();
        return;
      }
      stream.current = opened;
      setAccess("on");
    } catch (failure) {
      console.warn("identity check: the camera didn't open", failure);
      if (mounted.current) setAccess("blocked");
    }
  }

  // The keyboard and a screen reader follow the page: to the photo just taken, and to the next
  // photo's heading once one is sent.
  const heading = useRef<HTMLHeadingElement>(null);
  const review = useRef<HTMLDivElement>(null);
  const before = useRef(kind);
  useEffect(() => {
    if (shot) review.current?.focus();
  }, [shot]);
  useEffect(() => {
    if (before.current !== kind) heading.current?.focus();
    before.current = kind;
  }, [kind]);

  // The live picture, whenever it is on the page.
  const live = access === "on" && shot === null;
  useEffect(() => {
    if (live && video.current) video.current.srcObject = stream.current;
  }, [live]);

  // Whether a face is there and well placed. Without the face module the photo is taken all the
  // same: the person who compares looks at it.
  useEffect(() => {
    const camera = stream.current?.getVideoTracks()[0];
    if (kind !== "face" || access !== "on" || !camera) return;
    let stop: (() => void) | null = null;
    let over = false;
    startFaceOnCamera(camera, {
      onObservation: (seen) => {
        watched.current = [...watched.current.filter((o) => o.t > seen.t - WATCHED_MS), seen];
      },
      onError: (message) => console.warn("identity check: face tracking:", message),
    })
      .then((face) => {
        if (over) face.stop();
        else stop = () => face.stop();
      })
      .catch((failure: unknown) => console.warn("identity check: no face advice", failure));
    return () => {
      over = true;
      stop?.();
      watched.current = [];
    };
  }, [kind, access]);

  function take() {
    if (!video.current || !kind) return;
    setProblem(null);
    try {
      const photo = takeFrame(video.current);
      const seen = watched.current.at(-1);
      const measures = measureCanvas(photo, kind === "face" && seen ? seen.faces.length : null);
      setShot({
        photo,
        url: photo.toDataURL("image/jpeg", 0.9),
        measures,
        issues: kind === "face" ? faceIssues(measures, watched.current) : documentIssues(measures),
      });
      setTries((count) => count + 1);
      setCovers([]);
    } catch (failure) {
      console.warn("identity check: no picture", failure);
      setProblem("noPicture");
    }
  }

  function again() {
    setShot(null);
    setCovers([]);
    setProblem(null);
  }

  async function send() {
    if (!shot || !kind) return;
    setBusy(true);
    setProblem(null);
    try {
      const { brightness, sharpness, faces } = shot.measures;
      const next = await commands.identityPhoto(interviewId, {
        kind,
        image: await encode(shot.photo, kind === "document" ? covers : []),
        ...(kind === "document" && documentType
          ? { document_type: documentType, covered: covers.length > 0 }
          : {}),
        quality: { brightness, sharpness, ...(faces === null ? {} : { faces }) },
      });
      if (!mounted.current) return;
      setShot(null);
      setTries(0);
      setCovers([]);
      onChanged(next);
      if (nextPhoto(next) === null) {
        letGo();
        onDone(false);
      }
    } catch (failure) {
      onError(failure);
      setProblem(
        isCommandError(failure) && failure.code === "number-not-covered" ? "cover" : "notSent",
      );
    } finally {
      if (mounted.current) setBusy(false);
    }
  }

  async function anotherWay() {
    setBusy(true);
    setProblem(null);
    try {
      onChanged(await commands.identityOtherWay(interviewId));
      letGo();
      onDone(true);
    } catch (failure) {
      onError(failure);
      setProblem("notSent");
      if (mounted.current) setBusy(false);
    }
  }

  const words = (issue: PhotoIssue) =>
    issue === "blurred" || issue === "too_bright" || issue === "glare"
      ? t(`issues.${issue}`)
      : issue === "too_dark" && kind === "document"
        ? t("issues.too_dark")
        : advice(issue);
  const mustCover = kind === "document" && documentType === "aadhaar" && covers.length === 0;
  const usable = shot !== null && mayUse(shot.issues, tries);

  if (kind === null) {
    // Taken before, and the app was opened again.
    return (
      <div className="grid justify-items-start gap-5">
        <p>{t("already")}</p>
        <Button onClick={() => onDone(asked.other_way)}>{t("continue")}</Button>
      </div>
    );
  }
  return (
    <div className="grid gap-5">
      <section aria-labelledby={`${id}-what`} className="grid gap-2">
        <h3
          id={`${id}-what`}
          ref={heading}
          tabIndex={-1}
          className="w-fit font-semibold outline-none"
        >
          {t(kind === "face" ? "faceTitle" : "documentTitle")}
        </h3>
        <ul className="grid max-w-[68ch] list-disc gap-1 pl-5">
          {kind === "face" ? (
            <>
              <li>{t("face.light")}</li>
              <li>{t("face.look")}</li>
              <li>{t("face.wear")}</li>
            </>
          ) : (
            <>
              <li>{t("document.hold")}</li>
              <li>{t("document.show")}</li>
              <li>{t("document.cover")}</li>
              {asked.documents.includes("aadhaar") ? null : <li>{t("document.noAadhaar")}</li>}
            </>
          )}
        </ul>
      </section>

      {kind === "document" ? (
        <fieldset className="grid gap-2" disabled={shot !== null}>
          <legend className="mb-2 font-medium">{t("which")}</legend>
          <div className="flex flex-wrap gap-x-6 gap-y-2">
            {asked.documents.map((name) => (
              <Label key={name} className="flex items-center gap-2 font-normal text-base">
                <input
                  type="radio"
                  name={`${id}-document`}
                  value={name}
                  checked={documentType === name}
                  onChange={() => setDocumentType(name)}
                  className="size-4 accent-[var(--accent)]"
                />
                {t(`documents.${name}`)}
              </Label>
            ))}
          </div>
        </fieldset>
      ) : null}

      {access !== "on" ? (
        <Button className="w-fit" disabled={access === "asking"} onClick={() => void open()}>
          {t(access === "asking" ? "opening" : access === "blocked" ? "tryAgain" : "open")}
        </Button>
      ) : null}
      {access === "blocked" ? (
        <Notice role="alert" tone="danger">
          {t("blocked")}
        </Notice>
      ) : null}

      {live ? (
        <div className="grid gap-4">
          <video
            ref={video}
            autoPlay
            muted
            playsInline
            aria-label={t(kind === "face" ? "previewFace" : "previewDocument")}
            className={cn(
              "aspect-video w-full max-w-[40rem] rounded-[4px] bg-black object-contain",
              // As in a mirror for a face; the right way round for print. The photo never is.
              kind === "face" && "-scale-x-100",
            )}
          />
          <Button
            className="w-fit gap-2"
            disabled={kind === "document" && documentType === null}
            onClick={take}
          >
            <Icon name="Camera" />
            {t("take")}
          </Button>
        </div>
      ) : null}

      {shot ? (
        <div ref={review} tabIndex={-1} className="grid gap-4 outline-none">
          <CoverablePhoto
            url={shot.url}
            alt={t(kind === "face" ? "takenFace" : "takenDocument")}
            covers={covers}
            onCovers={kind === "document" ? setCovers : null}
          />
          <div role="status" className="grid gap-2">
            {shot.issues.length === 0 ? (
              <Notice tone="success">{t("good")}</Notice>
            ) : (
              shot.issues.map((issue) => <Notice key={issue}>{words(issue)}</Notice>)
            )}
            {mustCover ? <Notice>{t("mustCover")}</Notice> : null}
          </div>
          <div className="flex flex-wrap gap-3">
            {usable ? (
              <Button disabled={busy || mustCover} onClick={() => void send()} className="gap-2">
                {busy ? <Spinner /> : null}
                {t(shot.issues.length === 0 ? "use" : "useAnyway")}
              </Button>
            ) : null}
            <Button variant={usable ? "secondary" : "primary"} disabled={busy} onClick={again}>
              {t("again")}
            </Button>
          </div>
        </div>
      ) : null}
      {problem ? (
        <Notice role="alert" tone="danger">
          {t(`problems.${problem}` as "problems.notSent")}
        </Notice>
      ) : null}

      <section
        aria-labelledby={`${id}-other`}
        className="grid justify-items-start gap-2 border-border border-t pt-5"
      >
        <h3 id={`${id}-other`} className="font-semibold">
          {t("otherTitle")}
        </h3>
        <p className="max-w-[62ch] text-muted-foreground">{t("otherText")}</p>
        <Button variant="secondary" disabled={busy} onClick={() => void anotherWay()}>
          {t("other")}
        </Button>
      </section>
    </div>
  );
}

/** The photo taken, and for an ID the boxes over its number: drawn with the pointer, or added and
 * moved with the keyboard. */
function CoverablePhoto({
  url,
  alt,
  covers,
  onCovers,
}: {
  url: string;
  alt: string;
  covers: Box[];
  onCovers: ((next: Box[]) => void) | null;
}) {
  const t = useTranslations("prepare.identity.covers");
  const area = useRef<HTMLDivElement>(null);
  const from = useRef<{ x: number; y: number } | null>(null);
  const [drawing, setDrawing] = useState<Box | null>(null);

  const place = (event: { clientX: number; clientY: number }) => {
    const box = area.current?.getBoundingClientRect();
    if (!box?.width || !box.height) return null;
    return {
      x: Math.min(1, Math.max(0, (event.clientX - box.left) / box.width)),
      y: Math.min(1, Math.max(0, (event.clientY - box.top) / box.height)),
    };
  };

  return (
    <div className="grid gap-3">
      <div
        ref={area}
        className={cn(
          "relative w-fit max-w-[40rem] touch-none select-none overflow-hidden rounded-[4px]",
          onCovers && "cursor-crosshair",
        )}
        onPointerDown={(event) => {
          if (!onCovers || event.target instanceof HTMLButtonElement) return;
          from.current = place(event);
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={(event) => {
          const now = from.current && place(event);
          if (from.current && now) setDrawing(between(from.current, now));
        }}
        onPointerUp={() => {
          if (drawing && onCovers) onCovers([...covers, drawing]);
          from.current = null;
          setDrawing(null);
        }}
        onPointerCancel={() => {
          from.current = null;
          setDrawing(null);
        }}
      >
        <img src={url} alt={alt} draggable={false} className="block w-full" />
        {covers.map((box, index) => (
          <button
            // biome-ignore lint/suspicious/noArrayIndexKey: boxes are only added at the end or removed.
            key={index}
            type="button"
            aria-label={t("box", { n: index + 1 })}
            aria-describedby="identity-covers-how"
            style={{
              left: `${box.x * 100}%`,
              top: `${box.y * 100}%`,
              width: `${box.width * 100}%`,
              height: `${box.height * 100}%`,
            }}
            className="absolute bg-black outline-offset-2 focus-visible:outline-2 focus-visible:outline-[var(--ring)]"
            onKeyDown={(event) => {
              if (event.key === "Delete" || event.key === "Backspace") {
                event.preventDefault();
                onCovers?.(covers.filter((_, at) => at !== index));
                return;
              }
              const moved = withKey(box, event.key, event.shiftKey);
              if (!moved) return;
              event.preventDefault();
              onCovers?.(covers.map((other, at) => (at === index ? moved : other)));
            }}
          />
        ))}
        {drawing ? (
          <span
            aria-hidden
            style={{
              left: `${drawing.x * 100}%`,
              top: `${drawing.y * 100}%`,
              width: `${drawing.width * 100}%`,
              height: `${drawing.height * 100}%`,
            }}
            className="absolute bg-black/70"
          />
        ) : null}
      </div>
      {onCovers ? (
        <div className="grid gap-2">
          <p id="identity-covers-how" className="max-w-[62ch] text-muted-foreground">
            {t("how")}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => onCovers([...covers, firstBox(covers.length)])}
            >
              {t("add")}
            </Button>
            {covers.length > 0 ? (
              <Button variant="quiet" size="sm" onClick={() => onCovers(covers.slice(0, -1))}>
                {t("undo")}
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
