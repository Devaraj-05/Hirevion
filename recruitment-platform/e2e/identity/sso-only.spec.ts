import {
  formAlert,
  ORG_ADMIN,
  passSecondStep,
  RECRUITER,
  seedPassword,
  signIn,
} from "../auth/support";
import { connect, newPerson, PROTOCOLS, signInAtKeycloak, whileDown } from "./keycloak";
import { api, chooseSingleSignOn, expect, sessionOf, test } from "./support";

/** An organisation that signs in only through its provider, and what is left when that is down. */

for (const { protocol, title } of PROTOCOLS) {
  test(`${title} only: members lose their passwords, and an admin's opens the door when the provider is down`, async ({
    browser,
    admin,
  }) => {
    await connect(admin, protocol);
    await admin.send("PUT", "/organization/security", { mfa: "admins", sso_only: true });
    try {
      const member = await browser.newPage();
      await member.goto("/login");
      await signIn(member, RECRUITER, seedPassword());
      await expect(formAlert(member)).toHaveText(
        'Your organisation signs you in with single sign-on. Choose "Use single sign-on" and enter your work email.',
      );
      expect(await sessionOf(member)).toBeNull();

      const person = await newPerson();
      await chooseSingleSignOn(member, person.email);
      await signInAtKeycloak(member, person);
      await expect(member).toHaveURL("/interviews");
      expect((await sessionOf(member))?.sign_in).toMatchObject({ sso: true, sso_only: true });
      await member.close();

      await whileDown(async () => {
        // The provider answers nobody, so nobody can come in through it.
        const stuck = await browser.newPage();
        await stuck.goto("/login");
        await stuck.getByLabel("Email").fill(person.email);
        await stuck
          .getByRole("button", { name: "Use single sign-on" })
          .click({ noWaitAfter: true });

        // The emergency way in: the admin's own password and code still work.
        const inside = await browser.newPage();
        await inside.goto("/login");
        await signIn(inside, ORG_ADMIN, seedPassword());
        await passSecondStep(inside, ORG_ADMIN);
        await expect(inside.getByRole("heading", { level: 1 })).toHaveText("Jobs");
        const confirmed = await api(inside, "POST", "/auth/step-up", {
          password: seedPassword(),
        });
        expect(confirmed.status).toBe(204);
        const opened = await api(inside, "PUT", "/organization/security", {
          mfa: "admins",
          sso_only: false,
        });
        expect(opened.status).toBe(200);
        await inside.close();

        // Which gives everyone else their passwords back.
        await stuck.close();
        const back = await browser.newPage();
        await back.goto("/login");
        await signIn(back, RECRUITER, seedPassword());
        await expect(back.getByRole("heading", { level: 1 })).toHaveText("Jobs");
        await back.close();
      });
    } finally {
      await admin.send("PUT", "/organization/security", { mfa: "admins", sso_only: false });
    }
  });
}
