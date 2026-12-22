// `node e2e/drills.mjs [--skip-build] [--only kill,drop] [--drop-seconds 300]`
//
// The chaos drills (B5, ADR-0103, MASTER §16): the real debug app against the real local stack
// (`hv up`), one fault per drill, each on a fresh text-answer interview of the test candidate:
//   kill          the app is killed mid-interview, relaunched and the interview rejoined;
//   drop          the network to the API and to blob storage is gone (5 minutes, as SP-12's exit
//                 asks), an answer sent into it, and sent again once it is back;
//   stall         the server stops answering for a minute (a server timeout);
//   fail-uploads  every segment upload is refused for two minutes;
//   unplug-camera / unplug-mic
//                 the device in use is unplugged for 20 s (debug-only `HV_CHAOS_UNPLUG`).
// Each must end with complete recordings, its events and the interview resumed (judge.mjs),
// read from the database by e2e/drills/stack.py. The report goes to e2e/output/drills.json.
//
// What it starts, and stops again: an API on 127.0.0.1:8000 (LiveKit's webhooks, which tell the
// server a candidate left, go there), the fault proxies in front of it and of blob storage, and
// tauri-driver with the app. Port 8000 must be free. The camera and microphone are WebView2's
// fake devices; the screen is really recorded, into the local stack's storage.
// Set UV to uv's path when it isn't on PATH, and POSTGRES_PORT/VALKEY_PORT as for `hv`.
import { execFile, spawn, spawnSync } from "node:child_process";
import { mkdirSync, openSync, writeFileSync } from "node:fs";
import { connect } from "node:net";
import { dirname, join } from "node:path";
import { promisify } from "node:util";
import { powershell } from "../scripts/powershell.mjs";
import { Candidate, pause } from "./drills/flow.mjs";
import { coverage, judge, recordingsComplete } from "./drills/judge.mjs";
import { FaultProxy } from "./drills/proxy.mjs";
import { stopProcessTree, withDriver } from "./driver.mjs";
import { ensureEdgeDriver } from "./edge-driver.mjs";
import {
  application,
  appRoot,
  driverIsUp,
  ensureDebugApp,
  FAKE_MEDIA_ENV,
  findTauriDriver,
} from "./harness.mjs";

const REPO = dirname(appRoot);
const OUTPUT = join(appRoot, "e2e", "output");
const UV = process.env.UV ?? "uv";
const API_PORT = 8000;
// The one LiveKit address the app's content security policy allows (Caddy, `hv up`).
const LIVEKIT = "wss://livekit.hirevion.localhost";
const DRIVER_PORT = process.env.HV_E2E_PORT ?? "4444";
const SERVER = `http://127.0.0.1:${DRIVER_PORT}`;

function option(name, fallback) {
  const at = process.argv.indexOf(name);
  return at > 0 && process.argv[at + 1] ? process.argv[at + 1] : fallback;
}
const DROP_SECONDS = Number(option("--drop-seconds", "300"));
const STALL_SECONDS = Number(option("--stall-seconds", "60"));
const FAIL_SECONDS = Number(option("--fail-seconds", "120"));
const UNPLUG = { after: 20, lasting: 20 };

const ANSWERS = [
  "In my last role I moved a slow report endpoint onto a queue-backed worker, and its p95 fell by half.",
  "I would give every payment request an idempotency key the server stores, so a retry never charges twice.",
  "I start from traces: find the slowest dependency on the hot path, then cache, batch or parallelise around it.",
];

const log = (line) => console.log(`  ${new Date().toISOString().slice(11, 19)} ${line}`);
const now = () => new Date().toISOString();

/** `stack.py <args>`: its last output line is JSON. Never blocks: the fault proxies run in this
 * process, and the app's traffic would stop while it waited. */
async function stack(...args) {
  const run = await promisify(execFile)(
    UV,
    ["run", "python", "ai-interviewer-desktop/e2e/drills/stack.py", ...args],
    { cwd: REPO, encoding: "utf8", env: process.env, maxBuffer: 16 * 1024 * 1024 },
  ).catch((error) => {
    throw new Error(`stack.py ${args[0]} failed: ${error.stderr || error.stdout || error.message}`);
  });
  const last = run.stdout.trim().split(/\r?\n/).at(-1)?.trim() ?? "";
  if (!last.startsWith("{")) throw new Error(`stack.py ${args[0]} said: ${run.stdout}`);
  return JSON.parse(last);
}

function portTaken(port) {
  return new Promise((resolve) => {
    const socket = connect({ port, host: "127.0.0.1" });
    socket.once("connect", () => {
      socket.destroy();
      resolve(true);
    });
    socket.once("error", () => resolve(false));
  });
}

async function until(test, timeout, what) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (await Promise.resolve(test()).catch(() => false)) return;
    await pause(1_000);
  }
  throw new Error(`${what} within ${timeout / 1000} s`);
}

/** The drill API: workers on (the proctoring watcher raises the server's events), and signed
 * upload URLs pointing at the storage proxy. */
async function startApi(storagePublic) {
  if (await portTaken(API_PORT)) {
    throw new Error(`port ${API_PORT} is in use: the drills run their own API there`);
  }
  const output = openSync(join(OUTPUT, "drill-api.log"), "w");
  const api = spawn(UV, ["run", "hv", "api", "--port", String(API_PORT), "--no-reload"], {
    cwd: REPO,
    env: { ...process.env, STORAGE_PUBLIC_ENDPOINT: storagePublic, HV_LIVEKIT_PUBLIC_URL: LIVEKIT },
    stdio: ["ignore", output, output],
  });
  try {
    await until(
      async () => (await fetch(`http://127.0.0.1:${API_PORT}/api/v1/health/live`)).ok,
      180_000,
      "the drill API didn't come up (e2e/output/drill-api.log)",
    );
  } catch (error) {
    stopProcessTree(api);
    throw error;
  }
  return api;
}

/** The app's processes: the debug build only, never an installed copy. */
function appPids() {
  const found = powershell(
    "Get-CimInstance Win32_Process -Filter \"Name='AI-Interview.exe'\" | " +
      "Where-Object { $_.ExecutablePath -ieq $env:HV_ARG_APP } | ForEach-Object { $_.ProcessId }",
    { APP: application },
  );
  return (found.stdout ?? "").split(/\s+/).filter(Boolean).map(Number);
}

function killApp() {
  const pids = appPids();
  if (pids.length === 0) throw new Error("the app isn't running");
  for (const pid of pids) {
    spawnSync("taskkill", ["/PID", String(pid), "/T", "/F"], { stdio: "ignore" });
  }
  return pids;
}

/** Each drill: what it does after the first answer, and the events it must leave. */
const DRILLS = {
  kill: {
    events: ["SESSION_INTERRUPTED", "SESSION_RESUMED"],
    // The silence between the kill and LiveKit's word that the candidate left.
    allowed: ["TELEMETRY_GAP", "SCREEN_CAPTURE_STOPPED"],
    async run(drill) {
      await drill.candidate.answer(ANSWERS[0]);
      await pause(15_000); // a few segments uploaded, the next one part-recorded
      drill.from();
      drill.note.killed = killApp();
      await drill.candidate.close();
      log(`killed ${drill.note.killed.join(", ")}; relaunching in 45 s`);
      await pause(45_000); // LiveKit reports the candidate gone; the server interrupts
      drill.candidate = await Candidate.launch(SERVER, application, log);
      drill.note.rejoinAttempts = await drill.candidate.rejoin(drill.credentials, drill.title);
      drill.to();
      await drill.candidate.answer(ANSWERS[1]);
    },
  },
  drop: {
    events: ["TELEMETRY_GAP"],
    allowed: ["SCREEN_CAPTURE_STOPPED"], // no screen segments arrive during the outage either
    async run(drill) {
      await drill.candidate.answer(ANSWERS[0]);
      await settled(drill);
      drill.from();
      drill.proxies.api.set("drop");
      drill.proxies.storage.set("drop");
      // Mid-answer: the candidate presses Send into the outage; the answer must survive it.
      drill.note.sentDuringFault = await drill.candidate.send(ANSWERS[1], 20_000);
      while (Date.now() - drill.fromMs < DROP_SECONDS * 1000) {
        log(`during the outage: ${await drill.candidate.glance()}`);
        await pause(10_000);
      }
      drill.proxies.api.set("pass");
      drill.proxies.storage.set("pass");
      drill.to();
      await drill.candidate.answer(ANSWERS[1]);
      await drill.candidate.answer(ANSWERS[2]);
    },
  },
  stall: {
    events: ["TELEMETRY_GAP"],
    allowed: ["SCREEN_CAPTURE_STOPPED"], // no screen segments arrive during the outage either
    async run(drill) {
      await drill.candidate.answer(ANSWERS[0]);
      await settled(drill);
      drill.from();
      drill.proxies.api.set("stall");
      drill.proxies.storage.set("stall");
      drill.note.sentDuringFault = await drill.candidate.send(ANSWERS[1], 20_000);
      await pause(Math.max(0, STALL_SECONDS * 1000 - (Date.now() - drill.fromMs)));
      drill.proxies.api.set("pass");
      drill.proxies.storage.set("pass");
      drill.to();
      await drill.candidate.answer(ANSWERS[1]);
      await drill.candidate.answer(ANSWERS[2]);
    },
  },
  "fail-uploads": {
    events: [],
    async run(drill) {
      await drill.candidate.answer(ANSWERS[0]);
      drill.from();
      drill.proxies.storage.set("fail-uploads");
      await drill.candidate.answer(ANSWERS[1]);
      await pause(Math.max(0, FAIL_SECONDS * 1000 - (Date.now() - drill.fromMs)));
      drill.proxies.storage.set("pass");
      drill.to();
      await drill.candidate.answer(ANSWERS[2]);
    },
  },
  "unplug-camera": unplugDrill("camera", ["CAMERA_DISCONNECTED", "CAMERA_RECONNECTED"]),
  "unplug-mic": unplugDrill("microphone", ["MIC_DISCONNECTED", "MIC_RECONNECTED"]),
};

function unplugDrill(device, events) {
  return {
    events,
    env: { HV_CHAOS_UNPLUG: `${device}:${UNPLUG.after}:${UNPLUG.lasting}` },
    async run(drill) {
      // The unplug is timed from the start of proctoring, which is the start of the interview.
      drill.from(drill.startedMs + UNPLUG.after * 1000);
      await drill.candidate.answer(ANSWERS[0]);
      const back = drill.startedMs + (UNPLUG.after + UNPLUG.lasting + 5) * 1000;
      await pause(Math.max(0, back - Date.now()));
      drill.to(drill.startedMs + (UNPLUG.after + UNPLUG.lasting) * 1000);
      await drill.candidate.answer(ANSWERS[1]);
    },
  };
}

/** Monitoring and recording take some seconds to start: a mid-interview fault waits for them. */
async function settled(drill) {
  await pause(Math.max(0, drill.startedMs + 20_000 - Date.now()));
}

async function runDrill(name, nativeDriver, proxies) {
  const spec = DRILLS[name];
  console.log(`\n${name}`);
  const seeded = await stack("seed", name);
  if (seeded.running.length > 0) {
    await stack("abandon", seeded.interview_id);
    throw new Error(
      `the test candidate has interviews running (${seeded.running.join(", ")}); the app would ` +
        "rejoin those. End them first (stack.py abandon <id>).",
    );
  }
  log(`interview ${seeded.interview_id}, "${seeded.job_title}"`);
  const drill = {
    name,
    title: seeded.job_title,
    credentials: { email: seeded.email, password: seeded.password },
    proxies,
    note: {},
    candidate: null,
    from(at = Date.now()) {
      this.fromMs = at;
      this.fault = { from: new Date(at).toISOString() };
    },
    to(at = Date.now()) {
      this.fault.to = new Date(at).toISOString();
    },
  };
  const record = { drill: name, interview_id: seeded.interview_id, began: now() };
  for (const proxy of Object.values(proxies)) {
    proxy.set("pass");
    proxy.counts = { passed: 0, dropped: 0, stalled: 0, failed: 0 };
  }
  const env = {
    ...process.env,
    HV_API_URL: proxies.api.url(),
    ...FAKE_MEDIA_ENV,
    HV_DESKTOP_STUB_GAZE: "1",
    ...spec.env,
  };
  delete env.HV_DESKTOP_STUB;
  try {
    await withDriver(
      {
        command: findTauriDriver(),
        args: ["--port", DRIVER_PORT, "--native-driver", nativeDriver],
        env,
        ready: () => driverIsUp(DRIVER_PORT),
        timeoutMs: 30_000,
      },
      async () => {
        drill.candidate = await Candidate.launch(SERVER, application, log);
        try {
          await drill.candidate.signIn(drill.credentials);
          await drill.candidate.getReady(drill.title);
          drill.startedMs = Date.now();
          log("interview started");
          await spec.run(drill);
          await drill.candidate.end();
          log("interview ended; waiting for the uploads to drain");
          // The app keeps uploading after the end: it stays open until every track is in.
          let whole = 0;
          await until(
            async () => {
              // Complete, and up to the end: the last segments may not be announced yet.
              const seen = await stack("verify", seeded.interview_id);
              const done =
                recordingsComplete(seen.recordings).ok &&
                coverage(seen.recordings, seen, drill.fault).length === 0;
              // Three looks in a row: closing the app would cut a last segment short.
              whole = done ? whole + 1 : 0;
              if (done) await pause(5_000);
              return whole === 3;
            },
            300_000,
            "the recordings weren't complete",
          ).catch((error) => log(error.message));
        } catch (error) {
          await drill.candidate.session
            .screenshot()
            .then((png) => writeFileSync(join(OUTPUT, `drill-${name}.png`), png))
            .catch(() => undefined);
          throw error;
        } finally {
          await drill.candidate.close();
        }
      },
    );
  } catch (error) {
    record.error = error.message;
    log(`failed: ${error.message}`);
  }
  // Events the server raises late (a gap closes 30 s after it ends) get a moment to land.
  await pause(20_000);
  record.ended = now();
  record.fault = drill.fault ?? null;
  record.note = drill.note;
  record.proxies = Object.fromEntries(
    Object.entries(proxies).map(([key, proxy]) => [key, { ...proxy.counts }]),
  );
  record.verified = await stack("verify", seeded.interview_id);
  record.checks = judge(
    record.verified,
    spec,
    drill.fault?.to ? drill.fault : { to: record.ended },
  );
  if (record.error)
    record.checks.unshift({ check: "ran to the end", ok: false, detail: record.error });
  record.ok = record.checks.every((check) => check.ok);
  if (["in_progress", "interrupted", "invited"].includes(record.verified.status)) {
    await stack("abandon", seeded.interview_id);
  }
  for (const check of record.checks) {
    log(`${check.ok ? "PASS" : "FAIL"} ${check.check}${check.detail ? `: ${check.detail}` : ""}`);
  }
  log(`events: ${JSON.stringify(record.verified.events)}`);
  return record;
}

async function main() {
  if (process.platform !== "win32") throw new Error("the desktop app runs on Windows only.");
  mkdirSync(OUTPUT, { recursive: true });
  const only = option("--only", "");
  const names = only ? only.split(",") : Object.keys(DRILLS);
  const unknown = names.filter((name) => !DRILLS[name]);
  if (unknown.length) throw new Error(`unknown drill(s): ${unknown.join(", ")}`);

  ensureDebugApp();
  const nativeDriver = await ensureEdgeDriver();
  const config = await stack("config");
  const proxies = {
    api: new FaultProxy({ target: `http://127.0.0.1:${API_PORT}/api/v1`, name: "api" }),
    storage: new FaultProxy({ target: config.storage_endpoint, name: "storage" }),
  };
  for (const proxy of Object.values(proxies)) await proxy.start();
  let api;
  const report = { started: now(), drills: [] };
  const save = () => writeFileSync(join(OUTPUT, "drills.json"), JSON.stringify(report, null, 2));
  try {
    api = await startApi(proxies.storage.url());
    log(`API on ${API_PORT}; app → ${proxies.api.url()}, uploads → ${proxies.storage.url()}`);
    for (const name of names) {
      report.drills.push(await runDrill(name, nativeDriver, proxies));
      save();
    }
  } finally {
    if (api) stopProcessTree(api);
    for (const proxy of Object.values(proxies)) await proxy.stop();
    report.finished = now();
    save();
  }
  const failed = report.drills.filter((drill) => !drill.ok).map((drill) => drill.drill);
  console.log(
    failed.length
      ? `\n${failed.length} drill(s) failed: ${failed.join(", ")} (e2e/output/drills.json)`
      : `\nAll ${report.drills.length} drills passed (e2e/output/drills.json).`,
  );
  return failed.length ? 1 : 0;
}

process.exitCode = await main().catch((error) => {
  console.error(`\ndrills: ${error.message}`);
  return 1;
});
