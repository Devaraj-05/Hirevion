import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import {
  type Browser,
  type BrowserContextOptions,
  expect,
  type Locator,
  type Page,
} from "@playwright/test";
import { violations } from "../accessibility";
import { FOLDER } from "./run";

/** Something a page may complain of, and why that is right. */
interface Expected {
  what: RegExp;
  because: string;
}

function picturesFolder(): string {
  const folder = join(FOLDER, "pictures");
  mkdirSync(folder, { recursive: true });
  return folder;
}

/** The grey shapes that stand where something is still being fetched. */
const PLACEHOLDER = ".animate-pulse";

let pictures = 0;
const everybody: Person[] = [];

/** What each person had in front of them when the walk stopped: a picture, and the page in words. */
export async function whereEverybodyWas(): Promise<void> {
  for (const person of everybody.filter(({ page }) => !page.isClosed())) {
    const file = await person.picture("when it stopped").catch(() => null);
    if (file === null) continue;
    // Without what was typed as a password, and without the hundreds of time zones to choose from.
    const words = (await person.page.locator("body").ariaSnapshot())
      .split("\n")
      .filter((one) => !/^\s*- (option |textbox ".*password)/i.test(one));
    const complaints = person.unexplained().map((one) => `# ${one}`);
    writeFileSync(
      file.replace(/\.png$/, ".txt"),
      [person.page.url(), ...complaints, ...words].join("\n"),
    );
  }
}

/**
 * One person at their own browser. Whatever their pages complain of (an error in the console, an
 * exception, a request that failed or was refused) is kept, and has to be expected or the walk
 * fails: a page can look right and still be broken underneath.
 */
export class Person {
  private readonly complaints: string[] = [];
  private readonly expected: Expected[] = [];
  private away = false;

  private constructor(
    readonly name: string,
    readonly page: Page,
  ) {}

  static async at(
    browser: Browser,
    name: string,
    options: BrowserContextOptions = {},
  ): Promise<Person> {
    const context = await browser.newContext({ locale: "en-IN", ...options });
    const person = new Person(name, await context.newPage());
    everybody.push(person);
    person.listen(person.page);
    return person;
  }

  /** A complaint that belongs to what is being tested. */
  expects(what: RegExp, because: string): this {
    this.expected.push({ what, because });
    return this;
  }

  /** While `work` runs, the connection is gone, and everything the page tries fails. */
  async whileAway(work: () => Promise<void>): Promise<void> {
    this.away = true;
    try {
      await work();
    } finally {
      this.away = false;
    }
  }

  /** Everything their browser's console said, with the time, beside the pictures. */
  private writeDown(line: string): void {
    const file = join(picturesFolder(), `console-${this.name.replace(/\s+/g, "-")}.txt`);
    appendFileSync(file, `${new Date().toISOString().slice(11, 23)} ${line.slice(0, 1_000)}\n`);
  }

  private complain(text: string): void {
    if (this.away || this.expected.some(({ what }) => what.test(text))) return;
    this.complaints.push(text.slice(0, 500));
  }

  private listen(page: Page): void {
    page.on("console", (line) => {
      this.writeDown(`${line.type()} ${line.text()}`);
      // The browser's own line about a refused request; the request itself is looked at below.
      if (line.type() !== "error" || line.text().startsWith("Failed to load resource")) return;
      this.complain(`console: ${line.text()}`);
    });
    page.on("pageerror", (error) => this.complain(`exception: ${error}`));
    page.on("requestfailed", (request) => {
      const why = request.failure()?.errorText ?? "";
      // A page that is left drops what it had asked for.
      if (why === "net::ERR_ABORTED") return;
      this.complain(`failed: ${request.method()} ${request.url()} ${why}`);
    });
    page.on("response", (response) => {
      if (response.status() < 400) return;
      const { pathname } = new URL(response.url());
      this.complain(`refused: ${response.request().method()} ${pathname} ${response.status()}`);
    });
  }

  private get placeholders(): Locator {
    return this.page.locator(PLACEHOLDER).filter({ visible: true });
  }

  /** The page has everything it asked for and suits everybody (WCAG 2.2 AA); then its picture. */
  async looksRight(of: string): Promise<void> {
    await expect(this.placeholders).toHaveCount(0);
    await this.picture(of);
    expect(await violations(this.page), `accessibility of "${of}"`).toEqual([]);
  }

  /** What they see now, kept for whoever wants to look: `07-admin-the-recruiter-is-invited.png`. */
  async picture(of: string): Promise<string> {
    pictures += 1;
    const name = `${String(pictures).padStart(2, "0")}-${this.name}-${of}`.replace(/\s+/g, "-");
    const path = join(picturesFolder(), `${name}.png`);
    // A picture of a page that is still loading shows nothing; this isn't what is tested here.
    await expect(this.placeholders)
      .toHaveCount(0, { timeout: 5_000 })
      .catch(() => {});
    await this.page.screenshot({ path, animations: "disabled" });
    return path;
  }

  /** What their pages complained of since the last time this was asked. */
  unexplained(): string[] {
    return this.complaints.splice(0);
  }

  /** Nothing went wrong on their pages since the last time this was asked. */
  noComplaints(): void {
    expect(this.unexplained(), `what the ${this.name}'s pages complained of`).toEqual([]);
  }

  async leaves(): Promise<void> {
    this.noComplaints();
    await this.page.context().close();
  }
}
