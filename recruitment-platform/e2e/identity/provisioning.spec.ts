import type { Page } from "@playwright/test";
import {
  change,
  connectBoth,
  dismiss,
  type Employee,
  type Groups,
  hire,
  join,
  leave,
  newEmail,
  signInAtAuthentik,
} from "./authentik";
import { type Admin, chooseSingleSignOn, expect, type Person, sessionOf, test } from "./support";

/**
 * An employee's whole life at a real identity server that pushes every change to our SCIM service
 * (ADR-0135): given access, moved, renamed, away, gone and hired again. Each step is made there,
 * and only looked at here.
 */

let groups: Groups;

test.beforeAll(async ({ admin }, info) => {
  test.setTimeout(600_000);
  const callback = `${info.project.use.baseURL}/api/v1/auth/sso/callback`;
  groups = await connectBoth(admin, callback);
});

/** The pushes arrive on their own; a minute is far more than they take. */
const soon = { timeout: 60_000, intervals: [500] };

async function signsIn(page: Page, person: Person): Promise<void> {
  await chooseSingleSignOn(page, person.email);
  await signInAtAuthentik(page, person);
  await expect(page).toHaveURL("/interviews");
}

async function arrives(admin: Admin, email: string) {
  await expect.poll(async () => (await admin.account(email))?.status, soon).toBe("invited");
  const account = await admin.account(email);
  if (!account) throw new Error("unreachable");
  return account;
}

async function hired(admin: Admin, name: string): Promise<{ person: Employee; id: string }> {
  const person = await hire({ email: newEmail(name), name: "Asha Verma" }, [groups.staff]);
  return { person, id: (await arrives(admin, person.email)).id };
}

test("someone given access has an account before they first sign in, and signs in to it", async ({
  page,
  admin,
}) => {
  const { person, id } = await hired(admin, "joiner");
  expect(await admin.account(person.email)).toMatchObject({
    name: "Asha Verma",
    roles: ["recruiter"],
  });
  await signsIn(page, person);
  expect((await sessionOf(page))?.user).toEqual({ id, name: "Asha Verma", email: person.email });
  expect((await admin.account(person.email))?.status).toBe("active");
});

test("someone without access there has no account and no way in here", async ({ page, admin }) => {
  const person = await hire({ email: newEmail("outsider"), name: "No Access" }, []);
  // A later push has arrived, so this one would have too.
  await hired(admin, "someone-else");
  expect(await admin.account(person.email)).toBeNull();
  await chooseSingleSignOn(page, person.email);
  await signInAtAuthentik(page, person);
  await expect(page.getByText(/permission denied|request has been denied/i).first()).toBeVisible();
  expect(await admin.account(person.email)).toBeNull();
});

test("moving into and out of the admins' group changes the role, also while signed in", async ({
  page,
  admin,
}) => {
  const { person } = await hired(admin, "mover");
  await signsIn(page, person);
  expect((await sessionOf(page))?.roles).toEqual(["recruiter"]);

  await join(groups.admins, person);
  await expect.poll(async () => (await sessionOf(page))?.roles, soon).toEqual(["org_admin"]);
  await page.goto("/recruiters");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Recruiters");

  await leave(groups.admins, person);
  await expect.poll(async () => (await sessionOf(page))?.roles, soon).toEqual(["recruiter"]);
});

test("a new name and address arrive, and it stays the same account", async ({ page, admin }) => {
  const { person, id } = await hired(admin, "married");
  await signsIn(page, person);
  const email = newEmail("renamed");
  await change(person, { name: "Asha Verma-Rao", email });
  await expect.poll(async () => (await admin.account(email))?.name, soon).toBe("Asha Verma-Rao");
  expect(await admin.account(person.email)).toBeNull();

  await page.context().clearCookies();
  await signsIn(page, { ...person, email });
  expect((await sessionOf(page))?.user).toEqual({ id, name: "Asha Verma-Rao", email });
});

test("someone deactivated there is signed out here at once, and comes back when they do", async ({
  page,
  admin,
}) => {
  const { person, id } = await hired(admin, "leaver");
  await signsIn(page, person);
  await change(person, { is_active: false });
  await expect.poll(() => sessionOf(page), soon).toBeNull();
  expect((await admin.account(person.email))?.status).toBe("disabled");
  await page.goto("/interviews");
  await expect(page).toHaveURL(/\/login\?next=%2Finterviews$/);

  await change(person, { is_active: true });
  await expect.poll(async () => (await admin.account(person.email))?.status, soon).toBe("active");
  await page.context().clearCookies();
  await signsIn(page, person);
  expect((await sessionOf(page))?.user.id).toBe(id);
});

test("someone deleted there loses access and nothing else, and can be hired again", async ({
  page,
  admin,
}) => {
  const { person, id } = await hired(admin, "deleted");
  await signsIn(page, person);
  await dismiss(person);
  await expect.poll(() => sessionOf(page), soon).toBeNull();
  // Their work stays under their name.
  expect(await admin.account(person.email)).toMatchObject({ id, status: "disabled" });

  // Hired again: a new account there, with the address they had.
  const again = await hire({ email: person.email, name: "Asha Verma" }, [groups.staff]);
  expect((await arrives(admin, again.email)).id).toBe(id);
  await page.context().clearCookies();
  await signsIn(page, again);
  expect((await sessionOf(page))?.user.id).toBe(id);
});

test("once the token is taken away, nothing that happens there changes anything here", async ({
  admin,
}) => {
  const { person } = await hired(admin, "after-the-end");
  await admin.send("DELETE", "/organization/scim/token");
  await change(person, { name: "Too Late" });
  await new Promise((resolve) => setTimeout(resolve, 15_000));
  expect((await admin.account(person.email))?.name).toBe("Asha Verma");
});
