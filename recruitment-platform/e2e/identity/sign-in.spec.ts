import {
  askedAt,
  askedBy,
  connect,
  disableAtProvider,
  heldAnswer,
  ISSUER,
  KEYCLOAK,
  newPerson,
  PROTOCOLS,
  REALM,
  setClock,
  signInAtKeycloak,
  withClient,
  withOtherApplication,
  withOtherProvider,
  withRealm,
} from "./keycloak";
import {
  ADMINS,
  chooseSingleSignOn,
  expect,
  expectRefused,
  RECRUITERS,
  sessionOf,
  setting,
  signOut,
  startedAt,
  test,
} from "./support";

/** What single sign-on must do by either protocol, against a real Keycloak (ADR-0135). */

for (const { protocol, title } of PROTOCOLS) {
  test.describe(title, () => {
    test.beforeEach(async ({ admin }) => {
      await connect(admin, protocol);
    });

    test("someone new signs in, gets an account, signs out, and comes back to the same one", async ({
      page,
      admin,
    }) => {
      const person = await newPerson();
      await chooseSingleSignOn(page, person.email, "/interviews?status=scheduled");
      await signInAtKeycloak(page, person);
      await expect(page).toHaveURL("/interviews?status=scheduled");
      const first = await sessionOf(page);
      expect(first).toMatchObject({
        user: { email: person.email },
        roles: ["recruiter"],
        sign_in: { password: false, sso: true },
      });
      expect(first?.user.name).toMatch(/^Test Person /);
      const made = (await admin.get("/audit-logs?action=user.provisioned&limit=1")).items[0];
      expect(made.details).toMatchObject({ via: "sso", email: person.email });

      await signOut(page);
      expect(await sessionOf(page)).toBeNull();
      await page.goto("/interviews");
      await expect(page).toHaveURL(/\/login\?next=%2Finterviews$/);

      // Signing out of Hirevion leaves their organisation's own sign-in alone, so it needn't ask
      // for the password again.
      await chooseSingleSignOn(page, person.email);
      await expect(page).toHaveURL("/interviews");
      expect((await sessionOf(page))?.user.id).toBe(first?.user.id);
    });

    test("groups give a new account its roles: the admins', and the default for the rest", async ({
      browser,
      admin,
    }) => {
      for (const { groups, roles } of [
        { groups: [ADMINS, RECRUITERS], roles: ["org_admin"] },
        { groups: [], roles: ["recruiter"] },
      ]) {
        const person = await newPerson({ groups });
        const page = await browser.newPage();
        await chooseSingleSignOn(page, person.email);
        await signInAtKeycloak(page, person);
        // An admin's second step is their provider's business, so Hirevion asks for no code.
        await expect(page).toHaveURL("/interviews");
        expect((await sessionOf(page))?.roles).toEqual(roles);
        expect((await admin.account(person.email))?.roles).toEqual(roles);
        await page.close();
      }
    });

    test("an admin confirms a sensitive change by signing in at the provider again", async ({
      page,
    }) => {
      const person = await newPerson({ groups: [ADMINS] });
      await chooseSingleSignOn(page, person.email, "/recruiters");
      await signInAtKeycloak(page, person);
      await expect(page).toHaveURL("/recruiters");

      const invite = async () => {
        const sheet = page.getByRole("dialog", { name: "Invite a recruiter" });
        // Back from the provider, the page opens the form again by itself.
        if (!page.url().includes("invite=1")) {
          await page.getByRole("button", { name: "Invite recruiter" }).click();
        }
        await sheet.getByLabel("Name", { exact: true }).fill("Invited Person");
        await sheet.getByLabel("Work email").fill(`invited-by-${person.email}`);
        await sheet.getByRole("button", { name: "Send invitation" }).click();
        return sheet;
      };
      await invite();
      await page.getByRole("button", { name: "Confirm with single sign-on" }).click();
      // They are still signed in there, and are asked all the same.
      await page.getByLabel("Password", { exact: true }).fill(person.password);
      await page.getByRole("button", { name: /sign in/i }).click();
      await expect(page).toHaveURL("/recruiters?invite=1");
      await expect(await invite()).toBeHidden();
    });

    test("with automatic accounts off, only people who have one get in", async ({
      browser,
      admin,
    }) => {
      const known = await newPerson();
      const unknown = await newPerson();
      const before = await browser.newPage();
      await chooseSingleSignOn(before, known.email);
      await signInAtKeycloak(before, known);
      await expect(before).toHaveURL("/interviews");
      await before.close();

      await connect(admin, protocol, { jit_enabled: false });
      const page = await browser.newPage();
      await chooseSingleSignOn(page, unknown.email);
      await signInAtKeycloak(page, unknown);
      await expectRefused(page, admin, "no-account", "no account, and provisioning is off");
      expect(await admin.account(unknown.email)).toBeNull();
      await page.close();

      const again = await browser.newPage();
      await chooseSingleSignOn(again, known.email);
      await signInAtKeycloak(again, known);
      await expect(again).toHaveURL("/interviews");
      await again.close();
    });

    test("an address outside the organisation's domains gets no account", async ({
      page,
      admin,
    }) => {
      const outsider = await newPerson({ email: "e2e-outsider@somewhere-else.example.test" });
      // The provider signs in whoever it knows, whatever address the sign-in started with.
      const started = await startedAt(page, "anyone@acme-sso.example.test");
      started.searchParams.delete("login_hint");
      await page.goto(started.href);
      await signInAtKeycloak(page, outsider);
      await expectRefused(
        page,
        admin,
        "domain",
        "the email's domain isn't verified by this organisation",
      );
    });

    test("another organisation's account stays out of reach", async ({ page, admin }) => {
      const elsewhere = await newPerson({ email: setting("HV_IDENTITY_ELSEWHERE") });
      await chooseSingleSignOn(page, elsewhere.email);
      await signInAtKeycloak(page, elsewhere);
      await expectRefused(page, admin, "no-account", "the email belongs to another organisation");
    });

    test("someone disabled at the provider never gets back to us", async ({ page, admin }) => {
      const person = await newPerson();
      await disableAtProvider(person);
      await chooseSingleSignOn(page, person.email);
      await signInAtKeycloak(page, person);
      await expect(page.getByText(/account is disabled/i)).toBeVisible();
      await expect(page).toHaveURL((url) => url.href.startsWith(KEYCLOAK));
      expect(await admin.account(person.email)).toBeNull();
    });

    test("someone deactivated in Hirevion is signed out at once and can't come back", async ({
      page,
      admin,
    }) => {
      const person = await newPerson();
      await chooseSingleSignOn(page, person.email);
      await signInAtKeycloak(page, person);
      await expect(page).toHaveURL("/interviews");
      const account = await admin.account(person.email);
      await admin.send("POST", `/users/${account?.id}/disable`);
      expect(await sessionOf(page)).toBeNull();

      await chooseSingleSignOn(page, person.email);
      await expectRefused(page, admin, "disabled", "the account is deactivated");
      await admin.send("POST", `/users/${account?.id}/enable`);
      await chooseSingleSignOn(page, person.email);
      await expect(page).toHaveURL("/interviews");
    });

    test("saying no at the provider is a cancelled sign-in", async ({ page, admin }) => {
      await withClient(protocol, { consentRequired: true }, async () => {
        const person = await newPerson();
        await chooseSingleSignOn(page, person.email);
        await signInAtKeycloak(page, person);
        await page.getByRole("button", { name: "No", exact: true }).click();
        await expectRefused(page, admin, "cancelled");
      });
    });

    test("an answer given to another application isn't taken for ours", async ({ page, admin }) => {
      const other = "https://another-application.example.test";
      await withOtherApplication(protocol, other, async () => {
        const person = await newPerson();
        await page.goto(askedBy(await startedAt(page, person.email), other));
        await signInAtKeycloak(page, person);
        await expectRefused(
          page,
          admin,
          "failed",
          protocol === "saml"
            ? "the assertion's audience is another service"
            : "The provider refused the code: 400 (invalid_grant)",
        );
        expect(await admin.account(person.email)).toBeNull();
      });
    });

    test("an answer from another organisation's provider isn't taken for ours", async ({
      page,
      admin,
    }) => {
      await withOtherProvider("another-organisation", async (issuer) => {
        const person = await newPerson({ realm: "another-organisation" });
        const started = await startedAt(page, person.email);
        await page.goto(askedAt(started, `${KEYCLOAK}/realms/${REALM}`, issuer));
        await signInAtKeycloak(page, person);
        await expectRefused(
          page,
          admin,
          "failed",
          protocol === "saml"
            ? "the signature isn't valid for the provider's certificates"
            : "the answer came from another provider",
        );
      });
    });

    test("a provider that goes by another name than the one trusted is refused", async ({
      page,
      admin,
    }) => {
      // The same server and keys, under another address: `issuer` is what we trust, exactly.
      const renamed = KEYCLOAK.replace("127.0.0.1", "localhost");
      await withRealm({ attributes: { frontendUrl: renamed } }, async () => {
        const person = await newPerson();
        const started = await startedAt(page, person.email);
        await page.goto(askedAt(started, KEYCLOAK, renamed));
        const answer = await heldAnswer(page, person);
        // OpenID Connect names the issuer twice: next to the code, and inside the signed token.
        await answer.deliver(page, protocol === "oidc" ? { iss: ISSUER } : {});
        await expectRefused(
          page,
          admin,
          "failed",
          protocol === "saml"
            ? "the answer's issuer is another provider"
            : "The ID token was refused: InvalidIssuerError",
        );
      });
    });

    test("an answer works only in the browser that asked for it", async ({ browser, admin }) => {
      const person = await newPerson();
      const asking = await browser.newPage();
      await chooseSingleSignOn(asking, person.email);
      const answer = await heldAnswer(asking, person);
      // Someone who sends a victim their own answer mustn't sign the victim into their account.
      const victim = await browser.newPage();
      await answer.deliver(victim);
      await expectRefused(victim, admin, "failed", "the sign-in was started in another browser");
      // And it is used up: it doesn't work where it was asked for either.
      await answer.deliver(asking);
      await expectRefused(asking, admin, "expired");
      await victim.close();
      await asking.close();
    });

    test("an answer that comes after the sign-in ran out is refused", async ({ page, admin }) => {
      const person = await newPerson();
      const began = Date.now();
      await chooseSingleSignOn(page, person.email);
      const answer = await heldAnswer(page, person);
      // The suite's API gives a sign-in a minute (HV_SSO_FLOW_MINUTES).
      await page.waitForTimeout(Math.max(0, began + 63_000 - Date.now()));
      await answer.deliver(page);
      await expectRefused(page, admin, "expired");
      expect(await admin.account(person.email)).toBeNull();
    });

    test.describe("with the provider's clock", () => {
      test.afterEach(() => setClock(0));

      for (const seconds of [45, -45]) {
        test(`${seconds} seconds out, people still get in`, async ({ page }) => {
          await setClock(seconds);
          const person = await newPerson();
          await chooseSingleSignOn(page, person.email);
          await signInAtKeycloak(page, person);
          await expect(page).toHaveURL("/interviews");
        });
      }

      for (const { seconds, oidc, saml } of [
        {
          seconds: 600,
          oidc: "The ID token was refused: ImmatureSignatureError",
          saml: "the assertion is not yet valid",
        },
        {
          seconds: -600,
          oidc: "The ID token was refused: ExpiredSignatureError",
          saml: "the assertion has expired",
        },
      ]) {
        test(`${seconds} seconds out, its answers are refused`, async ({ page, admin }) => {
          await setClock(seconds);
          const person = await newPerson();
          await chooseSingleSignOn(page, person.email);
          await signInAtKeycloak(page, person);
          await expectRefused(page, admin, "failed", protocol === "saml" ? saml : oidc);
          expect(await admin.account(person.email)).toBeNull();
        });
      }
    });
  });
}
