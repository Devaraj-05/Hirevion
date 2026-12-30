import { randomUUID } from "node:crypto";
import { type Browser, expect } from "@playwright/test";
import { confirmPassword, ORG_ADMIN, seedPassword, signedIn } from "../auth/support";
import { letter, linkIn } from "./mailbox";
import { Person } from "./person";
import { APP, made, madeFile } from "./run";
import { patience } from "./speed";
import { best, firstName, heading, JOB, RECRUITER, worst, zone } from "./story";

// Until the invitation: the admin's and the recruiter's side of it.

const REASON = "Runs the same systems we do, and shows it in their resume.";

export async function addRecruiter(admin: Person): Promise<void> {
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

export async function joins(browser: Browser): Promise<Person> {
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

export async function makeJob(recruiter: Person): Promise<void> {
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

export async function rank(recruiter: Person): Promise<void> {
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

export async function shortlist(recruiter: Person): Promise<void> {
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

export async function offerTimes(recruiter: Person): Promise<void> {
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
  for (const minutes of [1, 2, 3, 4, 5, 6, 7, 8]) {
    await dialog.getByLabel("Add a time").fill(onTheWall(new Date(now + minutes * 60_000)));
    await dialog.getByRole("button", { name: "Add", exact: true }).click();
  }
  await expect(dialog.getByText("8 times, 8 places.")).toBeVisible();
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
