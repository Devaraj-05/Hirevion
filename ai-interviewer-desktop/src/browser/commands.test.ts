import { describe, expect, it, vi } from "vitest";
import rust from "../../src-tauri/src/app/interview.rs?raw";
import { createCommands, INTERVIEW_ROUTES, type Parts } from "./commands";
import { ApiFailure } from "./failure";
import { openJournal } from "./journal";

/**
 * The browser answers the desktop's commands: the same names, the same routes, the same errors.
 * These tests read the desktop's own files, so a command added there and forgotten here fails.
 */

/** Every source file as text, by its path from `src/`. */
const FILES = Object.fromEntries(
  Object.entries(
    import.meta.glob<string>(["../**/*.{ts,tsx}", "!../**/*.test.{ts,tsx}"], {
      query: "?raw",
      import: "default",
      eager: true,
    }),
  ).map(([file, text]) => [
    file.startsWith("./") ? `browser/${file.slice(2)}` : file.replace("../", ""),
    text,
  ]),
);
const files = (keep: (file: string) => boolean) => Object.keys(FILES).filter(keep);
const inBrowser = (file: string) => file.startsWith("browser/");
const silent = await openJournal(null);
const parts = (over: Partial<Parts> = {}): Parts => ({
  about: { name: "Firefox 141", os: "Linux" },
  session: {} as Parts["session"],
  recordings: {} as Parts["recordings"],
  services: {} as Parts["services"],
  share: {} as Parts["share"],
  thirdEye: {} as Parts["thirdEye"],
  page: {} as Parts["page"],
  journal: silent,
  ...over,
});
const none = new Headers();

describe("the browser's commands", () => {
  it("answers every command the screens call, and no other", () => {
    const called = ["native/commands.ts", "recording/native.ts"].flatMap((file) =>
      [...(FILES[file] ?? "").matchAll(/invoke<[^(]*>\(\s*"(\w+)"/g)].map((match) => match[1]),
    );
    expect(called.length).toBeGreaterThan(30);
    expect(new Set(Object.keys(createCommands(parts())))).toEqual(new Set(called));
  });

  it("sends each interview action where the desktop's Rust sends it", () => {
    const snake = (name: string) => name.replace(/(?!^)([A-Z])/g, "_$1").toLowerCase();
    const routes = Object.fromEntries(
      [...rust.matchAll(/Self::(\w+) => \(Method::(\w+), "([^"]+)"\)/g)].map(
        ([, name, method, path]) => [snake(name ?? ""), [method, path]],
      ),
    );
    expect(INTERVIEW_ROUTES).toEqual(routes);
  });

  it("notes which call failed and why, never what was in it", async () => {
    const journal = await openJournal(null);
    const forInterview = async () => {
      throw new ApiFailure(409, "help-closed", "Closed", { status: 409 });
    };
    const { interview_request: request, problem_log: log } = createCommands(
      parts({ session: { forInterview } as unknown as Parts["session"], journal }),
    );
    const args = { interviewId: "a1", action: "help_message", body: { text: "My number is 5" } };
    await expect(request?.(args, none)).rejects.toMatchObject({ code: "help-closed" });
    expect(await log?.({}, none)).toMatch(/ api: help_message failed: help-closed$/);
  });

  it("rejects like the desktop: a code, a detail and the problem's own fields", async () => {
    const { profile } = createCommands(
      parts({
        session: {
          profile: async () => {
            throw new ApiFailure(403, "browser-not-allowed", "No", { status: 403, more: 1 });
          },
        } as unknown as Parts["session"],
      }),
    );
    await expect(profile?.({}, none)).rejects.toEqual({
      code: "browser-not-allowed",
      detail: "No",
      extra: { status: 403, more: 1 },
    });
  });

  it("never lets anything but an id into a path", async () => {
    const forInterview = vi.fn();
    const { interview_request: request } = createCommands(
      parts({ session: { forInterview } as unknown as Parts["session"] }),
    );
    for (const interviewId of ["", "../me", "a/b", "x?y=1", "%2e%2e", 7]) {
      await expect(request?.({ interviewId, action: "start" }, none)).rejects.toMatchObject({
        code: "invalid-interview",
      });
    }
    await expect(request?.({ interviewId: "ab-1", action: "logout" }, none)).rejects.toMatchObject({
      code: "invalid-action",
    });
    expect(forInterview).not.toHaveBeenCalled();
  });

  it("takes only the camera and the microphone from the page's recorder", async () => {
    const keep = vi.fn(async (segment: object) => ({ ...segment, bytes: 3 }));
    const { recording_store_segment: store } = createCommands(
      parts({ recordings: { keep } as unknown as Parts["recordings"] }),
    );
    const headers = (track: string) =>
      new Headers({
        "x-hv-track": track,
        "x-hv-seq": "7",
        "x-hv-started-at-ms": "1000",
        "x-hv-duration-ms": "10000",
        "x-hv-container": "webm",
        "x-hv-codec": "vp8",
      });
    await expect(store?.(new Uint8Array(3), headers("camera"))).resolves.toEqual({
      track: "camera",
      seq: 7,
      bytes: 3,
      state: "pending",
    });
    await expect(store?.(new Uint8Array(3), headers("screen-1"))).rejects.toMatchObject({
      code: "invalid-segment",
    });
  });
});

describe("the two builds", () => {
  it("keeps the browser's code out of the app", () => {
    const uses = files((file) => !inBrowser(file)).filter((file) =>
      /from "[^"]*\/browser\//.test(FILES[file] ?? ""),
    );
    expect(files(inBrowser).length).toBeGreaterThan(20);
    expect(uses).toEqual([]);
  });

  it("keeps Tauri out of the browser's code", () => {
    const uses = files(inBrowser).filter((file) =>
      /(from|import\()\s*"@tauri-apps/.test(FILES[file] ?? ""),
    );
    expect(uses).toEqual([]);
  });

  it("stands in for every part of Tauri the screens import", () => {
    const wanted = files((file) => !file.startsWith("spikes/")).flatMap((file) =>
      [...(FILES[file] ?? "").matchAll(/from "@tauri-apps\/api\/(\w+)"/g)].map((m) => m[1]),
    );
    const there = files((file) => file.startsWith("browser/tauri/")).map((file) =>
      file.replace("browser/tauri/", "").replace(".ts", ""),
    );
    expect(new Set(there)).toEqual(new Set(wanted));
  });

  it("puts no token in the page's storage", () => {
    const written = files(inBrowser).filter((file) =>
      /localStorage|sessionStorage|document\.cookie\s*=/.test(FILES[file] ?? ""),
    );
    expect(written).toEqual([]);
  });
});
