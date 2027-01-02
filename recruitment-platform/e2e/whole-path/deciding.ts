import { readFileSync } from "node:fs";
import { type Browser, expect, type Page } from "@playwright/test";
import { confirmPassword, seedPassword, signedIn } from "../auth/support";
import { PASSPHRASE } from "./interview";
import { letter } from "./mailbox";
import { Person } from "./person";
import { APP, PORTAL } from "./run";
import { patience } from "./speed";
import { best, heading, JOB, RECRUITER, SECOND, zone } from "./story";

// After the interview: what the team sees and decides, what the candidate gets, and the log.

export async function openEvaluation({ page }: Person): Promise<void> {
  await page.getByRole("link", { name: "Evaluation", exact: true }).first().click();
  await expect(heading(page)).toHaveText("Evaluation");
  await page.getByRole("link", { name: best.name }).first().click();
  await expect(page.getByRole("heading", { level: 2, name: best.name })).toBeVisible();
}

export async function evaluated(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await openEvaluation(recruiter);
  // The workers score it in the background.
  const scored = page.getByText(/^\d+(\.\d+)?$/).first();
  await expect(async () => {
    await page.reload();
    await expect(page.getByText("Not scored yet")).toHaveCount(0, { timeout: 3_000 });
    await expect(scored).toBeVisible({ timeout: 3_000 });
  }).toPass({ timeout: patience(180), intervals: [3_000] });
  const summary = page.getByRole("region", { name: "Interview summary" });
  await expect(summary).toContainText(/\d\s*out of 10/);
  await expect(summary).toContainText("The AI's assessment, not a hiring decision.");
  // Each skill the job asks for has its score, and the words it rests on.
  for (const skill of ["Python", "PostgreSQL", "Kubernetes"]) {
    const row = page.getByRole("listitem").filter({ hasText: new RegExp(`^${skill}`) });
    await expect(row.getByRole("button", { name: /^Jump to \d+:\d\d$/ }).first()).toBeVisible();
  }
  await expect(page.getByText(/^\d+ of 100$/).first()).toBeVisible();
  // What happened on the way is explained beside the scores, and changes none of them.
  await expect(page.getByRole("log", { name: "Messages" })).toContainText("The picture froze");
  await expect(page.getByText("What the candidate agreed to")).toBeVisible();
  await recruiter.looksRight("evaluation");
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

/** Opens one of the evaluation's views; it is open once its link says so. */
async function open(page: Page, name: string): Promise<void> {
  const views = page.getByRole("navigation", { name: `Evaluation of ${best.name}` });
  const view = views.getByRole("link", { name });
  await view.click();
  await expect(view).toHaveAttribute("aria-current", "page");
}

export async function replay(recruiter: Person, said: readonly string[]): Promise<void> {
  const { page } = recruiter;
  await open(page, "Conversation");
  const player = page.getByRole("region", { name: "Recordings" });
  const tracks = player.locator("video, audio");
  // Screen, camera and microphone, once the worker has put their pieces together.
  await expect(async () => {
    if ((await tracks.count()) < 3) await page.reload();
    await expect(tracks).toHaveCount(3, { timeout: 5_000 });
  }).toPass({ timeout: patience(180), intervals: [3_000] });
  // Every word the candidate said, in order. The recogniser may have cut an answer in pieces, and
  // hears a word twice when a busy PC let the sound stand still in the middle of it.
  const lines = page
    .getByRole("list", { name: "Transcript" })
    .getByRole("button", { name: /, Candidate$/ });
  await expect(lines.first()).toBeVisible();
  const heard = (await lines.locator("span:last-child").allTextContents()).join(" ");
  const words = heard.replace(/\b(\w+)(?: \1\b)+/g, "$1");
  for (const answer of said) expect(words).toContain(answer);
  await player.getByRole("button", { name: "Play" }).click();
  // The pictures move and the sound runs, from the files the candidate's browser recorded.
  await expect
    .poll(
      () =>
        tracks.evaluateAll(
          (all) => all.filter((one) => (one as HTMLMediaElement).currentTime > 1).length,
        ),
      { timeout: patience(60) },
    )
    .toBe(3);
  await recruiter.looksRight("the recording plays");
  await player.getByRole("button", { name: "Pause" }).click();
  await page.getByLabel("Add a note").fill("Explains the trade-off without being asked.");
  await page.getByRole("button", { name: "Add note" }).click();
  await expect(page.getByText("Note added.")).toBeVisible();
  recruiter.noComplaints();
}

export async function codeResults(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await open(page, "Code");
  // What they typed; the views opened before stay in the page, out of sight.
  await expect(
    page.getByText("def merge_intervals").filter({ visible: true }).first(),
  ).toBeVisible();
  await expect(page.getByText(/^It passes all \d+ tests\.$/)).toBeVisible();
  await recruiter.looksRight("the code");
  recruiter.noComplaints();
}

/** "1 min 39 s" and "45 s", as the pages write how long something lasted. */
const secondsIn = (text: string): number =>
  60 * Number(text.match(/\b(\d+) min\b/)?.[1] ?? 0) + Number(text.match(/\b(\d+) s\b/)?.[1] ?? 0);

export async function proctored(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await open(page, "Proctoring");
  await expect(page.getByText("These are signals for a reviewer, not proof.")).toBeVisible();
  // The made-up camera never shows a face. That is noticed soon after the start, and goes on (now
  // and then as a new event) until the interview is over.
  const face = page.getByRole("list", { name: "Face not visible" }).getByRole("listitem");
  await expect(face.first()).toBeVisible();
  const lengths = (await face.allInnerTexts()).map(secondsIn);
  expect(lengths.reduce((all, one) => all + one, 0)).toBeGreaterThan(180);
  // Asked for when it was noticed: the camera's picture, and no other for something it saw.
  await expect(face.first().getByRole("img", { name: /^Main camera at / })).toBeVisible();
  await recruiter.looksRight("what was noticed");
  await face.getByRole("button", { name: "Review", exact: true }).first().click();
  await page.getByLabel("What do you make of it?").selectOption({ label: "Not relevant" });
  await page.getByLabel("Why?").fill("The room was dark; we spoke with them the whole time.");
  await page.getByRole("button", { name: "Save review" }).click();
  await expect(page.getByText("Review saved.")).toBeVisible();
  await expect(page.getByText("Not relevant", { exact: true }).first()).toBeVisible();
  await recruiter.picture("an event reviewed");
  recruiter.noComplaints();
}

export async function scoreBlind(browser: Browser): Promise<void> {
  const second = await Person.at(browser, "second person", { baseURL: APP, ...zone });
  const { page } = second;
  second.expects(/GET \/api\/v1\/auth\/session 401/, "nobody is signed in on the sign-in page");
  await signedIn(page, SECOND.email, seedPassword());
  await openEvaluation(second);
  await expect(page.getByText("Score this interview by yourself")).toBeVisible();
  await expect(page.getByText(/out of 10/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Result for/ })).toHaveCount(0);
  await second.looksRight("scoring blind");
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
  // Only now do they see what the AI made of it.
  const summary = page.getByRole("region", { name: "Interview summary" });
  await expect(summary).toContainText(/\d\s*out of 10/);
  await second.looksRight("scores sent");
  await second.leaves();
}

export async function rescore(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await open(page, "Summary");
  await page.getByRole("button", { name: "Change a score" }).click();
  const change = page.getByRole("dialog", { name: "Change a score" });
  await change.getByLabel("What").selectOption({ label: "Communication" });
  await change.getByLabel("New score (0 to 10)").fill("8");
  await change.getByLabel("Why?").fill("Clear and structured on a second listen.");
  await change.getByRole("button", { name: "Save change" }).click();
  await expect(page.getByText("Score changed.")).toBeVisible();
  await recruiter.picture("a score changed");
  recruiter.noComplaints();
}

export async function decide(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await open(page, "Summary");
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

const NEXT_STEP = "We would like to move forward, and will write to you by Friday.";

export async function feedback(recruiter: Person): Promise<void> {
  const { page } = recruiter;
  await open(page, "Candidate feedback");
  await page.getByRole("switch", { name: "The next step" }).check();
  await page.getByRole("textbox", { name: "Words for: The next step" }).fill(NEXT_STEP);
  await page.getByRole("button", { name: "Approve and share…" }).click();
  const dialog = page.getByRole("dialog", { name: `Share this with ${best.name}?` });
  await recruiter.picture("sharing feedback");
  await dialog.getByRole("button", { name: "Approve and share" }).click();
  await expect(page.getByText("Feedback shared with the candidate")).toBeVisible();
  recruiter.noComplaints();
}

export async function readsReport(candidate: Person): Promise<void> {
  await candidate.page.goto(`${PORTAL}/report`);
  const report = candidate.page.getByRole("article");
  await expect(report).toContainText(JOB);
  await expect(report).toContainText(NEXT_STEP);
  // Never a score, a recommendation or what was noticed about them.
  await expect(report).not.toContainText(/score|recommend|proctor|out of/i);
  await candidate.looksRight("reading their report");
  const saving = candidate.page.waitForEvent("download");
  await report.getByRole("link", { name: /^Download .* as a PDF$/ }).click();
  const file = readFileSync(await (await saving).path());
  expect(file.subarray(0, 5).toString()).toBe("%PDF-");
  expect(file.length).toBeGreaterThan(5_000);
  candidate.noComplaints();
}

const PLEASE = "Please delete everything you hold about me.";

export async function asksToBeForgotten(candidate: Person, recruiter: Person): Promise<void> {
  const mine = candidate.page;
  await mine.goto(`${PORTAL}/requests`);
  await mine.getByLabel("What do you need?").selectOption({ label: "Delete my data" });
  await mine.getByLabel("Details").fill(PLEASE);
  await mine.getByRole("button", { name: "Send the request" }).click();
  await expect(mine.getByRole("status")).toContainText("Request sent.");
  await candidate.looksRight("asking for deletion");
  await letter(best.email, /^We've received your request RQ-/);

  const { page } = recruiter;
  await page.goto("/requests");
  const row = page.getByRole("row").filter({ hasText: best.name });
  await expect(row).toContainText("Delete my data");
  await row.getByRole("button", { name: /^Update RQ-/ }).click();
  const dialog = page.getByRole("dialog", { name: "Update the request" });
  await expect(dialog).toContainText(PLEASE);
  // A recruiter can't delete it themselves, and is told who can.
  await expect(dialog).toContainText("Only an admin can delete it");
  await dialog.getByLabel("Reply to the candidate").fill("We are on it.");
  await recruiter.picture("taking the request on");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Request updated.")).toBeVisible();
  await mine.reload();
  await expect(mine.getByText("We are on it.")).toBeVisible();
  candidate.noComplaints();
  recruiter.noComplaints();
}

export async function forget(admin: Person, candidate: Person, recruiter: Person): Promise<void> {
  const { page } = admin;
  admin.expects(
    /POST \/api\/v1\/candidates\/[^/]+\/erase 403/,
    "the API asks for the password again before this",
  );
  await page.goto("/requests");
  await page.getByLabel("Status").selectOption({ label: "In progress" });
  const row = page.getByRole("row").filter({ hasText: best.name });
  await row.getByRole("button", { name: /^Erase the data for request RQ-/ }).click();
  const dialog = page.getByRole("dialog", { name: `Erase ${best.name}'s data?` });
  await dialog.getByLabel("I understand this can't be undone").check();
  await admin.picture("erasing");
  await dialog.getByRole("button", { name: "Erase data" }).click();
  await stepUp(page);
  await expect(page.getByText(`${best.name}'s data was erased`)).toBeVisible();
  await expect(row).toHaveCount(0);
  await admin.picture("erased");
  admin.noComplaints();

  // Nobody finds them any more, not in the job and not by their name.
  await recruiter.page.goto("/evaluation");
  await expect(heading(recruiter.page)).toHaveText("Evaluation");
  await recruiter.page.getByRole("button", { name: "Search", exact: true }).click();
  await recruiter.page.getByRole("combobox").fill(best.name);
  await expect(recruiter.page.getByRole("dialog")).toContainText("Nothing found");
  await recruiter.picture("nobody by that name");
  await recruiter.page.keyboard.press("Escape");
  await expect(recruiter.page.getByRole("main")).not.toContainText(best.name);
  recruiter.noComplaints();

  // And their account is gone with it.
  candidate.expects(/ 401$/, "they are signed out: their account is gone");
  await candidate.page.goto(`${PORTAL}/report`);
  const mine = candidate.page;
  await expect(heading(mine)).toHaveText("Sign in to the candidate portal");
  await mine.getByLabel("Email", { exact: true }).fill(best.email);
  await mine.getByLabel("Password", { exact: true }).fill(PASSPHRASE);
  await mine.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(mine.getByRole("alert").getByText("incorrect")).toBeVisible();
  await candidate.picture("the account is gone");
  candidate.noComplaints();
}

/** The password again, if the admin hasn't given it in the last few minutes. */
async function stepUp(page: Page): Promise<void> {
  const asked = page.getByRole("dialog", { name: "Confirm your password" });
  const done = page.getByText(`${best.name}'s data was erased`);
  await expect(asked.or(done).first()).toBeVisible();
  if (await asked.isVisible()) await confirmPassword(page, seedPassword());
}

/** What each of them did on this path, by the names the log gives it. */
const DONE: Record<string, readonly string[]> = {
  "Olivia Admin": [
    "auth.login.succeeded",
    "organization.candidate_access.changed",
    "user.invited",
    "auth.step_up.succeeded",
    "candidate.erased",
  ],
  [RECRUITER.name]: [
    "auth.account.activated",
    "auth.login.succeeded",
    "job.imported",
    "job.status_changed",
    "resume.uploaded",
    "screening.requested",
    "application.shortlisted",
    "interview.created",
    "booking.page.created",
    "interview.help_replied",
    "evaluation.scoring_opened",
    "recording.viewed",
    "candidate.note_added",
    "proctoring.viewed",
    "proctoring.event_reviewed",
    "score.modified",
    "hiring.decided",
    "report.released",
    "candidate.request.updated",
  ],
  Candidate: [
    "candidate.account.activated",
    "interview.booking.made",
    "candidate.device.registered",
    "interview.consent.given",
    "interview.started",
    "interview.help.requested",
    "interview.completed",
    "report.downloaded",
    "candidate.request.created",
  ],
  "AI interviewer": ["interview.question.chosen", "interview.coding.submitted"],
  [SECOND.name]: ["evaluation.human_scored", "evaluation.scoring_submitted"],
  System: ["interview.evaluated"],
};

/** Everything the log says happened, as "who: what", read page by page as the admin would. */
async function logged(page: Page): Promise<Set<string>> {
  const rows = page.getByRole("table", { name: "Audit log, newest first" }).locator("tbody tr");
  const pages = page.getByRole("navigation", { name: "Pages" });
  const found = new Set<string>();
  for (;;) {
    await expect(rows.first()).toBeVisible();
    for (const [who, what] of await rows.evaluateAll((all) =>
      all.map((row) => [
        row.querySelector("td:nth-child(2) span")?.textContent ?? "",
        row.querySelector("th")?.textContent ?? "",
      ]),
    )) {
      found.add(`${who}: ${what}`);
    }
    const next = pages.getByRole("button", { name: "Next" });
    if (!(await next.isVisible()) || (await next.isDisabled())) return found;
    const top = await rows.first().textContent();
    await next.click();
    await expect(rows.first()).not.toHaveText(top ?? "");
  }
}

export async function audited(admin: Person): Promise<void> {
  const { page } = admin;
  await page.goto("/settings/audit");
  await page.getByRole("button", { name: "Check the chain" }).click();
  await expect(page.getByText(/^Intact: /)).toBeVisible();
  await admin.looksRight("audit log");
  const found = await logged(page);
  const missing = Object.entries(DONE).flatMap(([who, all]) =>
    all.map((what) => `${who}: ${what}`).filter((one) => !found.has(one)),
  );
  expect(missing, "what the audit log doesn't show").toEqual([]);
  admin.noComplaints();
}
