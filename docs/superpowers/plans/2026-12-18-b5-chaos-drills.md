# B5: Windows golden path, chaos drills and the installers

The last part of lane B (MASTER §16 "Chaos drills", PRD §95). Its ADR is ADR-0103.

**Unblocked** on 2026-12-18 by reinstalling Visual Studio 2022 Build Tools (the C++ workload and the MSVC ARM64 tools) and adding Rust's `aarch64-pc-windows-msvc` target. The owner asked for it.

**Exit** (PENDING_TASKS B5):

- killing the app, dropping the network, unplugging a device and failing an upload each end with complete recordings, the right events and the interview resumed;
- the installer checks pass, x64 and ARM64.

## Decisions

### The drills run the real app against the real stack

- **The app:** the debug build under `tauri-driver`, as the existing desktop e2e does. Fake camera and microphone stand in for the owner's real devices (WebView2's fake-device flags). The native checks run for real.
- **The interview:** a fresh one for each drill from `hv test-interview --text --no-coding`, in text-answer mode. No paid voice AI is needed. The phone is optional and skipped.
- **The API:** a drill instance on its own port, so whatever already runs on 8000 is left alone, with workers on.
- **A fault proxy** in Node (`e2e/drills/proxy.mjs`) sits between the app and both the API (`HV_API_URL`) and blob storage (the API's `HV_STORAGE_PUBLIC_ENDPOINT`, so the write-only upload URLs point at the proxy). Its modes:
  - `drop`: every connection reset and new ones refused, the network gone;
  - `stall`: requests held unanswered, a server that times out;
  - `fail-uploads`: blob PUTs answer 503.
- **Kill:** the app's process is killed (`taskkill /F`), relaunched, signed in, and the interview rejoined within its two minutes (C8-9).
- **Unplug:** Windows' device-removed notification can't be faked from outside. Debug builds take `HV_CHAOS_UNPLUG=<camera|microphone>:<after s>:<for s>`, which injects the monitor's own `DeviceChanged` observations for the device in use. Everything from the observation on is real: the rules, the queue, the upload, the server and the timeline. The Windows notification layer keeps its unit tests (`crates/monitor`), and physical unplugging stays in the manual hardware matrix. Release builds have no such switch.

### What a drill must show, read from the database

- **Complete recordings:** for every track, `missing` is empty and every segment the app recorded is acknowledged. Nothing is left unacknowledged on disk once the app has drained its queue.
- **The right events:**
  - kill: `TELEMETRY_GAP`, then `SESSION_INTERRUPTED` and `SESSION_RESUMED`;
  - network drop and stall: `TELEMETRY_GAP`;
  - unplug: `CAMERA_DISCONNECTED`/`CAMERA_RECONNECTED`, or the microphone's pair.

  Never a duplicate event `seq`.
- **The interview resumed:** it ends `completed`, with every question answered after the fault.

### Installers

- `bundle -- --target all` builds x64 and ARM64 (development signing).
- **x64:** a silent, non-elevated install into a temporary folder, launch to the sign-in window, then uninstall. It writes only that folder and `HKCU`.
- **ARM64** can't run on this x64 PC. Its checks are:
  - the PE headers (`AA64`) of the app and the installer's payload;
  - the Authenticode and updater signatures;
  - a silent per-user install and uninstall. The NSIS stub is x86, so it runs here.

### Not here

- **Voice drills** (killing the agent, restarting LiveKit with the voice path) need the paid speech and LLM providers. The agent-kill resume is lane C's exit test (the simulator). The drill harness gets a `--voice` switch for the owner's live run.
- **Disconnecting the third eye** needs a phone, or the third-eye page in a browser. The server's disconnect and reconnect events are covered by D3's tests; the drill is the owner's, with a real phone.

## Steps

1. Verify the Build Tools: `cargo test --workspace` and the existing desktop e2e on the stub.
2. Write the proxy, with unit tests (Node `node:test`).
3. Add the debug-only unplug switch, with Rust tests.
4. Build the drill runner `e2e/drills.mjs`: it seeds the interview, runs the app to the interview, injects the fault, recovers, answers, ends, then verifies through a small Python reader of the database (`e2e/drills/verify.py`). It writes `e2e/output/drills.json`.
5. Run every drill live; fix what they find.
6. Build and check the installers, x64 and ARM64.
7. Docs: ADR-0103, the runbook, the drill report (`docs/drills/2026-12-b5.md`), STATUS and PENDING B5.
