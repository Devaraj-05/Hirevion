import { connect, createServer, type Socket } from "node:net";
import type { CDPSession, Page } from "@playwright/test";
import { LINE } from "./run";

/**
 * The candidate's internet connection, which the run can cut as pulling the cable does: no
 * request, no sound and no picture gets through, and the open line to the media server is gone.
 * The browser's own "offline" leaves what is already open alone, and the interview went on over
 * it; so the line to the media server leads through here, and is really broken.
 */
export class Line {
  private readonly open = new Set<Socket>();
  private away = false;

  private constructor(private readonly browser: CDPSession) {}

  /** Before the page is opened: later is too late for the packets (see `set`). */
  static async of(page: Page): Promise<Line> {
    const line = new Line(await page.context().newCDPSession(page));
    await line.browser.send("Network.enable");
    await line.set(false);
    await line.leadThrough();
    return line;
  }

  private leadThrough(): Promise<void> {
    const server = createServer((near) => {
      if (this.away) {
        near.destroy();
        return;
      }
      const far = connect(LINE.to, "127.0.0.1");
      for (const [one, other] of [
        [near, far],
        [far, near],
      ] as const) {
        this.open.add(one);
        one.pipe(other);
        one.on("error", () => one.destroy());
        one.on("close", () => {
          this.open.delete(one);
          other.destroy();
        });
      }
    });
    // It doesn't keep the run from ending.
    server.unref();
    return new Promise((resolve) => server.listen(LINE.from, "127.0.0.1", resolve));
  }

  private async set(away: boolean): Promise<void> {
    await this.browser.send("Network.emulateNetworkConditions", {
      offline: away,
      // A millisecond, always: the browser can only lose the packets of a call that began while
      // it was already holding things up (seen with Edge 159: at 0 every packet got through).
      latency: 1,
      downloadThroughput: away ? 0 : -1,
      uploadThroughput: away ? 0 : -1,
      // Of the call's packets, in percent.
      packetLoss: away ? 100 : 0,
    });
  }

  /** Gone for `seconds`, and for as long as `meanwhile` takes. */
  async lose(seconds: number, page: Page, meanwhile: () => Promise<void>): Promise<void> {
    const back = Date.now() + 1_000 * seconds;
    this.away = true;
    await this.set(true);
    try {
      for (const socket of this.open) socket.destroy();
      await meanwhile();
      await page.waitForTimeout(Math.max(0, back - Date.now()));
    } finally {
      this.away = false;
      await this.set(false);
    }
  }
}
