import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { type Browser, type BrowserContextOptions, expect, type Page } from "@playwright/test";
import { FOLDER } from "./run";

/** Something a page may complain of, and why that is right. */
interface Expected {
  what: RegExp;
  because: string;
}

let pictures = 0;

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

  private complain(text: string): void {
    if (this.away || this.expected.some(({ what }) => what.test(text))) return;
    this.complaints.push(text.slice(0, 500));
  }

  private listen(page: Page): void {
    page.on("console", (line) => {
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

  /** What they see now, kept for whoever wants to look: `07-admin-the-recruiter-is-invited.png`. */
  async picture(of: string): Promise<void> {
    pictures += 1;
    const folder = join(FOLDER, "pictures");
    mkdirSync(folder, { recursive: true });
    const name = `${String(pictures).padStart(2, "0")}-${this.name}-${of}`.replace(/\s+/g, "-");
    await this.page.screenshot({ path: join(folder, `${name}.png`), animations: "disabled" });
  }

  /** Nothing went wrong on their pages since the last time this was asked. */
  noComplaints(): void {
    const found = this.complaints.splice(0);
    expect(found, `what the ${this.name}'s pages complained of`).toEqual([]);
  }

  async leaves(): Promise<void> {
    this.noComplaints();
    await this.page.context().close();
  }
}
