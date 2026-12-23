import { describe, expect, it } from "vitest";
import {
  draftFrom,
  draftProblems,
  emptyDraft,
  integrationBody,
  PROVIDERS,
  parseMapping,
  VENDORS,
} from "./integration-form";

const draft = (part: Partial<ReturnType<typeof emptyDraft>>) => ({ ...emptyDraft(), ...part });

describe("an integration's form", () => {
  it("asks each provider for what it needs, and nothing more", () => {
    const needed = Object.fromEntries(
      PROVIDERS.map((provider) => [provider, draftProblems(draft({ provider }), false)]),
    );
    expect(needed).toEqual({
      greenhouse: ["name", "token", "password"],
      lever: ["name", "token"],
      successfactors: ["name", "baseUrl", "token", "password"],
      oracle_recruiting: ["name", "baseUrl", "token", "password"],
      workday: ["name", "baseUrl", "extra", "token", "password", "refresh"],
      icims: ["name", "extra", "token", "password"],
      custom_rest: ["name", "baseUrl", "token"],
    });
  });

  it("refuses an address that isn't https, even an optional one", () => {
    const wrong = draft({
      provider: "lever",
      name: "ATS",
      token: "k",
      baseUrl: "http://ats.example.test",
    });
    expect(draftProblems(wrong, false)).toEqual(["baseUrl"]);
  });

  it("keeps stored sign-in details unless one is typed, and then needs them all", () => {
    const row = {
      provider: "workday",
      name: "WD",
      config: { base_url: "https://wd", tenant: "t" },
    };
    const changed = draftFrom(row);
    expect(draftProblems(changed, true)).toEqual([]);
    expect(draftProblems({ ...changed, refresh: "new" }, true)).toEqual(["token", "password"]);
  });

  it("builds each provider's settings and credentials", () => {
    const filled = {
      name: " ATS ",
      baseUrl: " https://ats.example.test ",
      token: "id",
      password: "pw",
      refresh: "rt",
      extra: " acme ",
    };
    expect(integrationBody(draft({ ...filled, provider: "workday" }))).toEqual({
      provider: "workday",
      name: "ATS",
      config: { base_url: "https://ats.example.test", tenant: "acme" },
      secrets: { client_id: "id", client_secret: "pw", refresh_token: "rt" },
    });
    expect(integrationBody(draft({ ...filled, provider: "greenhouse", baseUrl: "" }))).toEqual({
      provider: "greenhouse",
      name: "ATS",
      config: {},
      secrets: { client_id: "id", client_secret: "pw" },
    });
    expect(
      integrationBody(draft({ ...filled, provider: "successfactors", writeBack: true })),
    ).toEqual({
      provider: "successfactors",
      name: "ATS",
      config: { base_url: "https://ats.example.test", write_back: true },
      secrets: { username: "id", password: "pw" },
    });
    expect(
      integrationBody(draft({ ...filled, provider: "lever", baseUrl: "", writeAs: "u-7" })),
    ).toEqual({
      provider: "lever",
      name: "ATS",
      config: { perform_as: "u-7" },
      secrets: { api_key: "id" },
    });
  });

  it("puts the mapping, the address and how to sign in together for a custom ATS", () => {
    const body = integrationBody(
      draft({
        provider: "custom_rest",
        name: "Ours",
        baseUrl: "https://ats.example.test",
        token: "tok",
        scheme: "header",
        header: "X-Key",
      }),
    );
    expect(body.config).toMatchObject({
      base_url: "https://ats.example.test",
      auth: { scheme: "header", header: "X-Key" },
      jobs: { path: "/jobs" },
    });
    expect(body.secrets).toEqual({ token: "tok" });
  });

  it("takes Workday's applicants query, checks it, and lets it be cleared", () => {
    const query = "SELECT a FROM b WHERE c = '{job_id}'";
    const row = {
      provider: "workday",
      name: "WD",
      config: { base_url: "https://wd", tenant: "t" },
    };
    const asked = { ...draftFrom(row), query: `${query}\n` };
    expect(draftProblems(asked, true)).toEqual([]);
    expect(integrationBody(asked, row.config).config).toMatchObject({ candidates_query: query });
    for (const wrong of ["DELETE '{job_id}'", "SELECT a FROM b"]) {
      expect(draftProblems({ ...asked, query: wrong }, true)).toEqual(["query"]);
    }
    const stored = { ...row.config, candidates_query: query };
    const shown = draftFrom({ ...row, config: stored });
    expect(shown.query).toBe(query);
    expect(integrationBody({ ...shown, query: "" }, stored).config).toEqual(row.config);
  });

  it("changes a connection without losing settings the form doesn't show", () => {
    const config = { base_url: "https://fa", fields: { email: "WorkEmail" } };
    const changed = {
      ...draftFrom({ provider: "oracle_recruiting", name: "O", config }),
      baseUrl: "https://fb",
    };
    expect(integrationBody(changed, config).config).toEqual({ ...config, base_url: "https://fb" });
    // A custom ATS shows its whole mapping, so what's typed is what's saved.
    const rest = { base_url: "https://a", auth: { scheme: "bearer" }, jobs: { path: "/j" } };
    const custom = draftFrom({ provider: "custom_rest", name: "A", config: rest });
    expect(integrationBody(custom, rest).config).toEqual(rest);
  });

  it("clears a write-back user when it's emptied", () => {
    const config = { base_url: "https://harvest", on_behalf_of: "4080" };
    const changed = { ...draftFrom({ provider: "greenhouse", name: "G", config }), writeAs: "" };
    expect(integrationBody(changed, config).config).toEqual({ base_url: "https://harvest" });
  });

  it("reads a mapping only when it's a JSON object", () => {
    expect(parseMapping('{"jobs": {}}')).toEqual({ jobs: {} });
    expect(parseMapping("[1]")).toBeNull();
    expect(parseMapping("{nope")).toBeNull();
    expect(Object.keys(VENDORS)).toHaveLength(6);
  });
});
