import { randomUUID } from "node:crypto";
import { expect, type Page } from "@playwright/test";
import { ADMINS, type Admin, DOMAIN, type Person, setting } from "./support";

/**
 * authentik, through its API: an identity server that really pushes. It has an application with
 * both halves, as Entra ID and Okta have: people sign in with OpenID Connect, and SCIM keeps their
 * accounts up to date here from the moment something changes there.
 */

const AUTHENTIK = setting("HV_IDENTITY_AUTHENTIK_URL");
/** Its members are the people who may use Hirevion. */
export const STAFF = "Hirevion staff";
const APPLICATION = "hirevion";

// authentik's own representations.
// biome-ignore lint/suspicious/noExplicitAny: each caller names what it reads.
type Representation = any;

async function call(method: string, path: string, body?: unknown): Promise<Representation> {
  const response = await fetch(`${AUTHENTIK}/api/v3${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${setting("HV_IDENTITY_AUTHENTIK_TOKEN")}`,
      "Content-Type": "application/json",
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  const text = await response.text();
  if (!response.ok) throw new Error(`authentik: ${method} ${path}: ${response.status} ${text}`);
  return text ? JSON.parse(text) : null;
}

/** The one object a list has with this value. */
async function only(path: string): Promise<Representation> {
  const { results } = await call("GET", path);
  if (results.length !== 1) throw new Error(`authentik: ${path} found ${results.length}`);
  return results[0];
}

const scimMapping = async (kind: string): Promise<string> =>
  (await only(`/propertymappings/provider/scim/?managed=goauthentik.io/providers/scim/${kind}`)).pk;

const scopeMapping = async (name: string): Promise<string> =>
  (
    await only(
      `/propertymappings/provider/scope/?managed=goauthentik.io/providers/oauth2/scope-${name}`,
    )
  ).pk;

/** Its own set-up runs on after it starts answering: waits for what an application needs. */
async function whenReady(): Promise<{ authorization: string; invalidation: string }> {
  const flow = async (slug: string) => (await only(`/flows/instances/?slug=${slug}`)).pk;
  let found = { authorization: "", invalidation: "" };
  await expect(async () => {
    found = {
      authorization: await flow("default-provider-authorization-implicit-consent"),
      invalidation: await flow("default-provider-invalidation-flow"),
    };
    await flow("default-authentication-flow");
    // Each file of its set-up is applied on its own: nothing says that one brings the others.
    for (const kind of ["user", "group"]) await scimMapping(kind);
    for (const name of ["openid", "profile"]) await scopeMapping(name);
    await only("/crypto/certificatekeypairs/?has_key=true&name=authentik Self-signed Certificate");
  }).toPass({ timeout: 480_000, intervals: [3_000] });
  return found;
}

export interface Groups {
  staff: string;
  admins: string;
}

/** Sets up the application there and the connection here, as the two admins would. */
export async function connectBoth(admin: Admin, redirect: string): Promise<Groups> {
  const { authorization, invalidation } = await whenReady();
  // After a failed test the others go on with what was set up for it.
  const before = await call("GET", `/core/applications/?slug=${APPLICATION}`);
  if (before.results.length > 0) {
    const known = async (name: string) =>
      (await only(`/core/groups/?name=${encodeURIComponent(name)}`)).pk;
    return { staff: await known(STAFF), admins: await known(ADMINS) };
  }
  const group = async (name: string) => (await call("POST", "/core/groups/", { name })).pk;
  const groups = { staff: await group(STAFF), admins: await group(ADMINS) };

  // authentik doesn't say that it checked an address unless told so (since 2025.10). It is told
  // here, as the administrator who creates every address there must do.
  const checked = await call("POST", "/propertymappings/provider/scope/", {
    name: "Checked email addresses",
    scope_name: "email",
    expression: 'return {"email": request.user.email, "email_verified": True}',
  });
  const certificate = await only(
    "/crypto/certificatekeypairs/?has_key=true&name=authentik Self-signed Certificate",
  );
  const client = { client_id: "hirevion", client_secret: randomUUID() };
  const signIn = await call("POST", "/providers/oauth2/", {
    name: "Hirevion sign-in",
    authorization_flow: authorization,
    invalidation_flow: invalidation,
    client_type: "confidential",
    grant_types: ["authorization_code"],
    ...client,
    redirect_uris: [{ matching_mode: "strict", url: redirect }],
    signing_key: certificate.pk,
    property_mappings: [checked.pk, await scopeMapping("openid"), await scopeMapping("profile")],
  });

  const { token } = await admin.send("POST", "/organization/scim/token");
  const push = await call("POST", "/providers/scim/", {
    name: "Hirevion provisioning",
    url: setting("HV_IDENTITY_SCIM_URL"),
    token,
    property_mappings: [await scimMapping("user")],
    property_mappings_group: [await scimMapping("group")],
    exclude_users_service_account: true,
    group_filters: Object.values(groups),
  });

  const application = await call("POST", "/core/applications/", {
    name: "Hirevion",
    slug: APPLICATION,
    provider: signIn.pk,
    backchannel_providers: [push.pk],
  });
  await call("POST", "/policies/bindings/", {
    target: application.pbm_uuid,
    group: groups.staff,
    order: 0,
  });

  await admin.connect({
    provider: "oidc",
    name: "authentik",
    issuer: `${AUTHENTIK}/application/o/${APPLICATION}/`,
    ...client,
  });
  return groups;
}

export interface Employee extends Person {
  pk: number;
}

/** A new person there. With no groups, they may not use Hirevion. */
export async function hire(
  person: { email: string; name: string },
  groups: string[],
): Promise<Employee> {
  const password = `made up ${randomUUID()}`;
  const made = await call("POST", "/core/users/", {
    // What they type to sign in there needn't be their email address.
    username: `${person.email.split("@")[0]}-${randomUUID().slice(0, 4)}`,
    name: person.name,
    email: person.email,
    is_active: true,
    path: "users",
    groups,
  });
  await call("POST", `/core/users/${made.pk}/set_password/`, { password });
  return { id: made.uuid, pk: made.pk, email: person.email, password };
}

export async function change(person: Employee, changes: Record<string, unknown>): Promise<void> {
  await call("PATCH", `/core/users/${person.pk}/`, changes);
}

export async function dismiss(person: Employee): Promise<void> {
  await call("DELETE", `/core/users/${person.pk}/`);
}

export async function join(group: string, person: Employee): Promise<void> {
  await call("POST", `/core/groups/${group}/add_user/`, { pk: person.pk });
}

export async function leave(group: string, person: Employee): Promise<void> {
  await call("POST", `/core/groups/${group}/remove_user/`, { pk: person.pk });
}

export const newEmail = (name: string) => `${name}-${randomUUID().slice(0, 8)}@${DOMAIN}`;

/** Fills in authentik's own sign-in page, which asks for the name and then the password. */
export async function signInAtAuthentik(page: Page, person: Person): Promise<void> {
  await expect(page).toHaveURL((url) => url.href.startsWith(AUTHENTIK));
  const name = page.locator('input[name="uidField"]');
  const password = page.locator('input[name="password"]');
  await expect(name.or(password).first()).toBeVisible({ timeout: 60_000 });
  if (!(await password.isVisible())) {
    await name.fill(person.email);
    await name.press("Enter");
  }
  await password.fill(person.password);
  await password.press("Enter");
}
