import { randomUUID } from "node:crypto";
import { type Browser, expect, type Page, test } from "@playwright/test";
import { confirmPassword, ORG_ADMIN, seedPassword, signedIn } from "../auth/support";
import { letter, linkIn } from "./mailbox";
import { giveMicrophone, say } from "./microphone";
import { Person, whereEverybodyWas } from "./person";
import { APP, INTERVIEW, made, madeFile, PORTAL, sentence, WHOLE_CLOCK } from "./run";
import { patience } from "./speed";
import { Stage } from "./stage";

/**
 * The whole path once, as people walk it (audit Q45): an admin adds a recruiter; the recruiter
 * makes a job, ranks resumes, shortlists and offers times; the candidate books, takes the
 * interview aloud, writes code, loses the connection, asks for help and finishes; a second person
 * scores without seeing the AI's scores; a person decides; the candidate reads their report and
 * has their data deleted; and the audit log shows it all. Everything is real but the AI and the
 * speech vendors (`hv whole-path`). Each step asserts what that person sees.
 */

const [best, , worst] = made.people;
const RECRUITER = { name: "Asha Nair", email: `asha.nair.${made.mark}@example.test` };
const JOB = made.job.title;
const firstName = best.name.split(" ")[0];
const REASON = "Runs the same systems we do, and shows it in their resume.";
const zone = { timezoneId: "Asia/Kolkata" };

test.afterEach(async () => {
  const info = test.info();
  if (info.status !== info.expectedStatus) await whereEverybodyWas();
});

test("the whole path, from adding a recruiter to deleting the candidate's data", async ({
  browser,
}) => {
  const admin = await Person.at(browser, "admin", { baseURL: APP, ...zone });
  await test.step("an admin allows browser interviews and adds a recruiter", () =>
    addRecruiter(admin));
  const recruiter = await test.step("the recruiter chooses a password and signs in", () =>
    joins(browser));
  await test.step("the recruiter makes a job from its description", () => makeJob(recruiter));
  await test.step("the recruiter uploads resumes and sees the ranking", () => rank(recruiter));
  await test.step("the recruiter shortlists, with a reason", () => shortlist(recruiter));
  await test.step("the recruiter offers times for the interview", () => offerTimes(recruiter));
  const candidate = await test.step("the candidate opens the link and chooses a password", () =>
    opensLink(browser));
  await test.step("the candidate chooses a time", () => book(candidate));
  await test.step("the candidate signs in to the interview and agrees, purpose by purpose", () =>
    agree(candidate));
  await test.step("the candidate's computer is checked", () => check(candidate));
  const stage = await test.step("the interview starts, and the candidate answers aloud", () =>
    begin(candidate));
  await test.step("the connection drops for a moment and comes back", () => drop(candidate, stage));
  await test.step("the candidate asks a person for help, and the recruiter answers", () =>
    help(candidate, stage, recruiter));
  await test.step("the candidate answers until the coding question", () => talk(candidate, stage));
  await test.step("the candidate writes code, runs the examples and submits it", () =>
    writeCode(candidate, stage));
  await test.step("the interview goes on, and ends", () => finish(candidate, stage));
  await test.step("the evaluation is there, and a colleague is asked to score", () =>
    evaluated(recruiter));
  await test.step("the recording plays, beside what was said", () => replay(recruiter, stage));
  await test.step("the code was run on its tests", () => codeResults(recruiter));
  await test.step("a second person scores without seeing the AI's scores", () =>
    scoreBlind(browser));
  await test.step("the recruiter selects the candidate, who is told by email", () =>
    decide(recruiter));
  await test.step("the recruiter shares feedback, and the candidate reads it", () =>
    feedback(recruiter, candidate));
  await test.step("the candidate asks for their data to be deleted, and it is", () =>
    forget(candidate, recruiter));
  await test.step("the audit log shows all of it, unbroken", () => audited(admin));
  for (const person of [admin, recruiter, candidate]) await person.leaves();
});

const heading = (page: Page) => page.getByRole("heading", { level: 1 });

async function addRecruiter(admin: Person): Promise<void> {
  const { page } = admin;
  admin
    .expects(/GET \/api\/v1\/auth\/session 401/, "nobody is signed in on the sign-in page")
    .expects(/POST \/api\/v1\/auth\/login 401/, "the API asks an admin for their second step")
    .expects(/POST \/api\/v1\/users 403/, "the API asks for the password again before this");
  await signedIn(page, ORG_ADMIN, seedPassword());
  await page.goto("/settings/organization");
  const allowed = page.getByRole("switch", { name: "Recruiters may allow a browser" });
  await expect(allowed).not.toBeChecked();
  await allowed.click();
  await expect(page.getByText("Candidate sign-in setting saved")).toBeVisible();
  await expect(allowed).toBeChecked();
  await admin.picture("browser interviews allowed");

  await page.goto("/recruiters");
  await page.getByRole("button", { name: "Invite recruiter" }).click();
  const sheet = page.getByRole("dialog", { name: "Invite a recruiter" });
  await sheet.getByLabel("Name", { exact: true }).fill(RECRUITER.name);
  await sheet.getByLabel("Work email").fill(RECRUITER.email);
  await sheet.getByRole("button", { name: "Send invitation" }).click();
  await confirmPassword(page, seedPassword());
  await expect(sheet).toBeHidden();
  await expect(page.getByRole("row").filter({ hasText: RECRUITER.email })).toContainText("Invited");
  await admin.picture("recruiter invited");
  admin.noComplaints();
}

async function joins(browser: Browser): Promise<Person> {
  const person = await Person.at(browser, "recruiter", { baseURL: APP, ...zone });
  const { page } = person;
  person.expects(/GET \/api\/v1\/auth\/session 401/, "nobody is signed in on the sign-in page");
  await page.goto(linkIn(await letter(RECRUITER.email, /./), /\/set-password\//));
  const password = `recruiter passphrase ${randomUUID().slice(0, 8)}`;
  await page.getByLabel("New password", { exact: true }).fill(password);
  await page.getByLabel("Confirm the new password").fill(password);
  await person.picture("choosing a password");
  await page.getByRole("button", { name: "Set the password" }).click();
  await expect(page).toHaveURL(/\/login\?set=1$/);
  await page.getByLabel("Email").fill(RECRUITER.email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(heading(page)).toHaveText("Jobs");
  await person.picture("signed in");
  person.noComplaints();
  return person;
}

async function makeJob(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Upload job" }).first().click();
  await (await chooser).setFiles(madeFile(made.job.description));
  const sheet = page.getByRole("dialog", { name: "New jobs" });
  // Read in the background: the sheet follows the new job until its description is read.
  const opened = sheet.getByRole("link", { name: /^Open / });
  await expect(opened).toBeVisible({ timeout: patience(60) });
  await recruiter.picture("job read");
  await opened.click();
  await expect(heading(page)).toHaveText(JOB);
  for (const skill of ["Python", "PostgreSQL", "Kubernetes"]) {
    await expect(page.getByText(skill, { exact: true }).first()).toBeVisible();
  }
  await page.getByRole("button", { name: "Open job" }).click();
  await expect(page.getByText("The job is now Open.")).toBeVisible();
  await recruiter.picture("job open");
  recruiter.noComplaints();
}

async function rank(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await page.getByRole("link", { name: "Resumes", exact: true }).click();
  await page
    .getByRole("region", { name: "Resume uploads" })
    .getByLabel("Choose files")
    .setInputFiles(made.people.map(({ resume }) => madeFile(resume)));
  for (const { name } of made.people) {
    await expect(page.getByText(name).first()).toBeVisible({ timeout: patience(90) });
  }
  await recruiter.picture("resumes read");

  await page.getByRole("link", { name: "Ranking", exact: true }).click();
  await page.getByRole("button", { name: `Rank all ${made.people.length}` }).click();
  await expect(page.getByText(`${made.people.length} resumes ranked.`)).toBeVisible({
    timeout: patience(90),
  });
  // The best fit comes first and the worst last, and nobody is turned down by the ranking.
  const rows = page.getByRole("table", { name: "Ranked candidates for this job" });
  await expect(rows.getByRole("row").nth(1)).toContainText(best.name);
  await expect(rows.getByRole("row").nth(made.people.length)).toContainText(worst.name);
  await expect(rows.getByText("Rejected")).toHaveCount(0);
  await recruiter.picture("ranking");
  recruiter.noComplaints();
}

async function shortlist(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await page.getByLabel(`Select ${best.name}`).check();
  await page.getByRole("button", { name: "Shortlist…" }).click();
  const dialog = page.getByRole("dialog", { name: `Shortlist ${best.name}?` });
  await dialog.getByLabel(/^Why/).fill(REASON);
  // The email as they will get it, with every {{…}} filled in.
  await expect(dialog.getByText(`Hello ${firstName},`)).toBeVisible();
  const send = dialog.getByRole("button", { name: "Shortlist and email" });
  await expect(send).toBeEnabled();
  await recruiter.picture("shortlisting with a reason");
  await send.click();
  await expect(page.getByText("1 candidate shortlisted")).toBeVisible();
  const told = await letter(best.email, new RegExp(`^Your application for ${JOB} at `));
  expect(told.text).toContain(`Hello ${firstName},`);
  expect(told.text).toContain("would like to take it further");
  await recruiter.picture("shortlisted");
  recruiter.noComplaints();
}

/** What a clock on the wall in India shows, as a field for a date and a time takes it. */
function onTheWall(at: Date): string {
  const text = at.toLocaleString("sv-SE", { timeZone: zone.timezoneId });
  return text.slice(0, 16).replace(" ", "T");
}

async function offerTimes(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await page.getByLabel(`Select ${best.name}`).check();
  await page.getByRole("button", { name: "Schedule interviews" }).click();
  const dialog = page.getByRole("dialog", { name: "Schedule an interview" });
  await dialog.getByRole("radio", { name: "Candidates choose a time" }).click();
  await dialog.getByRole("button", { name: "More rules" }).click();
  await dialog.getByLabel("Can be chosen until").selectOption({ label: "The time starts" });
  // Today only: no hours of the week, but a few times that begin in the next minutes.
  const days = dialog.getByRole("group", { name: "On these days" });
  for (const day of ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]) {
    await days.getByRole("button", { name: day, pressed: true }).click();
  }
  await dialog.getByLabel("People per time").fill("1");
  const now = Date.now();
  for (const minutes of [2, 4, 6, 8, 10]) {
    await dialog.getByLabel("Add a time").fill(onTheWall(new Date(now + minutes * 60_000)));
    await dialog.getByRole("button", { name: "Add", exact: true }).click();
  }
  await expect(dialog.getByText("5 times, 5 places.")).toBeVisible();
  await dialog.getByLabel("Length").selectOption({ label: "15 minutes" });
  await dialog.getByRole("checkbox", { name: "Include a coding question" }).check();
  await dialog.getByLabel("Coding minutes").fill("5");
  const examples = dialog.getByRole("checkbox", {
    name: "Let the candidate run their code on the examples",
  });
  await examples.check();
  await dialog.getByRole("checkbox", { name: "A browser is fine too" }).check();
  await expect(dialog.getByRole("checkbox", { name: "Send the invitations now" })).toBeChecked();
  await recruiter.picture("offering times");
  await dialog.getByRole("button", { name: "Schedule and invite" }).click();
  await expect(dialog.getByRole("status")).toContainText("1 interview scheduled");
  await expect(dialog.getByRole("status")).toContainText("1 invitation sent");
  await recruiter.picture("invited");
  await dialog.getByRole("button", { name: "Done" }).click();
  recruiter.noComplaints();
}

// The candidate

const PASSPHRASE = `candidate passphrase ${made.mark}`;

async function opensLink(browser: Browser): Promise<Person> {
  const candidate = await Person.at(browser, "candidate", {
    baseURL: PORTAL,
    permissions: ["camera", "microphone"],
    ...zone,
  });
  const { page } = candidate;
  await giveMicrophone(page.context());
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

async function book(candidate: Person): Promise<void> {
  const { page } = candidate;
  await card(page).getByRole("link", { name: "Choose your time" }).click();
  const times = page.getByRole("radio");
  await expect(times.first()).toBeVisible();
  await times.first().check();
  await candidate.picture("choosing a time");
  await page.getByRole("button", { name: "Book this time" }).click();
  await expect(page.getByRole("status")).toContainText("Your time is booked");
  const told = await letter(best.email, /^Your interview time is confirmed: /);
  expect(told.text).toContain(`Your interview for the ${JOB} role is booked: `);
  await candidate.picture("time booked");
  candidate.noComplaints();
}

async function agree(candidate: Person): Promise<void> {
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

async function check(candidate: Person): Promise<void> {
  const { page } = candidate;
  const press = (name: string, seconds = 20) =>
    page.getByRole("button", { name, exact: true }).click({ timeout: patience(seconds) });
  await press("Allow access");
  await say(page, sentence("answer-30"));
  await candidate.picture("camera and microphone");
  await press("Continue");
  await press("Choose screen", 60);
  // The microphone is tested while they speak.
  const heard = page.getByRole("button", { name: "Yes, I heard it" });
  const until = Date.now() + patience(120);
  while (!(await heard.isVisible()) && Date.now() < until) {
    if (await page.getByText("Now say a few words").isVisible()) {
      await say(page, sentence("answer-29"));
    }
    await page.waitForTimeout(250);
  }
  await candidate.picture("checks");
  await heard.click();
  await press("Continue without a phone", 60);
  await press("Start the eye check");
  await press("Skip the eye check");
  await expect(page.getByText("You're ready to start")).toBeVisible();
  await candidate.picture("ready to start");
  candidate.noComplaints();
}

async function begin(candidate: Person): Promise<Stage> {
  const { page } = candidate;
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

async function drop(candidate: Person, stage: Stage): Promise<void> {
  const { page } = candidate;
  const dropped = page.getByText("Your connection dropped. We're reconnecting you");
  await candidate.whileAway(async () => {
    await stage.loseConnection(8, async () => {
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

async function help(candidate: Person, stage: Stage, recruiter: Person): Promise<void> {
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

async function talk(candidate: Person, stage: Stage): Promise<void> {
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

async function writeCode(candidate: Person, stage: Stage): Promise<void> {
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

async function finish(candidate: Person, stage: Stage): Promise<void> {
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

// The team

async function openEvaluation({ page }: Person): Promise<void> {
  await page.getByRole("link", { name: "Evaluation", exact: true }).first().click();
  await expect(heading(page)).toHaveText("Evaluation");
  await page.getByRole("link", { name: best.name }).first().click();
  await expect(page.getByRole("heading", { level: 2, name: best.name })).toBeVisible();
}

async function evaluated(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await openEvaluation(recruiter);
  // The workers score it in the background.
  const scored = page.getByText(/^\d+(\.\d+)?$/).first();
  await expect(async () => {
    await page.reload();
    await expect(page.getByText("Not scored yet")).toHaveCount(0, { timeout: 3_000 });
    await expect(scored).toBeVisible({ timeout: 3_000 });
  }).toPass({ timeout: patience(180), intervals: [3_000] });
  await recruiter.picture("evaluation");
  await page.getByRole("button", { name: "Ask someone…" }).click();
  const dialog = page.getByRole("dialog", { name: "Ask someone to score this interview" });
  const person = dialog.getByLabel("Person");
  const option = person.locator("option").filter({ hasText: SECOND.name });
  await person.selectOption({ label: (await option.textContent()) ?? "" });
  await recruiter.picture("asking a colleague to score");
  await dialog.getByRole("button", { name: "Ask to score" }).click();
  await expect(page.getByText(`${SECOND.name} was asked to score this interview`)).toBeVisible();
  recruiter.noComplaints();
}

const tab = (page: Page, name: string) =>
  page.getByRole("navigation", { name: `Evaluation of ${best.name}` }).getByRole("link", { name });

async function replay(recruiter: Person, stage: Stage): Promise<void> {
  const { page } = recruiter;
  await tab(page, "Conversation").click();
  const player = page.getByRole("region", { name: "Recordings" });
  await expect(async () => {
    if ((await player.locator("[data-track]").count()) < 3) await page.reload();
    await expect(player.locator("[data-track]")).toHaveCount(3, { timeout: 5_000 });
  }).toPass({ timeout: patience(180), intervals: [3_000] });
  const transcript = page.getByRole("list", { name: "Transcript" });
  for (const words of stage.said) await expect(transcript).toContainText(words);
  await player.getByRole("button", { name: "Play" }).click();
  // The pictures move and the sound runs, from the files the candidate's browser recorded.
  await expect
    .poll(
      () =>
        player
          .locator("video, audio")
          .evaluateAll((all) =>
            all.map((one) => (one as HTMLMediaElement).currentTime > 1).filter(Boolean),
          ),
      { timeout: patience(60) },
    )
    .toHaveLength(3);
  await recruiter.picture("the recording plays");
  await player.getByRole("button", { name: "Pause" }).click();
  recruiter.noComplaints();
}

async function codeResults(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await tab(page, "Code").click();
  await expect(page.getByText("merge_intervals").first()).toBeVisible();
  await recruiter.picture("the code");
  await tab(page, "Proctoring").click();
  await recruiter.picture("proctoring");
  recruiter.noComplaints();
}

const SECOND = { name: "Hema Manager", email: "hiring-manager@acme.example.test" };

async function scoreBlind(browser: Browser): Promise<void> {
  const second = await Person.at(browser, "second person", { baseURL: APP, ...zone });
  const { page } = second;
  second.expects(/GET \/api\/v1\/auth\/session 401/, "nobody is signed in on the sign-in page");
  await signedIn(page, SECOND.email, seedPassword());
  await openEvaluation(second);
  await expect(page.getByText("Score this interview by yourself")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Result for/ })).toHaveCount(0);
  await second.picture("scoring blind");
  const answers = page.getByRole("listitem").filter({ hasText: "The answer" });
  for (const answer of await answers.all()) {
    await answer.getByRole("textbox").first().fill("7");
    await answer.getByRole("button", { name: "Save scores" }).click();
    await expect(answer.getByText("Saved", { exact: true })).toBeVisible();
  }
  await page.getByRole("button", { name: "Send my scores…" }).click();
  await page
    .getByRole("dialog", { name: "Send your scores?" })
    .getByRole("button", { name: "Send my scores" })
    .click();
  await expect(page.getByText("Your scores are in. Here is the evaluation.")).toBeVisible();
  await second.picture("scores sent");
  await second.leaves();
}

async function decide(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await tab(page, "Summary").click();
  await page.getByRole("button", { name: `Result for ${best.name}: Pending` }).click();
  await page.getByRole("button", { name: "Selected", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: `Select ${best.name} for ${JOB}?` });
  const send = dialog.getByRole("button", { name: "Select and email" });
  await expect(send).toBeEnabled();
  // A decision needs a reason, and a person to give it.
  await send.click();
  await expect(dialog.getByRole("alert")).toHaveText("Write the reason first.");
  await dialog.getByLabel("Why selected?").fill("Clear answers, and code that works.");
  await recruiter.picture("deciding");
  await send.click();
  await expect(
    page.getByRole("button", { name: `Result for ${best.name}: Selected` }),
  ).toBeVisible();
  await recruiter.picture("decided");
  const told = await letter(best.email, new RegExp(`^Good news about your application for ${JOB}`));
  expect(told.text).toContain(`you have been selected for ${JOB}`);
  recruiter.noComplaints();
}

async function feedback(recruiter: Person, candidate: Person): Promise<void> {
  const { page } = recruiter;
  await tab(page, "Candidate feedback").click();
  await page.getByRole("button", { name: "Approve and share…" }).click();
  const dialog = page.getByRole("dialog", { name: `Share this with ${best.name}?` });
  await recruiter.picture("sharing feedback");
  await dialog.getByRole("button", { name: "Approve and share" }).click();
  await expect(page.getByText("Feedback shared with the candidate")).toBeVisible();

  await candidate.page.goto(`${PORTAL}/report`);
  await expect(candidate.page.getByRole("article")).toContainText(JOB);
  await candidate.picture("reading their report");
  candidate.noComplaints();
  recruiter.noComplaints();
}

async function forget(candidate: Person, recruiter: Person): Promise<void> {
  const mine = candidate.page;
  await mine.goto(`${PORTAL}/requests`);
  await mine.getByLabel("What do you need?").selectOption({ label: "Delete my data" });
  await mine.getByLabel("Details").fill("Please delete everything you hold about me.");
  await mine.getByRole("button", { name: "Send the request" }).click();
  await expect(mine.getByRole("status")).toContainText("Request sent.");
  await candidate.picture("asking for deletion");

  const { page } = recruiter;
  await page.goto("/requests");
  const row = page.getByRole("row").filter({ hasText: best.name });
  await expect(row).toContainText("Delete my data");
  await row.getByRole("button", { name: /^Erase the data/ }).click();
  const dialog = page.getByRole("dialog", { name: `Erase ${best.name}'s data?` });
  await dialog.getByLabel("I understand this can't be undone").check();
  await recruiter.picture("erasing");
  await dialog.getByRole("button", { name: "Erase data" }).click();
  await expect(page.getByText(`${best.name}'s data was erased`)).toBeVisible();
  await recruiter.picture("erased");
  recruiter.noComplaints();
}

async function audited(admin: Person): Promise<void> {
  const { page } = admin;
  await page.goto("/settings/audit");
  await expect(page.getByRole("table", { name: "Audit log, newest first" })).toBeVisible();
  await page.getByRole("button", { name: "Check the chain" }).click();
  await expect(page.getByText(/^Intact: /)).toBeVisible();
  await admin.picture("audit log");
  admin.noComplaints();
}
