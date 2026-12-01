import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import {
  IntegrationsPanel,
  integrationsApi,
  parseMapping,
  VENDORS,
  type Vendor,
  vendorBody,
} from "./integrations-panel";

const ROW = {
  id: "i1",
  provider: "custom_rest",
  name: "Our ATS",
  config: { base_url: "https://ats.example.test/api" },
  has_secrets: true,
  enabled: true,
  last_sync_at: null,
  last_error: "GET /jobs: the ATS answered 503",
  created_at: "2026-12-01T10:00:00Z",
};

beforeEach(() => {
  vi.spyOn(integrationsApi, "list").mockResolvedValue([ROW]);
  vi.spyOn(integrationsApi, "sync").mockResolvedValue({
    id: "r1",
    status: "succeeded",
    counts: { jobs_created: 2 },
    error: null,
    started_at: "2026-12-01T10:00:00Z",
    finished_at: "2026-12-01T10:00:02Z",
  });
  vi.spyOn(integrationsApi, "create").mockResolvedValue(ROW);
});

describe("IntegrationsPanel", () => {
  it("lists an integration with its last error and syncs it", async () => {
    const user = userEvent.setup();
    renderAdmin(<IntegrationsPanel />);
    expect(await screen.findByText("Our ATS")).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent("the ATS answered 503");
    await user.click(screen.getByRole("button", { name: "Sync now" }));
    expect(integrationsApi.sync).toHaveBeenCalledWith("i1");
    expect(await screen.findByText("jobs created: 2")).toBeVisible();
  });

  it("connects a REST ATS with the mapping, base URL, auth and sealed token", async () => {
    const user = userEvent.setup();
    renderAdmin(<IntegrationsPanel />);
    await user.click(await screen.findByRole("button", { name: "Connect an ATS" }));
    const dialog = screen.getByRole("dialog", { name: "Connect an ATS" });
    const submit = within(dialog).getByRole("button", { name: "Connect an ATS" });
    expect(submit).toBeDisabled();
    await user.type(within(dialog).getByLabelText("Name"), "Our ATS");
    await user.type(
      within(dialog).getByLabelText("API base URL (https)"),
      "https://ats.example.test/api",
    );
    await user.type(within(dialog).getByLabelText("API token"), "tok");
    await user.click(submit);
    const body = vi.mocked(integrationsApi.create).mock.calls[0]?.[0];
    expect(body?.provider).toBe("custom_rest");
    expect(body?.secrets).toEqual({ token: "tok" });
    expect(body?.config).toMatchObject({
      base_url: "https://ats.example.test/api",
      auth: { scheme: "bearer" },
    });
    expect(body?.config).toHaveProperty("jobs");
  });
});

describe("connecting a vendor", () => {
  it("sends the vendor's key and the user to write results as, without a mapping", async () => {
    const user = userEvent.setup();
    renderAdmin(<IntegrationsPanel />);
    await user.click(await screen.findByRole("button", { name: "Connect an ATS" }));
    const dialog = screen.getByRole("dialog", { name: "Connect an ATS" });
    await user.selectOptions(within(dialog).getByLabelText("ATS"), "greenhouse");
    await user.type(within(dialog).getByLabelText("Name"), "Greenhouse");
    await user.type(within(dialog).getByLabelText("API key"), "harvest");
    await user.type(within(dialog).getByLabelText(/Write results as/), "4080");
    await user.click(within(dialog).getByRole("button", { name: "Connect an ATS" }));
    expect(vi.mocked(integrationsApi.create).mock.calls.at(-1)?.[0]).toEqual({
      provider: "greenhouse",
      name: "Greenhouse",
      config: { on_behalf_of: "4080" },
      secrets: { api_key: "harvest" },
    });
  });
});

describe("vendorBody", () => {
  it("builds each vendor's settings and credentials", () => {
    const form = {
      name: " SF ",
      baseUrl: " https://api4.sf.test/odata/v2 ",
      writeAs: "",
      writeBack: true,
      token: "api@acme",
      password: "pw",
    };
    expect(vendorBody("successfactors", VENDORS.successfactors as Vendor, form)).toEqual({
      provider: "successfactors",
      name: "SF",
      config: { base_url: "https://api4.sf.test/odata/v2", write_back: true },
      secrets: { username: "api@acme", password: "pw" },
    });
    expect(
      vendorBody("lever", VENDORS.lever as Vendor, {
        ...form,
        baseUrl: "",
        writeAs: "u-7",
        token: "k",
      }).config,
    ).toEqual({ perform_as: "u-7" });
  });
});

describe("vendorBody for Workday", () => {
  it("sends the tenant and the OAuth client with its refresh token", () => {
    const body = vendorBody("workday", VENDORS.workday as Vendor, {
      name: "Workday",
      baseUrl: "https://wd5.example.test",
      writeAs: "",
      writeBack: false,
      token: "cid",
      password: "secret",
      refresh: "rt",
      extra: " acme_tenant ",
    });
    expect(body.config).toEqual({ base_url: "https://wd5.example.test", tenant: "acme_tenant" });
    expect(body.secrets).toEqual({
      client_id: "cid",
      client_secret: "secret",
      refresh_token: "rt",
    });
  });
});

describe("parseMapping", () => {
  it("accepts an object and names what's wrong otherwise", () => {
    expect(parseMapping('{"jobs": {}}')).toEqual({ jobs: {} });
    expect(parseMapping("[1]")).toBe("notObject");
    expect(parseMapping("{nope")).toBe("notJson");
  });
});
