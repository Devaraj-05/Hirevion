import type { Page } from "@playwright/test";
import notice from "../../src/spikes/gallery-notice.json" with { type: "json" };

/** What the Rust side answers, by command, and by `command:action` for `interview_request`. An
 * `error` rejects as a `CommandError`; `wait` never answers. */
export type Answer = { ok: unknown } | { error: string; extra?: Record<string, unknown> } | "wait";

const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const interview = (over: Record<string, unknown> = {}) => ({
  id: "i-1",
  job_title: "Backend Engineer",
  status: "invited",
  starts_at: ago(60),
  expires_at: ago(-1440),
  duration_minutes: 45,
  third_eye: "optional",
  proctoring_level: "standard",
  coding: true,
  attempt: "available",
  reconnect_until: null,
  choose_time_at: null,
  ...over,
});

export const profile = (interviews: Record<string, unknown>[] = [{}]) => ({
  candidate: { id: "c-1", name: "Meera Iyer", email: "meera@example.test", locale: "en-IN" },
  organization: {
    id: "o-1",
    name: "Acme Talent",
    support_email: "talent@acme.example",
    brand: { name: "Acme Talent", accent_color: "#0b6e4f", logo_url: null },
    logo_data: null,
  },
  interviews: interviews.map(interview),
});

const pass = (check: string) => ({ check, status: "pass", value: "ok", detail: null });
const BRIEFING = {
  instructions: ["Find a quiet, well-lit room.", "Keep your face visible throughout."],
  mandatory_checks: ["camera", "microphone", "network"],
  notice,
  accommodations: { requested: [], approved: [] },
  kept_days: { recordings: 90, report: 365 },
  third_eye: "optional",
  app_rules: { blocked: [], allowed: [] },
  open_apps: "close",
};

export const ANSWERS: Record<string, Answer> = {
  app_info: {
    ok: {
      version: "0.1.0",
      channel: "stable",
      arch: "x86_64",
      os: "Windows 11",
      debug: true,
      stub: true,
      canned_gaze: true,
    },
  },
  release_check: { ok: { status: "ok" } },
  profile: { error: "not-signed-in" },
  sign_in: { ok: { status: "ok", ...profile() } },
  native_checks: {
    ok: ["cpu", "memory", "disk", "os", "displays", "audio_output"].map(pass),
  },
  screen_capture_probe: { ok: pass("screen_capture") },
  apps_to_close: {
    ok: {
      blocked: [{ name: "ChatGPT.exe", window_title: "ChatGPT", category: "ai_assistant" }],
      background: [{ name: "AnyDesk.exe", window_title: null, category: "remote_access" }],
      open: [{ name: "chrome.exe", window_title: "Inbox - Mail", category: null }],
    },
  },
  api_round_trip: { ok: { rtt_ms: 24 } },
  network_upload: { ok: { mbps: 12, bytes: 1_000_000, elapsed_ms: 660 } },
  app_check: { ok: null },
  third_eye_pair: {
    ok: {
      pairing_id: "p-1",
      status: "issued",
      qr: { size: 21, path: "M0 0h7v7h-7z M14 0h7v7h-7z M0 14h7v7h-7z M9 9h3v3h-3z" },
      link: "https://eye.example.test/#t=abc",
      expires_at: ago(-2),
      device: null,
    },
  },
  third_eye_status: {
    ok: {
      pairing_id: "p-1",
      status: "issued",
      qr: null,
      link: null,
      expires_at: null,
      device: null,
    },
  },
  third_eye_preview: { ok: null },
  "interview_request:briefing": { ok: BRIEFING },
  "interview_request:network_room": { ok: { livekit_url: null, token: null, room: null } },
  "interview_request:consents": { ok: { id: "consent", complete: true, missing: [] } },
  "interview_request:system_checks": { ok: { id: "checks", passed: true, failed_mandatory: [] } },
  problem_log: {
    ok: [
      "2027-01-01T09:00:00.000Z app: started, version 0.2.0",
      `2027-01-01T09:12:41.250Z recording: screen-1 stopped: ${"device lost ".repeat(12)}`,
    ].join("\n"),
  },
  "interview_request:problem_report": {
    ok: { reference: "IV-0042-1", kept_until: "2027-01-31T09:00:00Z" },
  },
  "interview_request:help": {
    ok: {
      help: null,
      company: "Acme Talent",
      support_email: "talent@acme.example",
      waiting_until: null,
    },
  },
};

/** Changes an answer while the page runs: the candidate closed their apps. */
export async function answerWith(page: Page, command: string, answer: Answer): Promise<void> {
  await page.evaluate(
    ([name, value]) => {
      (window as unknown as { native: Record<string, unknown> }).native[name] = value;
    },
    [command, answer] as const,
  );
}

/** Puts the stand-in in place of Rust before the page starts. */
export async function withNative(page: Page, over: Record<string, Answer> = {}): Promise<void> {
  await page.addInitScript(
    (answers) => {
      let next = 0;
      Object.assign(window, { native: answers });
      Object.assign(window, {
        __TAURI_INTERNALS__: {
          metadata: { currentWindow: { label: "main" }, currentWebview: { label: "main" } },
          transformCallback: () => next++,
          unregisterCallback: () => undefined,
          invoke: (command: string, args?: { action?: string }) => {
            const answer =
              answers[args?.action ? `${command}:${args.action}` : command] ?? answers[command];
            if (answer === "wait") return new Promise(() => undefined);
            if (answer && "error" in answer) {
              return Promise.reject({ code: answer.error, extra: answer.extra });
            }
            return Promise.resolve(answer ? answer.ok : null);
          },
        },
        __TAURI_EVENT_PLUGIN_INTERNALS__: { unregisterListener: () => undefined },
      });
    },
    { ...ANSWERS, ...over },
  );
}
