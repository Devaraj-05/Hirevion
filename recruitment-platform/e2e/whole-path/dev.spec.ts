import { expect, test } from "@playwright/test";
import { ORG_ADMIN, seedPassword, signedIn } from "../auth/support";
import * as after from "./deciding";
import { letter } from "./mailbox";
import { Person, whereEverybodyWas } from "./person";
import { APP, INTERVIEW, made, PORTAL, sentence } from "./run";
import { best, heading, RECRUITER, zone } from "./story";

test.afterEach(async () => {
  const info = test.info();
  if (info.status !== info.expectedStatus) await whereEverybodyWas();
});
const from = Number(process.env.DEV_FROM ?? 1);
const to = Number(process.env.DEV_TO ?? 99);
let n = 0;
const step = async (name: string, work: () => Promise<unknown>) => {
  n += 1;
  if (n >= from && n <= to) await test.step(`${n} ${name}`, work);
};
void letter;
void INTERVIEW;
test("dev: after the interview", async ({ browser }) => {
  const quiet = (p: Person) =>
    p
      .expects(/GET \/api\/v1\/auth\/session 401/, "x")
      .expects(/POST \/api\/v1\/auth\/login 401/, "x")
      .expects(/session 401/, "x");
  const recruiter = quiet(await Person.at(browser, "recruiter", { baseURL: APP, ...zone }));
  await signedIn(recruiter.page, RECRUITER.email, seedPassword());
  const candidate = quiet(await Person.at(browser, "candidate", { baseURL: PORTAL, ...zone }));
  await candidate.page.goto("/login");
  await candidate.page.getByLabel(/Email/).fill(best.email);
  await candidate.page
    .getByLabel("Password", { exact: true })
    .fill(`candidate passphrase ${made.mark}`);
  await candidate.page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(heading(candidate.page)).toBeVisible();
  await candidate.picture("portal");
  await step("evaluated", () => after.evaluated(recruiter));
  if (from > 1) await after.openEvaluation(recruiter);
  await step("replay", () =>
    after.replay(
      recruiter,
      [1, 2, 3].map((i) => sentence(`answer-${i}`).text),
    ),
  );
  await step("code", () => after.codeResults(recruiter));
  await step("proctored", () => after.proctored(recruiter));
  await step("blind", () => after.scoreBlind(browser));
  await step("rescore", () => after.rescore(recruiter));
  await step("decide", () => after.decide(recruiter));
  await step("feedback", () => after.feedback(recruiter, candidate));
  await step("forget", () => after.forget(candidate, recruiter));
  const admin = quiet(await Person.at(browser, "admin", { baseURL: APP, ...zone }));
  await signedIn(admin.page, ORG_ADMIN, seedPassword());
  await step("audited", () => after.audited(admin));
});
