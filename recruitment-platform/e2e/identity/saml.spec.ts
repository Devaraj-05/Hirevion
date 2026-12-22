import type { Page } from "@playwright/test";
import {
  addKey,
  connect,
  dropKeyInUse,
  heldAnswer,
  newPerson,
  replaceKeys,
  signInAtKeycloak,
  withClientAttributes,
} from "./keycloak";
import {
  type Admin,
  chooseSingleSignOn,
  expect,
  expectRefused,
  type Person,
  sessionOf,
  signOut,
  test,
} from "./support";

/** What only SAML has: signed answers posted by the browser, and certificates kept by us. */

test.beforeEach(async ({ admin }) => {
  await connect(admin, "saml");
});

const UNSIGNED_BY_THEM = "the signature isn't valid for the provider's certificates";

async function signsIn(page: Page): Promise<Person> {
  const person = await newPerson();
  await chooseSingleSignOn(page, person.email);
  await signInAtKeycloak(page, person);
  await expect(page).toHaveURL("/interviews");
  await signOut(page);
  await page.context().clearCookies();
  return person;
}

async function isRefused(page: Page, admin: Admin, why: string): Promise<void> {
  const person = await newPerson();
  await chooseSingleSignOn(page, person.email);
  await signInAtKeycloak(page, person);
  await expectRefused(page, admin, "failed", why);
  await page.context().clearCookies();
}

test("a new certificate announced first replaces the old one without a break", async ({
  page,
  admin,
}) => {
  await addKey({ inUse: false });
  await connect(admin, "saml"); // its metadata now has both
  await signsIn(page);
  await dropKeyInUse();
  await signsIn(page);
});

test("a certificate changed without notice stops sign-in until its metadata is saved", async ({
  page,
  admin,
}) => {
  await signsIn(page);
  await replaceKeys();
  await isRefused(page, admin, UNSIGNED_BY_THEM);
  await connect(admin, "saml");
  await signsIn(page);
});

test("an answer counts once, and never for another sign-in", async ({ browser, admin }) => {
  const person = await newPerson();
  const page = await browser.newPage();
  await chooseSingleSignOn(page, person.email);
  const answer = await heldAnswer(page, person);
  await answer.deliver(page);
  await expect(page).toHaveURL("/interviews");
  // The same form posted again: refused, and they stay signed in.
  await answer.deliver(page);
  expect(await sessionOf(page)).not.toBeNull();
  await page.close();

  // Someone who has seen the answer puts it into a sign-in of their own.
  const thief = await newPerson();
  const theirs = await browser.newPage();
  await chooseSingleSignOn(theirs, thief.email);
  const own = await heldAnswer(theirs, thief);
  await own.deliver(theirs, { SAMLResponse: answer.fields.get("SAMLResponse") });
  await expectRefused(theirs, admin, "failed", "the answer is to another request, or to none");
  await theirs.close();
});

test("an answer changed on its way is refused", async ({ page, admin }) => {
  const person = await newPerson();
  await chooseSingleSignOn(page, person.email);
  const answer = await heldAnswer(page, person);
  const xml = Buffer.from(answer.fields.get("SAMLResponse") ?? "", "base64").toString("utf8");
  expect(xml).toContain(person.email);
  const forged = xml.replaceAll(person.email, "org-admin@acme.example.test");
  await answer.deliver(page, { SAMLResponse: Buffer.from(forged).toString("base64") });
  await expectRefused(page, admin, "failed", UNSIGNED_BY_THEM);
});

test("the signature may be on the answer or on the assertion, but there must be one", async ({
  page,
  admin,
}) => {
  const signed = (server: boolean, assertion: boolean) => ({
    "saml.server.signature": String(server),
    "saml.assertion.signature": String(assertion),
  });
  await withClientAttributes("saml", signed(true, false), async () => void (await signsIn(page)));
  await withClientAttributes("saml", signed(false, true), async () => void (await signsIn(page)));
  await withClientAttributes("saml", signed(false, false), () =>
    isRefused(page, admin, "the answer isn't signed"),
  );
});
