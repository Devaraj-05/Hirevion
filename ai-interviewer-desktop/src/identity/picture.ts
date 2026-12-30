import { type Box, pixelsOf } from "./cover";
import { type Measures, measure } from "./quality";

/** What the server takes (700 KB), and the longest side worth sending. */
export const MAX_BYTES = 700 * 1024;
const MAX_WIDTH = 1920;
const MEASURED_WIDTH = 640;
const QUALITIES = [0.92, 0.85, 0.75, 0.6] as const;

/** The camera, as sharp as it goes: small print on an ID needs it. */
export async function openCamera(): Promise<MediaStream> {
  return navigator.mediaDevices.getUserMedia({
    video: { width: { ideal: 1920 }, height: { ideal: 1080 } },
    audio: false,
  });
}

function contextOf(canvas: HTMLCanvasElement): CanvasRenderingContext2D {
  const context = canvas.getContext("2d", { willReadFrequently: true });
  if (!context) throw new Error("no 2D canvas");
  return context;
}

function canvasOf(width: number, height: number): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  return canvas;
}

/** The frame on the screen now, as the camera sees it (not mirrored as the preview is). */
export function takeFrame(video: HTMLVideoElement): HTMLCanvasElement {
  if (!video.videoWidth || !video.videoHeight) throw new Error("the camera has no picture");
  const scale = Math.min(1, MAX_WIDTH / video.videoWidth);
  const canvas = canvasOf(
    Math.round(video.videoWidth * scale),
    Math.round(video.videoHeight * scale),
  );
  contextOf(canvas).drawImage(video, 0, 0, canvas.width, canvas.height);
  return canvas;
}

export function measureCanvas(photo: HTMLCanvasElement, faces: number | null): Measures {
  const scale = Math.min(1, MEASURED_WIDTH / photo.width);
  const small = canvasOf(Math.round(photo.width * scale), Math.round(photo.height * scale));
  const context = contextOf(small);
  context.drawImage(photo, 0, 0, small.width, small.height);
  return measure(context.getImageData(0, 0, small.width, small.height), faces);
}

/** Bytes as base64, a piece at a time: one call can't take a whole photo's arguments. */
export function toBase64(bytes: Uint8Array): string {
  let text = "";
  for (let at = 0; at < bytes.length; at += 0x8000) {
    text += String.fromCharCode(...bytes.subarray(at, at + 0x8000));
  }
  return btoa(text);
}

/**
 * The photo as the JPEG to send, with the boxes painted over what they cover. Drawn on a fresh
 * canvas and then encoded, so nothing of the covered part is in the file.
 */
export async function encode(photo: HTMLCanvasElement, covers: readonly Box[]): Promise<string> {
  for (const scale of [1, 0.75, 0.5]) {
    const canvas = canvasOf(Math.round(photo.width * scale), Math.round(photo.height * scale));
    const context = contextOf(canvas);
    context.drawImage(photo, 0, 0, canvas.width, canvas.height);
    context.fillStyle = "#000";
    for (const cover of covers) {
      const area = pixelsOf(cover, canvas.width, canvas.height);
      context.fillRect(area.x, area.y, area.width, area.height);
    }
    for (const quality of QUALITIES) {
      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob(resolve, "image/jpeg", quality),
      );
      if (blob && blob.size <= MAX_BYTES) return toBase64(new Uint8Array(await blob.arrayBuffer()));
    }
  }
  throw new Error("the photo couldn't be made small enough");
}
