import { type Recorded, SERVICES_EVENTS, type ServicesStarted } from "../native/commands";
import type { Bus } from "./bus";
import { codeOf, failure } from "./failure";
import type { Page } from "./page";
import { Monitor, type MonitorDeps } from "./proctoring";
import type { Recordings } from "./recordings";
import type { ScreenShare } from "./screen-share";

/** What runs while an interview is on, as `services.rs` runs it for the app. */
export class Services {
  private monitor: Monitor | null = null;
  private recording = false;
  private interviewId: string | null = null;
  private wantsScreen = false;

  constructor(
    private readonly deps: Omit<MonitorDeps, "capturing">,
    private readonly recordings: Recordings,
    private readonly share: ScreenShare,
    private readonly page: Page,
    private readonly bus: Bus,
  ) {
    share.onStopped = () => void this.screenStopped();
  }

  /** Starts what isn't running yet; safe to call again. */
  async start(interviewId: string, records: readonly Recorded[] | null): Promise<ServicesStarted> {
    if (this.interviewId !== null && this.interviewId !== interviewId) await this.stop();
    this.interviewId = interviewId;
    this.wantsScreen = records === null || records.includes("screen");
    const problems: ServicesStarted["problems"] = [];
    void this.page.keepAwake(true);
    if (!this.monitor) {
      try {
        this.monitor = await Monitor.open(
          { ...this.deps, capturing: () => this.recordings.recordsScreen },
          interviewId,
        );
      } catch (error) {
        problems.push({ part: "proctoring", code: codeOf(error) });
      }
    }
    if (!this.recording) {
      try {
        await this.recordings.start(interviewId, this.wantsScreen);
        this.recording = true;
      } catch (error) {
        problems.push({ part: "recording", code: codeOf(error) });
      }
    }
    if (this.recording && this.wantsScreen && !this.recordings.recordsScreen) {
      // A reloaded page has lost the share: the candidate is asked for it, and the interview
      // doesn't wait for that. The server sees that no screen is recorded meanwhile.
      if (this.share.current) {
        const begun = await this.recordings.startScreen();
        if (!begun) problems.push({ part: "recording", code: "screen-not-recorded" });
      } else void this.askAgain();
    }
    if (!this.wantsScreen) this.share.release();
    // The screens open the camera and the microphone next.
    await this.page.still();
    return {
      proctoring: this.monitor !== null,
      monitoring: this.monitor !== null,
      recording: this.recording,
      screen: this.recordings.recordsScreen,
      policy: this.monitor
        ? {
            thresholds: this.monitor.policy.thresholds,
            accommodations: this.monitor.policy.accommodations,
          }
        : null,
      problems,
    };
  }

  /** The interview is over: the last events and segments, then the rest in the background. */
  async stop(): Promise<void> {
    this.interviewId = null;
    this.bus.emit(SERVICES_EVENTS.stopMedia);
    const { monitor } = this;
    this.monitor = null;
    await monitor?.stop();
    if (this.recording) await this.recordings.finish();
    this.recording = false;
    this.share.release();
    await this.page.keepAwake(false);
  }

  get current(): Monitor {
    if (!this.monitor) throw failure("not-monitoring");
    return this.monitor;
  }

  private async askAgain(): Promise<void> {
    const shared = await this.share.want({ again: true, needed: true });
    if (shared && this.recording && this.wantsScreen) await this.recordings.startScreen();
  }

  private async screenStopped(): Promise<void> {
    if (!this.recording || !this.wantsScreen) return;
    this.monitor?.screenStopped("sharing_stopped");
    await this.recordings.stopScreen();
    await this.askAgain();
  }
}
