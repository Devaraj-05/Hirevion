import { expect, type Locator, type Page } from "@playwright/test";
import { say } from "./microphone";
import { sentence } from "./run";
import { patience } from "./speed";

/** What the candidate has in front of them once the interview goes on. */
export type Now = "my turn" | "code" | "over";

/** Silence after which a person takes the other to have finished. */
const QUIET_MS = 900;

/** The interview as the candidate follows it: on the screen, and by speaking when it says so. */
export class Stage {
  readonly mine: Locator;
  readonly theirs: Locator;
  readonly code: Locator;
  readonly question: Locator;
  /** Everything the candidate said, to look for in the transcript. */
  readonly said: string[] = [];
  private readonly over: Locator;
  private answers = 0;

  constructor(readonly page: Page) {
    const voice = (speaker: string) => page.locator(`.voice[data-speaker="${speaker}"]`);
    this.mine = voice("candidate");
    this.theirs = voice("interviewer");
    this.code = page.getByRole("textbox", { name: "Code", exact: true });
    this.question = page.locator(".question-number").first();
    this.over = page.getByText("Interview submitted");
  }

  private async look(): Promise<Now | null> {
    if (await this.over.isVisible()) return "over";
    if (await this.code.isVisible()) return "code";
    const state = this.mine.locator(".voice-state");
    if (!(await state.isVisible())) return null;
    return (await state.textContent())?.trim() === "Your turn to speak" ? "my turn" : null;
  }

  /** Waits until it is the candidate's turn and stays so, a coding question opens, or it's over. */
  async next(seconds = 90): Promise<Now> {
    const until = Date.now() + patience(seconds);
    let since = 0;
    for (;;) {
      const now = await this.look();
      if (now === "over" || now === "code") return now;
      if (now === null) since = 0;
      else {
        since ||= Date.now();
        if (Date.now() - since >= QUIET_MS) return now;
      }
      if (Date.now() > until) {
        const shown = (await this.page.locator("body").innerText()).replace(/\s+/g, " ");
        throw new Error(`nothing for the candidate to do after ${seconds} s: ${shown}`);
      }
      await this.page.waitForTimeout(100);
    }
  }

  /** Answers aloud with words they haven't used yet. */
  async answer(): Promise<void> {
    this.answers += 1;
    await this.speak(`answer-${this.answers}`);
  }

  /** Says it, and reads their own words on the screen as they were heard. */
  async speak(name: string): Promise<void> {
    const words = sentence(name);
    this.said.push(words.text);
    await say(this.page, words);
    await expect(this.mine.locator(".voice-words")).toContainText(words.text, {
      timeout: patience(30),
    });
    await this.taken();
  }

  /** The interviewer took the turn: it thinks, speaks, or has gone on. */
  async taken(): Promise<void> {
    await expect
      .poll(() => this.look(), { timeout: patience(45), intervals: [100] })
      .not.toBe("my turn");
  }

  /** The connection is gone for `seconds`: no request, no message and no sound gets through. */
  async loseConnection(seconds: number, meanwhile: () => Promise<void>): Promise<void> {
    const browser = await this.page.context().newCDPSession(this.page);
    const line = (away: boolean) =>
      browser.send("Network.emulateNetworkConditions", {
        offline: away,
        latency: 0,
        downloadThroughput: away ? 0 : -1,
        uploadThroughput: away ? 0 : -1,
        // Of WebRTC's packets, in percent: `offline` alone lets the voice through.
        packetLoss: away ? 100 : 0,
      });
    await browser.send("Network.enable");
    const back = Date.now() + 1_000 * seconds;
    await line(true);
    try {
      await meanwhile();
      await this.page.waitForTimeout(Math.max(0, back - Date.now()));
    } finally {
      await line(false);
      await browser.detach();
    }
  }
}
