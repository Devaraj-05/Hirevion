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

  /**
   * Says it, reading their own words on the screen as they are heard. On a busy computer the
   * sound can stand still for half a second; then the interviewer takes over early, as it does
   * from a person who pauses, and the rest is heard while it speaks. So any of the words will do
   * here: the transcript has to have all of them, and is read when the interview is over.
   */
  async speak(name: string): Promise<void> {
    const words = sentence(name);
    this.said.push(words.text);
    const caption = this.mine.locator(".voice-words");
    const read = expect
      .poll(
        async () => {
          const [text = ""] = await caption.allTextContents();
          return text.trim() !== "" && words.text.includes(text.trim());
        },
        { message: `reads "${words.text}"`, timeout: patience(30), intervals: [100] },
      )
      .toBe(true);
    await Promise.all([read, say(this.page, words)]);
    await this.taken();
  }

  /** The interviewer took the turn: it thinks, speaks, or has gone on. */
  async taken(): Promise<void> {
    await expect
      .poll(() => this.look(), { timeout: patience(45), intervals: [100] })
      .not.toBe("my turn");
  }
}
