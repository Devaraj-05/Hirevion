import { type Browser, expect, type Page } from "@playwright/test";
import { Line } from "./line";
import { letter, linkIn } from "./mailbox";
import { giveMicrophone, say } from "./microphone";
import { Person } from "./person";
import { INTERVIEW, made, PORTAL, sentence, WHOLE_CLOCK } from "./run";
import { patience } from "./speed";
import { Stage } from "./stage";
import { best, heading, JOB, zone } from "./story";

// The candidate's side: from the invitation to the interview's end.

const PASSPHRASE = `candidate passphrase ${made.mark}`;
let line: Line;

export async function opensLink(browser: Browser): Promise<Person> {
  const candidate = await Person.at(browser, "candidate", {
    baseURL: PORTAL,
    permissions: ["camera", "microphone"],
    ...zone,
  });
  const { page } = candidate;
  await giveMicrophone(page.context());
  line = await Line.of(page);
  const invitation = await letter(best.email, /^Your interview with /);
  expect(invitation.text).toContain("you choose the time");
  const link = linkIn(invitation, /\/invitation\//);
  await page.goto(link);
  await page.getByLabel("New password", { exact: true }).fill(PASSPHRASE);
  await page.getByLabel("Confirm the new password").fill(PASSPHRASE);
  await candidate.picture("choosing a password");
  await page.getByRole("button", { name: "Set the password" }).click();
  await expect(page.getByText("You're signed in, and your password is set")).toBeVisible();
  await candidate.picture("signed in");
  candidate.noComplaints();

  // The link works once: whoever finds it later gets nothing.
  const stranger = await Person.at(browser, "stranger", { baseURL: PORTAL, ...zone });
  await stranger.page.goto(link);
  await expect(stranger.page.getByText("This link has stopped working.")).toBeVisible();
  await stranger.picture("the link is used up");
  await stranger.page.context().close();
  return candidate;
}

const card = (page: Page) => page.getByRole("listitem").filter({ hasText: JOB });

export async function book(candidate: Person): Promise<void> {
  const { page } = candidate;
  await card(page).getByRole("link", { name: "Choose your time" }).click();
  const times = page.getByRole("radio");
  await expect(times.first()).toBeVisible();
  // The soonest one that doesn't begin while they still look at the page.
  const untilNextMinute = 60 - new Date().getSeconds();
  await times.nth(untilNextMinute > 25 ? 0 : 1).check();
  await candidate.picture("choosing a time");
  await page.getByRole("button", { name: "Book this time" }).click();
  await expect(page.getByRole("status")).toContainText("Your time is booked");
  const told = await letter(best.email, /^Your interview time is confirmed: /);
  expect(told.text).toContain(`Your interview for the ${JOB} role is booked: `);
  await candidate.picture("time booked");
  candidate.noComplaints();
}

export async function agree(candidate: Person): Promise<void> {
  const { page } = candidate;
  await page.goto(PORTAL);
  await card(page).getByRole("link", { name: "take it in your browser" }).click();
  await page.waitForURL(INTERVIEW);
  await page.getByLabel("Email address").fill(best.email);
  await page.getByLabel("Password", { exact: true }).fill(PASSPHRASE);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  // A computer they haven't used before: the code went to their email.
  await expect(heading(page)).toHaveText("Check your email");
  const { subject } = await letter(best.email, /^Your Hirevion sign-in code: \d{6}$/);
  await page.getByLabel("Code", { exact: true }).fill(subject.slice(-6));
  await candidate.picture("the emailed code");
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(page.getByText(JOB).first()).toBeVisible();
  await candidate.picture("interview not open yet");
  // It opens by itself at the time they chose.
  await page.getByRole("button", { name: "Get ready", exact: true }).click({ timeout: 300_000 });
  await expect(page.getByRole("heading", { name: "Terms and Conditions" })).toBeVisible();
  const boxes = page.getByRole("checkbox");
  await expect(boxes.first()).toBeVisible();
  for (const box of await boxes.all()) await box.click();
  await candidate.picture("consent for each purpose");
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  candidate.noComplaints();
}

export async function check(candidate: Person): Promise<void> {
  const { page } = candidate;
  const press = (name: string, seconds = 20) =>
    page.getByRole("button", { name, exact: true }).click({ timeout: patience(seconds) });
  await press("Allow access");
  await say(page, sentence("answer-30"));
  await candidate.picture("camera and microphone");
  await press("Continue");
  // The test listens for three seconds, so they talk until it says what it heard.
  const microphone = page
    .getByRole("list", { name: "System check" })
    .getByRole("listitem")
    .filter({ hasText: /^Microphone/ });
  const until = Date.now() + patience(60);
  while (!(await microphone.isVisible()) && Date.now() < until) {
    await say(page, sentence("answer-29"));
  }
  await expect(microphone).toContainText("Passed");
  await press("Choose screen", 60);
  const heard = page.getByRole("button", { name: "Yes, I heard it" });
  await expect(heard).toBeVisible({ timeout: patience(60) });
  await candidate.picture("checks");
  await heard.click();
  await press("Continue without a phone", 60);
  await press("Start the eye check");
  await press("Skip the eye check");
  await expect(page.getByText("You're ready to start")).toBeVisible();
  await candidate.picture("ready to start");
  candidate.noComplaints();
}

export async function begin(candidate: Person): Promise<Stage> {
  const { page } = candidate;
  candidate.expects(
    /^console: INFO: Created TensorFlow Lite XNNPACK delegate for CPU/,
    "the face tracker writes even its good news as an error",
  );
  await page.getByRole("button", { name: "Start interview", exact: true }).click();
  const stage = new Stage(page);
  await expect(stage.theirs).toBeVisible({ timeout: patience(60) });
  await expect(page.getByText("Time left")).toBeVisible();
  for (const answer of [1, 2]) {
    expect(await stage.next()).toBe("my turn");
    if (answer === 1) await candidate.picture("first question");
    await stage.answer();
  }
  await candidate.picture("answering");
  candidate.noComplaints();
  return stage;
}

export async function drop(candidate: Person, stage: Stage): Promise<void> {
  const { page } = candidate;
  const dropped = page.getByText("Your connection dropped. We're reconnecting you");
  const t0 = Date.now(); const out = (x: string) => console.log(`DEV ${((Date.now() - t0) / 1000).toFixed(1)} ${x}`);
  page.on("console", (m) => out(`console ${m.type()} ${m.text().slice(0, 300)}`));
  let last = "";
  const timer = setInterval(async () => {
    const now = await page.evaluate(() => [navigator.onLine, document.querySelector(".notices")?.textContent, document.querySelector(".stage-side section")?.textContent, [...document.querySelectorAll(".voice-state")].map((e) => e.textContent).join("/")].join(" | ")).catch((e) => String(e).slice(0, 100));
    if (now !== last) out(now);
    last = now;
  }, 200);
  setTimeout(() => clearInterval(timer), 100_000);
  await candidate.whileAway(async () => {
    await line.lose(8, async () => {
      await expect(dropped).toBeVisible({ timeout: patience(30) });
      await candidate.picture("connection dropped");
    });
    await expect(dropped).toBeHidden({ timeout: patience(60) });
  });
  // The conversation goes on where it was.
  expect(await stage.next(120)).toBe("my turn");
  await stage.answer();
  await candidate.picture("connected again");
  candidate.noComplaints();
}

export async function help(candidate: Person, stage: Stage, recruiter: Person): Promise<void> {
  const { page } = candidate;
  expect(await stage.next()).toBe("my turn");
  await page.getByRole("button", { name: "Help", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Help" });
  await dialog.getByRole("button", { name: "Ask for help" }).click();
  await dialog.getByRole("radio", { name: "The app or my computer" }).click();
  await dialog.getByLabel("What happened? (optional)").fill("The picture froze for a moment.");
  await candidate.picture("asking for help");
  await dialog.getByRole("button", { name: "Ask for help" }).click();
  await expect(
    dialog.getByText(/^Your interview is paused, and its clock is stopped/),
  ).toBeVisible();

  const answer = recruiter.page.getByRole("button", { name: `Answer ${best.name}` });
  await expect(answer).toBeVisible({ timeout: patience(45) });
  await recruiter.picture("a candidate needs help");
  await answer.click();
  const desk = recruiter.page.getByRole("dialog", { name: `Help for ${best.name}` });
  await expect(desk.getByText("The picture froze for a moment.")).toBeVisible();
  await desk.getByLabel(`Write to ${best.name}`).fill("It is fine on our side. Please go on.");
  await desk.getByRole("button", { name: "Send", exact: true }).click();
  await expect(desk.getByRole("log")).toContainText("Please go on.");
  await recruiter.picture("answering the candidate");

  await expect(dialog.getByText("It is fine on our side. Please go on.")).toBeVisible({
    timeout: patience(45),
  });
  await candidate.picture("the answer");
  await dialog.getByRole("button", { name: "Continue the interview" }).click();
  await expect(dialog).toBeHidden();
  await desk.getByRole("button", { name: "Mark as solved" }).click();
  await expect(recruiter.page.getByText("Marked as solved.")).toBeVisible();
  await desk.getByRole("button", { name: "Close" }).first().click();
  candidate.noComplaints();
  recruiter.noComplaints();
}

export async function talk(candidate: Person, stage: Stage): Promise<void> {
  // One question for each skill at least, and more while there is time before the code.
  for (;;) {
    const now = await stage.next();
    if (now === "code") break;
    expect(now).toBe("my turn");
    await stage.answer();
  }
  expect(stage.said.length).toBeGreaterThanOrEqual(5);
  await candidate.picture("coding question");
  candidate.noComplaints();
}

export async function writeCode(candidate: Person, stage: Stage): Promise<void> {
  const { page } = candidate;
  await page.getByLabel("Language", { exact: true }).selectOption({ label: "Python" });
  await stage.code.fill("");
  await stage.code.pressSequentially(made.code, { delay: 15 });
  await page.getByRole("button", { name: "Run the examples" }).click();
  await expect(page.getByText("Your code gives the right result for the example.")).toBeVisible({
    timeout: patience(60),
  });
  await candidate.picture("the examples ran");
  await page.getByRole("button", { name: "Submit code" }).click();
  await page.getByRole("button", { name: "Submit now" }).click();
  await expect(stage.code).toBeHidden();
  candidate.noComplaints();
}

export async function finish(candidate: Person, stage: Stage): Promise<void> {
  const { page } = candidate;
  if (WHOLE_CLOCK) {
    while ((await stage.next(180)) === "my turn") await stage.answer();
  } else {
    expect(await stage.next()).toBe("my turn");
    await stage.answer();
    // They want to stop; the interviewer asks whether they are sure, and says goodbye.
    expect(await stage.next()).toBe("my turn");
    await stage.speak("stop");
    expect(await stage.next()).toBe("my turn");
    await candidate.picture("asked whether they are sure");
    await stage.speak("confirm");
    expect(await stage.next(120)).toBe("over");
  }
  await expect(page.getByText("Interview submitted")).toBeVisible();
  // Every piece of the recording has arrived before they may close the page.
  await expect(page.locator("[data-upload=done]")).toBeVisible({ timeout: patience(120) });
  await candidate.picture("interview submitted");
  candidate.noComplaints();
}
