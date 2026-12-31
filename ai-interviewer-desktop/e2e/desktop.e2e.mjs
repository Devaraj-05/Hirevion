// The candidate's way to the interview, in the real app: launch → version ok → sign in →
// interviews → the one page before the interview (Terms and Conditions, camera and
// microphone, system check, phone as a third eye; owner, 2026-11-16, C8-43) → start; then the interview's coding
// question (ADR-0033): code typed in the console is saved as a draft and submitted once, and
// nothing runs it; then a spoken question, with nowhere to type (ADR-0104). Run by `pnpm e2e`
// (e2e/run.mjs), which starts tauri-driver and passes the debug build in HV_E2E_APP. The app
// runs on its stub backend
// (HV_DESKTOP_STUB=1: any email, password "stub") with fake camera/microphone devices and
// canned native checks, so the test needs no API, no hardware and no operator.
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import { after, before, test } from "node:test";
import { startWithFakeMedia } from "./harness.mjs";

const SERVER = `http://127.0.0.1:${process.env.HV_E2E_PORT ?? 4444}`;
const application = process.env.HV_E2E_APP;
assert.ok(application, "HV_E2E_APP must name the debug build (run this through `pnpm e2e`)");

/** XPath for a button by its exact visible text. */
const button = (text) => `//button[normalize-space()="${text}"]`;

/** XPath for the page heading with exactly this text. */
const heading = (text) => `//h1[normalize-space()="${text}"]`;

/** The code area under the label with exactly this text. */
const field = (label) => `//label[normalize-space()="${label}"]/following-sibling::textarea`;

async function keepScreenshot(t, error, name) {
  // Keep a picture of where it stopped, one per test (CI uploads the folder).
  try {
    mkdirSync("e2e/output", { recursive: true });
    writeFileSync(`e2e/output/failure-${name}.png`, await session.screenshot());
  } catch {
    // The screenshot is a courtesy.
  }
  t.diagnostic(String(error));
}

let session;
/** The coding test goes on from where "launch → ready" stops; without it, it is skipped. */
let ready = false;

before(async () => {
  session = await startWithFakeMedia(SERVER, application);
});

after(async () => {
  await session?.end();
});

test("launch → ready", async (t) => {
  try {
    // Launch checks the version (the stub says "ok"), then asks for the sign-in.
    await session.waitFor(heading("Sign in to your interview"), 60_000);

    // Sign in. The stub accepts any email with the password "stub".
    await (await session.find("input[type=email]")).type("asha@example.test");
    await (await session.find("input[type=password]")).type("stub");
    await session.click("button[type=submit]");

    // Interviews: the first is open now.
    await session.waitFor(heading("Your interviews"));
    await session.click(button("Get ready"));

    // Everything before the interview is one page of steps, each opening after the last.
    const start = await session.waitFor(button("Start interview"));
    assert.equal(await start.property("disabled"), true, "Start waits for every step");

    // 1. The Terms come first (C8-43): the rules, then what is collected and why, each purpose
    // with an answer of its own and nothing ticked beforehand (audit Q128, ADR-0128).
    await session.waitFor(`//h3[normalize-space()="The rules"]`, 30_000);
    await session.waitFor(`//dl//dt[normalize-space()="Camera"]`);
    const boxes = await session.findAll("button[role=checkbox]");
    assert.ok(boxes.length > 1, "a checkbox for each purpose");
    for (const box of boxes) {
      assert.equal(await box.property("ariaChecked"), "false", "nothing is ticked beforehand");
    }
    // Without the parts the interview needs, it doesn't go on, and says so.
    await session.click(button("Continue"));
    await session.waitFor(
      `//*[@role="alert"][starts-with(normalize-space(), "The interview needs your agreement")]`,
    );
    for (const box of boxes) await box.click();
    await session.click(button("Continue"));

    // 2. Camera and microphone: allowed (fake devices), seen, then Continue.
    await (await session.waitFor(button("Allow access"), 20_000)).click();
    await session.waitFor(button("Continue"), 20_000);
    await session.click(button("Continue"));

    // 3. The system check starts by itself: the native checks (canned), then the camera and
    // microphone on the fake devices (the microphone listens for about three seconds), the
    // network, then it asks about the speaker.
    await session.waitFor(button("Yes, I heard it"), 60_000);
    // The camera, microphone, network and display show first; the other checks run unseen and
    // show only when they fail (owner, 2026-11-21), so a passing one never does.
    const results = await session.findAll("ul[aria-label='System check'] li");
    const shown = await Promise.all(results.map((row) => row.text()));
    const first = ["Camera", "Microphone", "Network", "Displays"];
    first.forEach((name, index) => {
      assert.ok(shown[index]?.trim().startsWith(name), `row ${index + 1} is ${shown[index]}`);
    });
    assert.ok(!shown.some((row) => row.trim().startsWith("Processor")), "a passing check shows");
    await session.click(button("Yes, I heard it"));

    // Then the running apps (C8-17, owner 2026-12-02): no way on while any app runs, and each one
    // is named with how to quit it (C8-42, owner 2026-12-18). The stub's candidate closes them
    // over the next looks, which the page takes by itself every few seconds.
    const appsTitle = "Close these apps to start your interview";
    await session.waitFor(`//h3[normalize-space()="${appsTitle}"]`, 30_000);
    const panel = `//section[.//h3[normalize-space()="${appsTitle}"]]`;
    // The windowless one (AnyDesk) is in the first two looks, under its own heading.
    await session.find(`${panel}//h4[normalize-space()="Running in the background"]`);
    await session.find(`${panel}//li[contains(normalize-space(), "AnyDesk")]`);
    assert.equal(
      (await session.findAll(`//*[contains(normalize-space(), "remote_access")]`)).length,
      0,
      "the policy's categories are never shown",
    );
    assert.equal(
      (await session.findAll(`${panel}//button`)).length,
      1,
      "only Check again: no Continue past open apps",
    );
    const phoneStep = `//h2[normalize-space()="Phone camera"]`;
    for (let look = 0; look < 4; look += 1) {
      if ((await session.findAll(phoneStep)).length > 0) break;
      const again = await session.findAll(button("Check again"));
      if (again.length > 0) await again[0].click();
      await new Promise((resolve) => setTimeout(resolve, 2_000));
    }

    // 4. The phone as a third eye (the stub's interview needs one): a QR code beside where to
    // put the phone; the stub phone scans it and its camera connects within a few reads.
    await session.waitFor("svg[role=img] path", 30_000);
    assert.ok(
      await session.find(`//h3[normalize-space()="Where to put your phone"]`),
      "where to put the phone is shown beside the code",
    );
    // C8-3: the phone's picture must show the candidate and the whole laptop (the stub's phone
    // "films" both), and the candidate confirms it before the step is done.
    await session.waitFor(`//p[starts-with(normalize-space(), "In the green zone")]`, 30_000);
    const placed = await session.find(button("Confirm placement"));
    assert.equal(await placed.property("disabled"), true, "confirming waits for the tick");
    const [confirm] = await session.findAll("button[role=checkbox]");
    await confirm.click();
    await session.click(button("Confirm placement"));

    // 5. The eye check (C8-16, owner 2026-12-02): five points one at a time, top-left,
    // top-right, bottom-right, bottom-left, then the centre (the stub's camera "looks" at each).
    await (await session.waitFor(button("Start the eye check"), 20_000)).click();
    for (let n = 1; n <= 5; n += 1) {
      const point = await session.waitFor(`//button[@aria-label="Point ${n}"]`, 20_000);
      await point.click();
    }

    // Every step done: Start opens.
    await session.waitFor(`//h2[normalize-space()="You're ready to start"]`, 20_000);
    assert.equal(await (await session.find(button("Start interview"))).property("disabled"), false);
    ready = true;
  } catch (error) {
    await keepScreenshot(t, error, "ready");
    throw error;
  }
});

test("a coding question is written and submitted; a spoken one has nowhere to type", async (t) => {
  if (!ready) {
    t.skip('needs "launch → ready" to reach the Start button');
    return;
  }
  try {
    // The stub's interview has no LiveKit room, so nobody speaks; everything else is as it is.
    await session.click(button("Start interview"));
    // The interview fills the window (C8-12): the bar names the interview and keeps the time and
    // End interview at the top right.
    await session.waitFor(button("End interview"), 60_000);
    await session.waitFor(`//h1[normalize-space()="Backend Engineer at Acme Careers (stub)"]`);
    assert.match(await (await session.find("header time")).text(), /^\d\d:\d\d$/);

    // End interview asks first; Continue keeps the interview going.
    await session.click(button("End interview"));
    await session.waitFor(`//h2[normalize-space()="End the interview?"]`);
    await session.click(button("Continue interview"));
    await session.waitFor(button("End interview"));

    // The cameras: the candidate's own and the phone set up before the start, with nothing written
    // over either picture (C8-43).
    await session.waitFor(`//figure[@data-kind="main"]`);
    await session.waitFor(`//figure[@data-kind="side"][@data-status="ok"]`, 15_000);
    assert.equal((await session.findAll(`//*[contains(text(), "Confidential")]`)).length, 0);

    // The coding question: the console opens on the starter code, under the question, with both
    // voices still below it (it is talked through as well).
    await session.waitFor(`//h2[normalize-space()="Question 1: code"]`);
    await session.waitFor(`//main[@data-layout="code"]`);
    assert.equal((await session.findAll(`//section[@aria-label="Conversation"]/div`)).length, 2);
    const code = await session.waitFor(field("Code"));
    assert.match(await code.property("value"), /def two_sum/);
    await code.type("    seen = {}\n");

    // While typing, the draft is saved every 30 s (the server keeps it if time runs out).
    await session.waitFor(`//p[starts-with(normalize-space(), "Saved at")]`, 45_000);

    // One Submit, confirmed; the interview moves on to a spoken question.
    await session.click(button("Submit code"));
    await session.click(button("Submit now"));
    await session.waitFor(`//h2[normalize-space()="Question 2"]`, 20_000);
    await session.waitFor(`//main[@data-layout="talk"]`);
    assert.equal((await session.findAll("textarea")).length, 0, "every answer is spoken");

    // The candidate ends it.
    await session.click(button("End interview"));
    await session.waitFor(`//h2[normalize-space()="End the interview?"]`);
    await session.click(`//*[@role="dialog"]//button[normalize-space()="End interview"]`);
    await session.waitFor(`//h1[starts-with(normalize-space(), "Thank you")]`, 30_000);
    // One attempt (C8-9): only a way out, never back into the interviews.
    assert.equal((await session.findAll(button("Close app"))).length, 1);
    assert.equal((await session.findAll(button("Your interviews"))).length, 0);
  } catch (error) {
    await keepScreenshot(t, error, "coding");
    throw error;
  }
});
