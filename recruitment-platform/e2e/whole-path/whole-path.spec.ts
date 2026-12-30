import { test } from "@playwright/test";
import * as after from "./deciding";
import * as interview from "./interview";
import { Person, whereEverybodyWas } from "./person";
import * as before from "./recruiting";
import { APP } from "./run";
import { zone } from "./story";

/**
 * The whole path once, as people walk it (audit Q45): an admin adds a recruiter; the recruiter
 * makes a job, ranks resumes, shortlists and offers times; the candidate books, takes the
 * interview aloud, writes code, loses the connection, asks for help and finishes; a second person
 * scores without seeing the AI's scores; a person decides; the candidate reads their report and
 * has their data deleted; and the audit log shows it all. Everything is real but the AI and the
 * speech vendors (`hv whole-path`). Each step asserts what that person sees.
 */

test.afterEach(async () => {
  const info = test.info();
  if (info.status !== info.expectedStatus) await whereEverybodyWas();
});

test("the whole path", async ({ browser }) => {
  const admin = await Person.at(browser, "admin", { baseURL: APP, ...zone });
  await test.step("an admin allows browser interviews and adds a recruiter", () =>
    before.addRecruiter(admin));
  const recruiter = await test.step("the recruiter chooses a password and signs in", () =>
    before.joins(browser));
  await test.step("the recruiter makes a job from its description", () =>
    before.makeJob(recruiter));
  await test.step("the recruiter uploads resumes and sees the ranking", () =>
    before.rank(recruiter));
  await test.step("the recruiter shortlists, with a reason", () => before.shortlist(recruiter));
  await test.step("the recruiter offers times for the interview", () =>
    before.offerTimes(recruiter));
  const candidate = await test.step("the candidate opens the link and chooses a password", () =>
    interview.opensLink(browser));
  await test.step("the candidate chooses a time", () => interview.book(candidate));
  await test.step("the candidate signs in to the interview and agrees, purpose by purpose", () =>
    interview.agree(candidate));
  await test.step("the candidate's computer is checked", () => interview.check(candidate));
  const stage = await test.step("the interview starts, and the candidate answers aloud", () =>
    interview.begin(candidate));
  await test.step("the connection drops for a moment and comes back", () =>
    interview.drop(candidate, stage));
  await test.step("the candidate asks a person for help, and the recruiter answers", () =>
    interview.help(candidate, stage, recruiter));
  await test.step("the candidate answers until the coding question", () =>
    interview.talk(candidate, stage));
  await test.step("the candidate writes code, runs the examples and submits it", () =>
    interview.writeCode(candidate, stage));
  await test.step("the interview goes on, and ends", () => interview.finish(candidate, stage));
  await test.step("the evaluation is there, and a colleague is asked to score", () =>
    after.evaluated(recruiter));
  await test.step("the recording plays, beside what was said", () =>
    after.replay(recruiter, stage.said));
  await test.step("the code was run on its tests, and passes them", () =>
    after.codeResults(recruiter));
  await test.step("the recruiter looks at what was noticed, and says what it was", () =>
    after.proctored(recruiter));
  await test.step("a second person scores without seeing the AI's scores", () =>
    after.scoreBlind(browser));
  await test.step("the recruiter changes a score, with a reason", () => after.rescore(recruiter));
  await test.step("the recruiter selects the candidate, who is told by email", () =>
    after.decide(recruiter));
  await test.step("the recruiter shares feedback", () => after.feedback(recruiter));
  await test.step("the candidate reads it, and keeps it as a PDF", () =>
    after.readsReport(candidate));
  await test.step("the candidate asks for their data to be deleted", () =>
    after.asksToBeForgotten(candidate, recruiter));
  await test.step("the admin deletes it, and nobody finds them any more", () =>
    after.forget(admin, candidate, recruiter));
  await test.step("the audit log shows all of it, unbroken", () => after.audited(admin));
  for (const person of [admin, recruiter, candidate]) await person.leaves();
});
