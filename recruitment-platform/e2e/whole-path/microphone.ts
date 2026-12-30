import type { BrowserContext, Page } from "@playwright/test";
import type { Sentence } from "./run";

/**
 * The candidate's voice. The browser's made-up camera and screen are its own; its microphone is
 * replaced by one that is quiet until the candidate says something, as a person's is. What it
 * says goes the whole way: the page's own microphone track, WebRTC, the media server, the
 * interviewer. (The browser can play a file as its microphone, but then the words come when the
 * file says so and not when the interviewer has asked.)
 */

declare global {
  interface Window {
    candidateSays?: (wav: string) => Promise<void>;
  }
}

export async function giveMicrophone(context: BrowserContext): Promise<void> {
  await context.addInitScript(() => {
    const media = navigator.mediaDevices;
    if (!media) return;
    let context: AudioContext | null = null;
    let mouth: MediaStreamAudioDestinationNode | null = null;

    // One room for all the page's microphones, never quite silent: a dead line is a fault.
    const room = (): { context: AudioContext; mouth: MediaStreamAudioDestinationNode } => {
      if (!context || !mouth) {
        context = new AudioContext({ sampleRate: 48_000 });
        mouth = context.createMediaStreamDestination();
        const hush = context.createBuffer(1, 48_000 * 2, 48_000);
        const samples = hush.getChannelData(0);
        for (let at = 0; at < samples.length; at++) samples[at] = (Math.random() - 0.5) * 0.0006;
        const source = context.createBufferSource();
        source.buffer = hush;
        source.loop = true;
        source.connect(mouth);
        source.start();
      }
      return { context, mouth };
    };

    const open = media.getUserMedia.bind(media);
    media.getUserMedia = async (wanted) => {
      const stream = await open(wanted);
      for (const track of stream.getAudioTracks()) {
        const settings = track.getSettings();
        const label = track.label;
        stream.removeTrack(track);
        track.stop();
        const [line] = room().mouth.stream.getAudioTracks();
        if (!line) throw new Error("no microphone line");
        const mine = line.clone();
        Object.defineProperty(mine, "label", { value: label });
        mine.getSettings = () => settings;
        stream.addTrack(mine);
      }
      return stream;
    };

    window.candidateSays = async (wav) => {
      const { context: air, mouth: line } = room();
      await air.resume();
      const bytes = Uint8Array.from(atob(wav), (one) => one.charCodeAt(0));
      const source = air.createBufferSource();
      source.buffer = await air.decodeAudioData(bytes.buffer);
      source.connect(line);
      await new Promise<void>((done) => {
        source.onended = () => done();
        source.start();
      });
      source.disconnect();
    };
  });
}

/** Says it aloud into the microphone; done when the last word is out. */
export async function say(page: Page, { sound }: Sentence): Promise<void> {
  await page.evaluate(async (wav) => {
    if (!window.candidateSays) throw new Error("this page has no made-up microphone");
    await window.candidateSays(wav);
  }, sound);
}
