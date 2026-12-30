import { expect, type Locator, type Page } from "@playwright/test";
import { say } from "./microphone";
import { sentence } from "./run";
import { patience } from "./speed";

/** What the candidate has in front of them once the interview goes on. */
export type Now = "my turn" | "code" | "over";

/** Silence after which a person takes the other to have finished. */
const QUIET_MS = 900;
/** The last words of an answer reach the interviewer within this many seconds. */
const LATE_WORDS = 10;

const wordsOf = (text: string): string[] => text.toLowerCase().match(/[a-z]+/g) ?? [];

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
   * from a person who pauses, and the rest is heard while it speaks. The words of the answer
   * before may still stand there too. So one word they haven't said in that answer will do here,
   * or the sentence's beginning when the interviewer takes over: the transcript has to have all
   * of them, and is read when the interview is over.
   */
  async speak(name: string): Promise<void> {
    const words = sentence(name);
    const before = wordsOf(this.said.at(-1) ?? "");
    const fresh = wordsOf(words.text).filter((word) => !before.includes(word));
    this.said.push(words.text);
    const caption = this.mine.locator(".voice-words");
    const shown: string[] = [];
    let begun = false;
    let talking = true;
    let early = false;
    const read = expect
      .poll(
        async () => {
          const [text = ""] = await caption.allTextContents();
          if (text !== shown.at(-1)) shown.push(text);
          begun ||= text !== "" && words.text.startsWith(text);
          return (early && begun) || wordsOf(text).some((word) => fresh.includes(word));
        },
        { timeout: patience(30), intervals: [100] },
      )
      .toBe(true)
      .catch((error) => {
        const seen = shown.map((one) => `\n  "${one}"`).join("");
        throw new Error(`"${words.text}" never stood on the screen, but:${seen}`, { cause: error });
      });
    const watch = async () => {
      while (talking) {
        early ||= await this.answering();
        await this.page.waitForTimeout(100);
      }
    };
    const saying = say(this.page, words).finally(() => {
      talking = false;
    });
    await Promise.all([read, saying, watch()]);
    await this.taken(early);
  }

  /** The interviewer thinks, speaks, or has gone on: it isn't listening to the candidate. */
  private async answering(): Promise<boolean> {
    if (await this.over.isVisible()) return true;
    const state = this.theirs.locator(".voice-state");
    return !(await state.isVisible()) || (await state.textContent())?.trim() !== "Listening to you";
  }

  /**
   * The interviewer took the turn. It says "Your turn to speak" again as soon as the candidate is
   * silent, and may wait seconds more for the last words: a second answer then would talk over it.
   * When it took over `early`, while they still spoke, it may have nothing more to say.
   */
  private async taken(early: boolean): Promise<void> {
    const silent = Date.now();
    await expect
      .poll(
        async () =>
          (await this.answering()) || (early && Date.now() - silent >= patience(LATE_WORDS)),
        { timeout: patience(45), intervals: [100] },
      )
      .toBe(true);
  }
}
