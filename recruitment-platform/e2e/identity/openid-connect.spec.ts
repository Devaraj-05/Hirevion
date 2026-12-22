import {
  connect,
  heldAnswer,
  newPerson,
  replaceKeys,
  signInAtKeycloak,
  withClient,
  withGroupsInUserInfo,
  withMapper,
  withRealm,
} from "./keycloak";
import {
  ADMINS,
  chooseSingleSignOn,
  expect,
  expectRefused,
  sessionOf,
  signOut,
  test,
} from "./support";

/** What only OpenID Connect has: codes, ID tokens, UserInfo and a published key set. */

test.beforeEach(async ({ admin }) => {
  await connect(admin, "oidc");
});

const REFUSED_CODE = "The provider refused the code: 400 (invalid_grant)";

test("the provider changes its signing key and nobody notices", async ({ browser }) => {
  for (const changes of [false, true]) {
    if (changes) await replaceKeys();
    const person = await newPerson();
    const page = await browser.newPage();
    await chooseSingleSignOn(page, person.email);
    await signInAtKeycloak(page, person);
    await expect(page).toHaveURL("/interviews");
    await page.close();
  }
});

test("an address the provider hasn't checked doesn't make an account", async ({ page, admin }) => {
  const person = await newPerson({ verified: false });
  await chooseSingleSignOn(page, person.email);
  await signInAtKeycloak(page, person);
  await expectRefused(page, admin, "failed", "the provider sent no verified email");
  expect(await admin.account(person.email)).toBeNull();
});

test("groups the provider keeps for its UserInfo endpoint still give roles", async ({ page }) => {
  await withGroupsInUserInfo(async () => {
    const person = await newPerson({ groups: [ADMINS] });
    await chooseSingleSignOn(page, person.email);
    await signInAtKeycloak(page, person);
    await expect(page).toHaveURL("/interviews");
    expect((await sessionOf(page))?.roles).toEqual(["org_admin"]);
  });
});

test("a code that waited too long is refused", async ({ page, admin }) => {
  await withRealm({ accessCodeLifespan: 1 }, async () => {
    const person = await newPerson();
    await chooseSingleSignOn(page, person.email);
    const answer = await heldAnswer(page, person);
    await page.waitForTimeout(3_000);
    await answer.deliver(page);
    await expectRefused(page, admin, "failed", REFUSED_CODE);
  });
});

test("an answer counts once, and its code can't be used in another sign-in", async ({
  browser,
  admin,
}) => {
  const person = await newPerson();
  const page = await browser.newPage();
  await chooseSingleSignOn(page, person.email);
  const answer = await heldAnswer(page, person);
  await answer.deliver(page);
  await expect(page).toHaveURL("/interviews");
  // The same answer again, as from the browser's history: refused, and they stay signed in.
  await answer.deliver(page);
  await expect(page).toHaveURL("/login?sso=expired");
  expect(await sessionOf(page)).not.toBeNull();
  await page.goto("/interviews");
  await signOut(page);
  await page.close();

  // Someone who has seen the code puts it into a sign-in of their own.
  const thief = await newPerson();
  const theirs = await browser.newPage();
  await chooseSingleSignOn(theirs, thief.email);
  const own = await heldAnswer(theirs, thief);
  await own.deliver(theirs, { code: answer.fields.get("code") });
  await expectRefused(theirs, admin, "failed", REFUSED_CODE);
  await theirs.close();
});

test("an answer must say which provider it is from", async ({ browser, admin }) => {
  for (const { iss, why } of [
    { iss: null, why: "the answer doesn't say which provider it is from" },
    { iss: "https://someone-else.example.test", why: "the answer came from another provider" },
  ]) {
    const person = await newPerson();
    const page = await browser.newPage();
    await chooseSingleSignOn(page, person.email);
    const answer = await heldAnswer(page, person);
    await answer.deliver(page, { iss });
    await expectRefused(page, admin, "failed", why);
    await page.close();
  }
});

test("a token for us and others is taken; one issued to someone else isn't", async ({
  browser,
  admin,
}) => {
  const idToken = { "id.token.claim": "true", "access.token.claim": "false" };
  const alsoFor = {
    name: "e2e-audience",
    protocol: "openid-connect",
    protocolMapper: "oidc-audience-mapper",
    config: { ...idToken, "included.custom.audience": "https://another.example.test" },
  };
  await withMapper("oidc", alsoFor, async () => {
    const person = await newPerson();
    const page = await browser.newPage();
    await chooseSingleSignOn(page, person.email);
    await signInAtKeycloak(page, person);
    await expect(page).toHaveURL("/interviews");
    await page.close();
  });
  const issuedTo = {
    name: "e2e-authorised-party",
    protocol: "openid-connect",
    protocolMapper: "oidc-hardcoded-claim-mapper",
    config: {
      ...idToken,
      "claim.name": "azp",
      "claim.value": "another-application",
      "jsonType.label": "String",
    },
  };
  await withMapper("oidc", issuedTo, async () => {
    const person = await newPerson();
    const page = await browser.newPage();
    await chooseSingleSignOn(page, person.email);
    await signInAtKeycloak(page, person);
    await expectRefused(page, admin, "failed", "The ID token was issued to another client");
    await page.close();
  });
});

test("a client secret changed at the provider stops sign-in until it is saved here", async ({
  browser,
  admin,
}) => {
  await withClient("oidc", { secret: "changed-at-the-provider" }, async () => {
    const person = await newPerson();
    const page = await browser.newPage();
    await chooseSingleSignOn(page, person.email);
    await signInAtKeycloak(page, person);
    await expectRefused(page, admin, "failed", /^The provider refused the code: 401 \(/);
    await connect(admin, "oidc");
    await chooseSingleSignOn(page, person.email);
    await expect(page).toHaveURL("/interviews");
    await page.close();
  });
});
