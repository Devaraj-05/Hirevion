// The candidate's way through the real app against the real API, for the chaos drills (B5,
// ADR-0103): sign in, take the drill's interview, get ready, start, answer, end, and rejoin after
// a restart. The labels are the app's English text. The eye check reads canned looks
// (`HV_DESKTOP_STUB_GAZE=1`), because WebView2's fake camera shows no face.
import { startWithFakeMedia } from "../harness.mjs";

export const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export const button = (text) => `//button[normalize-space()="${text}"]`;
const heading = (text) => `//h1[normalize-space()="${text}"]`;
const ANSWER = `//label[normalize-space()="Your answer"]/following-sibling::textarea`;
const AGREE = `//label[starts-with(normalize-space(), "I have read and agree")]`;
const NEEDS_ATTENTION = `//*[starts-with(normalize-space(), "These need attention")]`;

/** A promise that gives up after `ms`, so a dead app can't hang the drill. */
function within(promise, ms, what) {
  let timer;
  const late = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(`${what} took over ${ms} ms`)), ms);
  });
  return Promise.race([promise, late]).finally(() => clearTimeout(timer));
}

export class Candidate {
  constructor(session, log) {
    this.session = session;
    this.log = log;
  }

  static async launch(server, application, log) {
    return new Candidate(await startWithFakeMedia(server, application), log);
  }

  async close() {
    await within(this.session.end(), 15_000, "ending the session").catch(() => undefined);
  }

  /** Whether `selector` is on screen now, without waiting. */
  async shows(selector) {
    try {
      const [element] = await this.session.findAll(selector);
      return element ? await element.displayed() : false;
    } catch {
      return false;
    }
  }

  /** What the candidate sees now, in a few words: the page's heading and the clock. */
  async glance() {
    const read = (selector) =>
      this.session
        .find(selector)
        .then((element) => element.text())
        .catch(() => "none");
    return `${await read("h1")} | ${await read("header time")}`;
  }

  /** Waits until one of `selectors` (by name) shows, and returns that name. */
  async first(selectors, timeout) {
    const deadline = Date.now() + timeout;
    while (Date.now() < deadline) {
      for (const [name, selector] of Object.entries(selectors)) {
        if (await this.shows(selector)) return name;
      }
      await pause(500);
    }
    throw new Error(`none of ${Object.keys(selectors).join(", ")} showed in ${timeout} ms`);
  }

  card(title, action) {
    return `//h2[normalize-space()="${title}"]/ancestor::li[1]//button[normalize-space()="${action}"]`;
  }

  /** From launch: the sign-in, or straight to the rejoin screen when a session was saved. */
  async signIn({ email, password }) {
    const where = await this.first(
      {
        signIn: heading("Sign in to your interview"),
        rejoin: heading("Rejoin your interview"),
        update: heading("Update required"),
      },
      90_000,
    );
    if (where === "update") throw new Error("the API asks for a newer app");
    if (where === "rejoin") return "rejoin";
    // The sign-in shows for a moment while a saved session is looked up: after a restart that
    // leads to the rejoin screen by itself.
    for (let look = 0; look < 10; look += 1) {
      await pause(500);
      if (!(await this.shows("input[type=email]"))) return "rejoin";
    }
    await (await this.session.find("input[type=email]")).type(email);
    await (await this.session.find("input[type=password]")).type(password);
    await this.session.click("button[type=submit]");
    await this.session.waitFor(heading("Your interviews"), 60_000);
    return "list";
  }

  /** The preparation page (camera, system check, apps, Terms, phone, eye check), then Start. */
  async getReady(title) {
    const s = this.session;
    await s.click(this.card(title, "Get ready"), 30_000);
    await s.waitFor(heading("Get ready for your interview"), 30_000);

    await s.click(button("Allow access"), 30_000);
    await s.click(button("Continue"), 30_000);

    // The system check, with this PC's real native checks; a failed one is run again (the
    // microphone check can miss the fake device's tone while the PC is busy).
    for (let attempt = 1; ; attempt += 1) {
      await s.click(button("Yes, I heard it"), 120_000);
      const next = await this.first(
        {
          attention: NEEDS_ATTENTION,
          agree: AGREE,
          apps: button("Continue anyway (test server)"),
          appsAgain: button("Check again"),
        },
        60_000,
      );
      if (next !== "attention") break;
      const problem = await (await s.find(NEEDS_ATTENTION)).text();
      if (attempt === 3) throw new Error(`the system check keeps failing: ${problem}`);
      this.log(`system check: ${problem} Checking again.`);
      await s.click(button("Check again"));
    }

    // Open apps: the test server lets Start go on with them open (ADR-0088).
    const apps = await this.first(
      { agree: AGREE, apps: button("Continue anyway (test server)") },
      60_000,
    );
    if (apps === "apps") await s.click(button("Continue anyway (test server)"));

    await s.waitFor(AGREE, 30_000);
    await s.click("button[role=checkbox][aria-checked=false]");

    // The phone is optional for the test interview.
    // The QR code can arrive as it is pressed and move the button away: press it again.
    for (let press = 0; press < 5; press += 1) {
      await s.click(button("Continue without a phone"), 30_000);
      await pause(1_500);
      if (await this.shows(button("Start the eye check"))) break;
    }

    await s.click(button("Start the eye check"), 30_000);
    for (let point = 1; point <= 5; point += 1) {
      const target = `//button[@aria-label="Point ${point}"]`;
      await s.waitFor(target, 20_000);
      for (let tries = 0; tries < 5 && (await this.shows(target)); tries += 1) {
        await (await s.find(target)).click().catch(() => undefined);
        await pause(1_500);
      }
    }
    await s.waitFor(`//*[normalize-space()="Eye check done."]`, 30_000);

    await s.waitFor(`//*[normalize-space()="You're all set."]`, 30_000);
    await s.click(button("Start interview"));
    await s.waitFor(button("End Interview"), 90_000);
  }

  /** Types `text` as the answer (unless it is there already) and presses Send once. True when
   * the answer went: the box empties. */
  async send(text, timeout = 60_000) {
    const box = await this.session.waitFor(ANSWER, 90_000);
    if (!(await box.property("value"))) await box.type(text);
    const send = await this.session.waitFor(button("Send answer"), 30_000);
    const deadline = Date.now() + 90_000;
    while ((await send.property("disabled")) && Date.now() < deadline) await pause(500);
    await send.click();
    const until = Date.now() + timeout;
    while (Date.now() < until) {
      if (!(await (await this.session.find(ANSWER)).property("value"))) return true;
      await pause(500);
    }
    return false;
  }

  /** Sends `text`, pressing Send again every `every` ms until it goes or `timeout` passes. */
  async answer(text, { timeout = 180_000, every = 15_000 } = {}) {
    const deadline = Date.now() + timeout;
    while (Date.now() < deadline) {
      if (await this.send(text, every)) return;
      this.log("the answer didn't go; sending again");
    }
    throw new Error(`the answer wasn't accepted within ${timeout} ms`);
  }

  async end() {
    await this.session.click(button("End Interview"), 30_000);
    await this.session.click(button("End interview"), 30_000);
    await this.session.waitFor(heading("Thank you"), 90_000);
  }

  /** After a restart: the saved session's rejoin screen (or the list's Rejoin), then Rejoin now,
   * again while the server still sees the old connection closing. */
  async rejoin(credentials, title) {
    if ((await this.signIn(credentials)) === "list") {
      await this.session.click(this.card(title, "Rejoin interview"), 30_000);
    }
    for (let attempt = 1; attempt <= 6; attempt += 1) {
      // The app rejoins by itself when nothing is in the way; the button is for when it can't.
      const now = await this.first(
        { interview: button("End Interview"), press: button("Rejoin now") },
        60_000,
      );
      if (now === "interview") return attempt;
      await this.session.click(button("Rejoin now"), 5_000).catch(() => undefined);
      const next = await this.first(
        { interview: button("End Interview"), again: button("Rejoin now") },
        45_000,
      ).catch(() => "none");
      if (next === "interview") return attempt;
      const notice = await this.session
        .find(`//*[@role="alert" or @role="status"]`)
        .then((element) => element.text())
        .catch(() => "");
      this.log(`rejoin ${attempt} refused: ${notice || "no message"}`);
      await pause(10_000);
    }
    throw new Error("couldn't rejoin the interview");
  }
}
