import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { FlowState } from "../../src/flow/flow";
import { type Answer, answerWith, profile, withNative } from "./native";

/** WCAG 2.2, levels A and AA (PRD §94). No rule is switched off. */
const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function violations(page: Page): Promise<string[]> {
  const results = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  return results.violations.map(
    (found) =>
      `${found.id} (${found.nodes.length}×): ${found.help}: ${found.nodes
        .slice(0, 3)
        .map((node) => node.target.join(" "))
        .join(" | ")}`,
  );
}

const sideways = (page: Page) =>
  page.evaluate(() => {
    const { scrollWidth, clientWidth } = document.documentElement;
    return scrollWidth > clientWidth + 1 ? `scrolls to ${scrollWidth} of ${clientWidth}` : "fits";
  });

/** The screen in both of Windows' themes, in the smallest window, and at 200 % of it. */
async function inEveryLook(page: Page, where = ""): Promise<void> {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await expect(page.locator("html")).toHaveAttribute("data-theme", colorScheme);
    expect.soft(await violations(page), `${where} ${colorScheme}`).toEqual([]);
  }
  for (const [width, height] of [
    [800, 600],
    [640, 400],
  ] as const) {
    await page.setViewportSize({ width, height });
    expect.soft(await sideways(page), `${where} ${width} px`).toBe("fits");
    expect.soft(await violations(page), `${where} ${width} px`).toEqual([]);
  }
  await page.setViewportSize({ width: 1280, height: 800 });
}

const heading = (page: Page) => page.getByRole("heading", { level: 1 });

async function signIn(page: Page): Promise<void> {
  await page.getByLabel("Email").fill("meera@example.test");
  await page.getByLabel("Password", { exact: true }).fill("a made-up password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

async function report(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Help", exact: true }).click();
  await page.getByRole("button", { name: "Report a problem" }).click();
  await expect(page.getByRole("log", { name: "The app's log" })).toContainText("screen-1 stopped");
  // The button that was pressed is gone: the keyboard stays in the window all the same.
  await expect(page.locator('[role="dialog"]:focus, [role="dialog"] :focus')).toHaveCount(1);
}

interface Case {
  name: string;
  native?: Record<string, Answer>;
  /** What is on the page in this state and in no other. */
  shows: RegExp;
  /** What leads to the state, from the app's start. */
  open?: (page: Page) => Promise<void>;
}

/** Each screen of the app with its states. A screen added to the flow and not here doesn't
 * compile; the interview's own states are the gallery's, below. */
const SCREENS: Record<FlowState["screen"], Case[]> = {
  launch: [
    {
      name: "checking",
      shows: /Checking for the latest version/,
      native: { release_check: "wait" },
    },
    { name: "offline", shows: /No connection/, native: { release_check: { error: "network" } } },
  ],
  "update-required": [
    {
      name: "outdated",
      shows: /Update required/,
      native: {
        release_check: {
          ok: {
            status: "update-required",
            minimum_version: "0.2.0",
            download_url: "https://candidate.example.test/download",
          },
        },
      },
    },
  ],
  "sign-in": [
    { name: "empty", shows: /Sign in to your interview/ },
    { name: "the app's log to copy", shows: /put it in your email/, open: report },
    {
      name: "refused",
      shows: /password/,
      native: { sign_in: { error: "invalid-credentials" } },
      open: async (page) => {
        await signIn(page);
        await expect(page.getByRole("alert").first()).toBeVisible();
      },
    },
  ],
  code: [
    {
      name: "asked",
      shows: /Check your email/,
      native: {
        sign_in: {
          ok: { status: "code_required", challenge_id: "x", sent_to: "m***@example.test" },
        },
      },
      open: signIn,
    },
    {
      name: "wrong",
      shows: /code/,
      native: {
        sign_in: {
          ok: { status: "code_required", challenge_id: "x", sent_to: "m***@example.test" },
        },
        verify_code: { error: "otp-invalid", extra: { attempts_left: 3 } },
      },
      open: async (page) => {
        await signIn(page);
        await page.getByRole("textbox").first().fill("000000");
        await page.getByRole("button", { name: "Verify" }).click();
        await expect(page.getByRole("alert").first()).toBeVisible();
      },
    },
  ],
  interviews: [
    { name: "one open", shows: /assigned to you/, open: signIn },
    {
      name: "a technical problem to report",
      shows: /This is what will be sent/,
      open: async (page) => {
        await signIn(page);
        await expect(heading(page)).toBeVisible();
        await report(page);
        await expect(page.getByRole("button", { name: "Send the report" })).toBeDisabled();
      },
    },
    {
      name: "a technical problem reported",
      shows: /IV-0042-1/,
      open: async (page) => {
        await signIn(page);
        await expect(heading(page)).toBeVisible();
        await report(page);
        await page.getByRole("checkbox").check();
        await page.getByRole("button", { name: "Send the report" }).click();
        await expect(page.getByText("IV-0042-1")).toBeVisible();
      },
    },
    {
      name: "none",
      shows: /No interviews right now/,
      native: { sign_in: { ok: { status: "ok", ...profile([]) } } },
      open: signIn,
    },
    {
      name: "one of each kind",
      shows: /In progress on another device/,
      native: {
        sign_in: {
          ok: {
            status: "ok",
            ...profile([
              {},
              { id: "i-2", attempt: "not_open", third_eye: "required" },
              {
                id: "i-3",
                attempt: "reconnect",
                reconnect_until: new Date(Date.now() + 90_000).toISOString(),
              },
              { id: "i-4", attempt: "elsewhere" },
              { id: "i-5", choose_time_at: "https://candidate.example.test/interviews/i-5/times" },
            ]),
          },
        },
      },
      open: signIn,
    },
  ],
  prepare: [
    {
      name: "loading",
      shows: /Loading your interview/,
      native: { "interview_request:briefing": "wait" },
      open: startPreparing,
    },
    {
      name: "failed",
      shows: /connection|reach/i,
      native: { "interview_request:briefing": { error: "network" } },
      open: startPreparing,
    },
    { name: "ready", shows: /Terms and Conditions/, open: startPreparing },
  ],
  reconnect: [
    {
      name: "waiting",
      shows: /Rejoin your interview/,
      native: {
        sign_in: {
          ok: {
            status: "ok",
            ...profile([
              {
                attempt: "reconnect",
                reconnect_until: new Date(Date.now() + 110_000).toISOString(),
              },
            ]),
          },
        },
      },
      open: async (page) => {
        await signIn(page);
        await page
          .getByRole("button", { name: /rejoin/i })
          .first()
          .click();
      },
    },
  ],
  interview: [],
  completed: [
    {
      name: "thanks",
      shows: /Backend Engineer/,
      open: async (page) => {
        // A new document: the app reads which page it shows once.
        await page.goto("about:blank");
        await page.goto("/#/gallery?state=completed");
      },
    },
  ],
};

async function startPreparing(page: Page): Promise<void> {
  await signIn(page);
  await page.getByRole("button", { name: "Get ready" }).first().click();
}

for (const [screen, cases] of Object.entries(SCREENS)) {
  for (const { name, native, open, shows } of cases) {
    test(`${screen}: ${name}`, async ({ page }) => {
      await withNative(page, native);
      await page.goto("/");
      await open?.(page);
      const window = page.getByRole("dialog");
      if (await window.count()) {
        // An open window hides the page behind it, so its own title says where somebody is.
        await expect(window).toHaveAccessibleName(/\w/);
      } else if (name !== "checking" && name !== "loading") {
        await expect(heading(page)).toHaveCount(1);
      }
      await expect(page.locator("body")).toContainText(shows);
      await inEveryLook(page);
    });
  }
}

test("the interview, in every state of the gallery", async ({ page }) => {
  test.setTimeout(600_000);
  await page.goto("/#/gallery?state=list");
  await expect(page.getByRole("link").first()).toBeVisible({ timeout: 30_000 });
  const looks = await page.getByRole("link").allTextContents();
  expect(looks.length).toBeGreaterThan(20);
  for (const look of looks) {
    await test.step(look, async () => {
      // A new document each time: the gallery reads its state once.
      await page.goto("about:blank");
      await page.goto(`/#/gallery?state=${look}`);
      // By its tag, not its role: an open dialog hides the page behind it from a screen reader.
      // The development server hands out the page's many files one by one: slow on a busy computer.
      await expect(page.locator("h1")).toHaveCount(1, { timeout: 30_000 });
      await inEveryLook(page, look);
    });
  }
  console.log(`${looks.length} states of the interview`);
});

test("every step of the page before the interview", async ({ page }) => {
  test.setTimeout(400_000);
  await withNative(page);
  await page.goto("/");
  await startPreparing(page);
  const step = (name: string) => page.getByRole("heading", { level: 2, name });
  const press = (name: string) => page.getByRole("button", { name, exact: true }).click();

  await expect(step("Terms and Conditions")).toBeVisible();
  await inEveryLook(page, "terms");
  await press("Continue");
  await expect(page.getByRole("alert").first()).toBeVisible();
  await inEveryLook(page, "terms, not agreed to yet");
  for (const box of await page.getByRole("checkbox").all()) await box.click();
  await press("Continue");

  await expect(page.getByRole("button", { name: "Allow access" })).toBeVisible();
  await inEveryLook(page, "camera and microphone, before");
  await press("Allow access");
  await expect(page.getByRole("button", { name: "Continue", exact: true })).toBeEnabled();
  await inEveryLook(page, "camera and microphone");
  await press("Continue");

  await expect(page.getByRole("button", { name: "Yes, I heard it" })).toBeVisible({
    timeout: 60_000,
  });
  await inEveryLook(page, "system check");
  await press("Yes, I heard it");
  await expect(page.getByRole("heading", { name: /^Close these apps/ })).toBeVisible();
  await inEveryLook(page, "apps to close");
  await answerWith(page, "apps_to_close", { ok: { blocked: [], background: [], open: [] } });
  await press("Check again");

  await expect(step("Phone camera")).toBeVisible({ timeout: 20_000 });
  await inEveryLook(page, "phone");
});

// The keyboard

test("sign-in works with the keyboard alone", async ({ page }) => {
  await withNative(page);
  await page.goto("/");
  await page.getByLabel("Email").focus();
  await page.keyboard.type("meera@example.test");
  await page.keyboard.press("Tab");
  await page.keyboard.type("a made-up password");
  await page.keyboard.press("Enter");
  await expect(heading(page)).toContainText(/interview/i);
});

test("ending the interview is asked first, with the focus kept and given back", async ({
  page,
}) => {
  await page.goto("/#/gallery?state=listening");
  const end = page.getByRole("button", { name: /end/i }).first();
  await end.focus();
  await page.keyboard.press("Enter");
  const dialog = page.locator('[role="dialog"], [role="alertdialog"]');
  await expect(dialog).toBeVisible();
  for (let presses = 0; presses < 12; presses++) {
    await page.keyboard.press("Tab");
    expect(await dialog.evaluate((box) => box.contains(document.activeElement))).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(end).toBeFocused();
});

test("the code editor lets the keyboard out", async ({ page }) => {
  await page.goto("/#/gallery?state=coding");
  const code = page.getByRole("textbox").first();
  await code.focus();
  // Tab indents in a code editor, so Escape has to free it (WCAG 2.1.2).
  await page.keyboard.press("Escape");
  await page.keyboard.press("Tab");
  await expect(code).not.toBeFocused();
});

test("a new question and a dropped connection are said to a screen reader", async ({ page }) => {
  await page.goto("/#/gallery?state=reconnecting");
  const live = page.locator('[aria-live]:not([aria-live="off"]), [role="status"], [role="alert"]');
  await expect(live.filter({ hasText: /reconnect/i }).first()).toBeAttached({ timeout: 30_000 });
});
