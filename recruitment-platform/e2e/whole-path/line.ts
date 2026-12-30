import type { Page, WebSocketRoute } from "@playwright/test";

/**
 * The candidate's internet connection, which the run can cut as pulling the cable does: no
 * request and no sound gets through, and the open line to the media server is gone. The browser's
 * own "offline" leaves what is already open alone, so the interview would hardly notice.
 */
export class Line {
  private readonly open = new Set<() => Promise<void>>();
  private away = false;

  private constructor(private readonly page: Page) {}

  /** Before the page is opened: later is too late to stand between it and the media server. */
  static async of(page: Page): Promise<Line> {
    const line = new Line(page);
    await page.routeWebSocket(/\/rtc\b/, (socket) => line.joined(socket));
    return line;
  }

  private joined(socket: WebSocketRoute): void {
    if (this.away) {
      void socket.close({ code: 1001 });
      return;
    }
    console.log("DEV joined", socket.url().slice(0, 60));
    const server = socket.connectToServer();
    this.open.add(async () => {
      await socket.close({ code: 1001 });
      await server.close();
    });
  }

  /** Gone for `seconds`, and for as long as `meanwhile` takes. */
  async lose(seconds: number, meanwhile: () => Promise<void>): Promise<void> {
    const browser = await this.page.context().newCDPSession(this.page);
    const set = (away: boolean) =>
      browser.send("Network.emulateNetworkConditions", {
        offline: away,
        latency: 0,
        downloadThroughput: away ? 0 : -1,
        uploadThroughput: away ? 0 : -1,
        // Of WebRTC's packets, in percent: the voice and the pictures.
        packetLoss: away ? 100 : 0,
      });
    await browser.send("Network.enable");
    const back = Date.now() + 1_000 * seconds;
    this.away = true;
    await set(true);
    try {
      console.log("DEV sockets", this.open.size);
      for (const close of this.open) await close();
      console.log("DEV closed");
      this.open.clear();
      await meanwhile();
      await this.page.waitForTimeout(Math.max(0, back - Date.now()));
    } finally {
      this.away = false;
      await set(false);
      await browser.detach();
    }
  }
}
