import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { deflateRawSync, inflateRawSync } from "node:zlib";
import { expect, type Page } from "@playwright/test";
import { type Admin, DOMAIN, docker, type Person, RECRUITERS, setting } from "./support";

/** The test Keycloak: its people, clients, keys and clock, through its own admin API. */

export const KEYCLOAK = setting("HV_IDENTITY_KEYCLOAK_URL");
export const REALM = "hirevion-dev";
export const ISSUER = `${KEYCLOAK}/realms/${REALM}`;
const CONTAINER = setting("HV_IDENTITY_KEYCLOAK_CONTAINER");
const REALM_FILE = fileURLToPath(
  new URL("../../../infrastructure/local/keycloak/hirevion-dev-realm.json", import.meta.url),
);

// Keycloak's own representations, passed back as they came.
// biome-ignore lint/suspicious/noExplicitAny: each caller names what it reads.
type Representation = any;

async function call(method: string, path: string, body?: unknown): Promise<Response> {
  // A new token each time: they last a minute, by a clock the tests move.
  const signedIn = await fetch(`${KEYCLOAK}/realms/master/protocol/openid-connect/token`, {
    method: "POST",
    body: new URLSearchParams({
      grant_type: "password",
      client_id: "admin-cli",
      username: "admin",
      password: setting("HV_IDENTITY_KEYCLOAK_PASSWORD"),
    }),
  });
  const { access_token: token } = (await signedIn.json()) as { access_token: string };
  const response = await fetch(`${KEYCLOAK}/admin${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  if (!response.ok) {
    throw new Error(`Keycloak: ${method} ${path}: ${response.status} ${await response.text()}`);
  }
  return response;
}

async function read(path: string): Promise<Representation> {
  return (await call("GET", path)).json();
}

/** The id of what was just made, from the address the answer names. */
const madeId = (response: Response): string =>
  response.headers.get("location")?.split("/").at(-1) ?? "";

// People

/** A new person at the provider, in the recruiters' group unless told otherwise. */
export async function newPerson(
  options: { email?: string; groups?: string[]; verified?: boolean; realm?: string } = {},
): Promise<Person> {
  const name = randomUUID().slice(0, 8);
  const email = options.email ?? `e2e-${name}@${DOMAIN}`;
  const password = `made up ${randomUUID()}`;
  const realm = options.realm ?? REALM;
  const users = `/realms/${realm}/users`;
  for (const old of await read(`${users}?exact=true&username=${encodeURIComponent(email)}`)) {
    await call("DELETE", `${users}/${old.id}`);
  }
  const made = await call("POST", users, {
    username: email,
    email,
    emailVerified: options.verified ?? true,
    enabled: true,
    firstName: "Test",
    lastName: `Person ${name}`,
    credentials: [{ type: "password", value: password, temporary: false }],
    groups: (options.groups ?? [RECRUITERS]).map((group) => `/${group}`),
  });
  return { id: madeId(made), email, password };
}

export async function disableAtProvider(person: Person): Promise<void> {
  const path = `/realms/${REALM}/users/${person.id}`;
  await call("PUT", path, { ...(await read(path)), enabled: false });
}

/** Fills in Keycloak's own sign-in page. */
export async function signInAtKeycloak(page: Page, person: Person): Promise<void> {
  await expect(page).toHaveURL((url) => url.pathname.startsWith("/realms/"));
  const name = page.getByLabel(/username or email/i);
  await expect(name).toBeVisible();
  // OpenID Connect passes the address on (`login_hint`); SAML has no such thing.
  if ((await name.inputValue()) === "") await name.fill(person.email);
  await page.getByLabel("Password", { exact: true }).fill(person.password);
  await page.getByRole("button", { name: /sign in/i }).click();
}

// The realm and its clients

/** Runs `work` with some of the realm's settings changed, then puts them back. */
export async function withRealm(
  changes: Record<string, unknown>,
  work: () => Promise<void>,
): Promise<void> {
  const path = `/realms/${REALM}`;
  const before = await read(path);
  await call("PUT", path, {
    ...before,
    ...changes,
    attributes: { ...before.attributes, ...(changes.attributes ?? {}) },
  });
  try {
    await work();
  } finally {
    // An attribute it didn't have is taken away by an empty value.
    const added = Object.keys(changes.attributes ?? {}).map((name) => [name, ""]);
    await call("PUT", path, {
      ...before,
      attributes: { ...Object.fromEntries(added), ...before.attributes },
    });
  }
}

async function clientOf(protocol: Protocol): Promise<Representation> {
  const clients = await read(`/realms/${REALM}/clients`);
  const wanted = protocol === "saml" ? "saml" : "openid-connect";
  return clients.find(
    (client: Representation) =>
      client.protocol === wanted && client.name?.startsWith("Hirevion") === true,
  );
}

/** Runs `work` with some of our own client's settings changed, then puts them back. */
export async function withClient(
  protocol: Protocol,
  changes: Record<string, unknown>,
  work: () => Promise<void>,
): Promise<void> {
  const before = await clientOf(protocol);
  const path = `/realms/${REALM}/clients/${before.id}`;
  await call("PUT", path, { ...before, ...changes });
  try {
    await work();
  } finally {
    await call("PUT", path, before);
  }
}

export async function withClientAttributes(
  protocol: Protocol,
  attributes: Record<string, string>,
  work: () => Promise<void>,
): Promise<void> {
  const { attributes: before } = await clientOf(protocol);
  await withClient(protocol, { attributes: { ...before, ...attributes } }, work);
}

/** Runs `work` with one more claim or attribute mapper on our own client. */
export async function withMapper(
  protocol: Protocol,
  mapper: Record<string, unknown>,
  work: () => Promise<void>,
): Promise<void> {
  const client = await clientOf(protocol);
  const path = `/realms/${REALM}/clients/${client.id}/protocol-mappers/models`;
  const id = madeId(await call("POST", path, mapper));
  try {
    await work();
  } finally {
    await call("DELETE", `${path}/${id}`);
  }
}

/** Runs `work` with the groups kept out of the ID token, as Okta does: only UserInfo has them. */
export async function withGroupsInUserInfo(work: () => Promise<void>): Promise<void> {
  const client = await clientOf("oidc");
  const groups = client.protocolMappers.find((mapper: Representation) => mapper.name === "groups");
  const path = `/realms/${REALM}/clients/${client.id}/protocol-mappers/models/${groups.id}`;
  const config = { ...groups.config, "id.token.claim": "false", "userinfo.token.claim": "true" };
  await call("PUT", path, { ...groups, config });
  try {
    await work();
  } finally {
    await call("PUT", path, groups);
  }
}

/** Runs `work` with another application at the same provider, set up just as ours is. */
export async function withOtherApplication(
  protocol: Protocol,
  clientId: string,
  work: () => Promise<void>,
): Promise<void> {
  const { id: _, secret: __, ...ours } = await clientOf(protocol);
  const mappers = ours.protocolMappers.map(({ id, ...mapper }: Representation) => mapper);
  const made = await call("POST", `/realms/${REALM}/clients`, {
    ...ours,
    clientId,
    name: "Another application",
    protocolMappers: mappers,
  });
  try {
    await work();
  } finally {
    await call("DELETE", `/realms/${REALM}/clients/${madeId(made)}`);
  }
}

/** Runs `work` with another organisation's provider: a second realm, with its own keys. */
export async function withOtherProvider(
  realm: string,
  work: (issuer: string) => Promise<void>,
): Promise<void> {
  const { users: _, ...copy } = JSON.parse(readFileSync(REALM_FILE, "utf8"));
  await call("POST", "/realms", { ...copy, realm, displayName: "Another provider" });
  try {
    await work(`${KEYCLOAK}/realms/${realm}`);
  } finally {
    await call("DELETE", `/realms/${realm}`);
  }
}

// Keys

const KEY_PROVIDER = "org.keycloak.keys.KeyProvider";

const priority = (key: Representation) => Number(key.config.priority?.[0] ?? 0);

/** The one in use, which has the highest priority, comes first. */
async function signingKeys(): Promise<Representation[]> {
  const path = `/realms/${REALM}/components?type=${KEY_PROVIDER}`;
  const made: Representation[] = await read(path);
  return made
    .filter((key) => key.providerId === "rsa-generated")
    .sort((a, b) => priority(b) - priority(a));
}

/** A new signing key. With a lower priority than the one in use, it is only announced. */
export async function addKey({ inUse }: { inUse: boolean }): Promise<void> {
  const { id: parentId } = await read(`/realms/${REALM}`);
  const priorities = (await signingKeys()).map(priority);
  const its = inUse ? Math.max(...priorities) + 10 : Math.min(...priorities) - 10;
  await call("POST", `/realms/${REALM}/components`, {
    name: `e2e-${randomUUID().slice(0, 8)}`,
    providerId: "rsa-generated",
    providerType: KEY_PROVIDER,
    parentId,
    config: { priority: [String(its)], enabled: ["true"], active: ["true"] },
  });
}

/** Takes the signing key in use away: the next one takes over. */
export async function dropKeyInUse(): Promise<void> {
  const [inUse] = await signingKeys();
  await call("DELETE", `/realms/${REALM}/components/${inUse.id}`);
}

/** Signs with a new key from now on, and forgets the others. */
export async function replaceKeys(): Promise<void> {
  const before = await signingKeys();
  await addKey({ inUse: true });
  for (const key of before) await call("DELETE", `/realms/${REALM}/components/${key.id}`);
}

// The clock, and being down

/**
 * Sets the provider's clock this many seconds apart from ours (infrastructure/testing). A server
 * whose clock goes back by minutes keeps waiting for the times it had noted meanwhile and answers
 * nobody, so then it starts again (its data stays).
 */
export async function setClock(seconds: number): Promise<void> {
  const before = Number(docker("exec", CONTAINER, "cat", "/tmp/clock"));
  const offset = `${seconds < 0 ? "-" : "+"}${String(Math.abs(seconds)).padStart(10, "0")}`;
  // Written over in place: the server has this file mapped into memory.
  docker("exec", CONTAINER, "bash", "-c", `printf -- '${offset}' 1<> /tmp/clock`);
  if (before - seconds <= 60) return;
  docker("restart", "--time", "5", CONTAINER);
  await expect
    .poll(
      () =>
        fetch(`${ISSUER}/.well-known/openid-configuration`).then(
          (answer) => answer.status,
          () => 0,
        ),
      { timeout: 120_000, intervals: [1_000] },
    )
    .toBe(200);
}

/** Runs `work` while the provider answers nobody. */
export async function whileDown(work: () => Promise<void>): Promise<void> {
  docker("pause", CONTAINER);
  try {
    await work();
  } finally {
    docker("unpause", CONTAINER);
  }
}

// Connecting it, and what passes between it and us

export type Protocol = "oidc" | "saml";
export const PROTOCOLS: { protocol: Protocol; title: string }[] = [
  { protocol: "oidc", title: "OpenID Connect" },
  { protocol: "saml", title: "SAML" },
];

/** Connects the organisation to this Keycloak as its admin would. */
export async function connect(
  admin: Admin,
  protocol: Protocol,
  changes: Record<string, unknown> = {},
): Promise<void> {
  if (protocol === "saml") {
    const descriptor = await fetch(`${ISSUER}/protocol/saml/descriptor`);
    const metadata_xml = await descriptor.text();
    await admin.connect({ provider: "saml", name: "Keycloak SAML", metadata_xml, ...changes });
    return;
  }
  const client = await clientOf("oidc");
  await admin.connect({
    provider: "oidc",
    name: "Keycloak",
    issuer: ISSUER,
    client_id: client.clientId,
    client_secret: client.secret,
    ...changes,
  });
}

type Changes = Record<string, string | null>;

function changed(fields: URLSearchParams, changes: Changes = {}): URLSearchParams {
  const sent = new URLSearchParams(fields);
  for (const [name, value] of Object.entries(changes)) {
    if (value === null) sent.delete(name);
    else sent.set(name, value);
  }
  return sent;
}

/** The provider's answer to one sign-in, caught on its way back to us. */
export interface Answer {
  /** OpenID Connect: the callback's query. SAML: the form posted to us. */
  fields: URLSearchParams;
  /** Lets a browser bring it to us, as it is or with some of it replaced (null: left out). */
  deliver: (page: Page, changes?: Changes) => Promise<void>;
}

const HELD = { status: 200, contentType: "text/html", body: "<p>Held by the test</p>" };

/** Signs the person in at Keycloak, and holds what it answers instead of passing it on. */
export async function heldAnswer(page: Page, person: Person): Promise<Answer> {
  let caught = (_: Answer): void => undefined;
  const answer = new Promise<Answer>((resolve) => {
    caught = resolve;
  });
  // OpenID Connect answers with a redirect, which can only be caught where it is given out;
  // SAML with a page that posts a form to us.
  const redirects = "**/login-actions/authenticate?**";
  const posts = "**/api/v1/auth/sso/saml/acs";
  await page.route(redirects, async (route) => {
    const response = await route.fetch({ maxRedirects: 0 });
    const location = response.headers().location;
    if (!location?.includes("/api/v1/auth/sso/callback")) return route.fulfill({ response });
    const url = new URL(location);
    await route.fulfill({ response, ...HELD });
    caught({
      fields: url.searchParams,
      deliver: async (to, changes) => {
        await to.goto(`${url.origin}${url.pathname}?${changed(url.searchParams, changes)}`);
      },
    });
  });
  await page.route(posts, async (route) => {
    const fields = new URLSearchParams(route.request().postData() ?? "");
    const action = route.request().url();
    await route.fulfill(HELD);
    caught({ fields, deliver: (to, changes) => post(to, action, changed(fields, changes)) });
  });
  await signInAtKeycloak(page, person);
  const held = await answer;
  await expect(page.getByText("Held by the test")).toBeVisible();
  await page.unroute(redirects);
  await page.unroute(posts);
  return held;
}

/** Posts the form from the provider's own site, as its page does. */
async function post(page: Page, action: string, fields: URLSearchParams): Promise<void> {
  await page.goto(`${KEYCLOAK}/realms/${REALM}`);
  const sent = Object.fromEntries(fields);
  await Promise.all([
    page.waitForURL((url) => !url.href.startsWith(KEYCLOAK)),
    page.evaluate(
      ({ action, sent }) => {
        const form = document.createElement("form");
        form.method = "POST";
        form.action = action;
        for (const [name, value] of Object.entries(sent)) {
          const input = document.createElement("input");
          input.type = "hidden";
          input.name = name;
          input.value = value;
          form.append(input);
        }
        document.documentElement.append(form);
        form.submit();
      },
      { action, sent },
    ),
  ]);
}

/** The same sign-in, asked for in another application's name. */
export function askedBy(url: URL, clientId: string): string {
  if (url.searchParams.has("SAMLRequest")) {
    return changedRequest(url, (xml) =>
      xml.replace(/(<(?:\w+:)?Issuer[^>]*>)[^<]*/, `$1${clientId}`),
    ).href;
  }
  const asked = new URL(url);
  asked.searchParams.set("client_id", clientId);
  return asked.href;
}

/** The same sign-in, asked for at another address: a SAML request names it once more inside. */
export function askedAt(url: URL, before: string, after: string): string {
  const asked = changedRequest(url, (xml) => xml.replaceAll(before, after));
  return asked.href.replace(before, after);
}

function changedRequest(url: URL, change: (xml: string) => string): URL {
  const asked = new URL(url);
  const request = asked.searchParams.get("SAMLRequest");
  if (request === null) return asked;
  const xml = inflateRawSync(Buffer.from(request, "base64")).toString("utf8");
  asked.searchParams.set("SAMLRequest", deflateRawSync(change(xml)).toString("base64"));
  return asked;
}
