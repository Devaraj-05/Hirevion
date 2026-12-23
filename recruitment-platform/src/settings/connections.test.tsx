import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as keysApi from "@/admin/api-keys/api";
import * as integrationsApi from "@/admin/integrations/api";
import { renderAdmin } from "@/test/render";
import { ApiKeysSettings } from "./api-keys-settings";
import { IntegrationsSettings } from "./integrations-settings";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@/admin/integrations/api", async (original) => ({
  ...(await original<typeof integrationsApi>()),
  listIntegrations: vi.fn(),
  createIntegration: vi.fn(),
  updateIntegration: vi.fn(),
  removeIntegration: vi.fn(),
  syncIntegration: vi.fn(),
  listRuns: vi.fn(),
}));
vi.mock("@/admin/api-keys/api", async (original) => ({
  ...(await original<typeof keysApi>()),
  listKeys: vi.fn(),
  createKey: vi.fn(),
  revokeKey: vi.fn(),
}));

const ROW: integrationsApi.IntegrationView = {
  id: "i1",
  provider: "greenhouse",
  name: "Our ATS",
  config: { base_url: "https://harvest.greenhouse.io/v1" },
  has_secrets: true,
  enabled: true,
  last_sync_at: null,
  last_error: "the ATS answered 503",
  created_at: "2026-12-01T10:00:00Z",
};
const RUN: integrationsApi.RunView = {
  id: "r1",
  status: "succeeded",
  counts: { jobs_created: 2, candidates_created: 1, results_pushed: 0 },
  error: null,
  started_at: "2026-12-01T10:00:00Z",
  finished_at: "2026-12-01T10:00:02Z",
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(integrationsApi.listIntegrations).mockResolvedValue([ROW]);
  vi.mocked(integrationsApi.syncIntegration).mockResolvedValue(RUN);
  vi.mocked(integrationsApi.listRuns).mockResolvedValue([
    RUN,
    { ...RUN, id: "r0", status: "failed", counts: {}, error: "The key was refused" },
  ]);
});

describe("Integrations", () => {
  it("shows the last failure, syncs, and tells what each sync did", async () => {
    renderAdmin(<IntegrationsSettings />);
    expect(await screen.findByRole("heading", { name: /Our ATS/ })).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The last sync failed: the ATS answered 503",
    );
    expect(integrationsApi.listRuns).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Sync now" }));
    expect(integrationsApi.syncIntegration).toHaveBeenCalledWith("i1");
    await userEvent.click(screen.getByText("Sync history"));
    expect(await screen.findByText("2 jobs added, 1 candidate added")).toBeVisible();
    expect(screen.getByText("The key was refused")).toBeVisible();
  });

  it("connects one once every needed field is filled in", async () => {
    vi.mocked(integrationsApi.listIntegrations).mockResolvedValue([]);
    vi.mocked(integrationsApi.createIntegration).mockResolvedValue(ROW);
    renderAdmin(<IntegrationsSettings />);
    await userEvent.click(await screen.findByRole("button", { name: "Connect an ATS" }));
    const sheet = screen.getByRole("dialog", { name: "Connect an ATS" });
    const connect = within(sheet).getByRole("button", { name: "Connect an ATS" });
    await userEvent.click(connect);
    expect(within(sheet).getByLabelText("API key")).toHaveAccessibleDescription("This is needed.");
    expect(integrationsApi.createIntegration).not.toHaveBeenCalled();
    await userEvent.type(within(sheet).getByLabelText("Name"), "Greenhouse");
    await userEvent.type(within(sheet).getByLabelText("API key"), "harvest");
    await userEvent.click(connect);
    expect(integrationsApi.createIntegration).toHaveBeenCalledWith({
      provider: "greenhouse",
      name: "Greenhouse",
      config: {},
      secrets: { api_key: "harvest" },
    });
  });

  it("changes a name without sending or showing the stored key", async () => {
    vi.mocked(integrationsApi.updateIntegration).mockResolvedValue({ ...ROW, name: "ATS" });
    renderAdmin(<IntegrationsSettings />);
    await userEvent.click(await screen.findByRole("button", { name: "Change Our ATS" }));
    const sheet = screen.getByRole("dialog", { name: "Change Our ATS" });
    expect(within(sheet).getByLabelText("API key")).toHaveValue("");
    const name = within(sheet).getByLabelText("Name");
    await userEvent.clear(name);
    await userEvent.type(name, "ATS");
    await userEvent.click(within(sheet).getByRole("button", { name: "Save changes" }));
    expect(integrationsApi.updateIntegration).toHaveBeenCalledWith("i1", {
      name: "ATS",
      config: { base_url: "https://harvest.greenhouse.io/v1" },
    });
  });

  it("keeps the form open with the reason when the settings are refused", async () => {
    vi.mocked(integrationsApi.updateIntegration).mockRejectedValue(
      new ApiProblem({
        type: "urn:hirevion:problem:invalid-config",
        title: "Give the API key again: the address changed",
        status: 422,
        code: "invalid-config",
      }),
    );
    renderAdmin(<IntegrationsSettings />);
    await userEvent.click(await screen.findByRole("button", { name: "Change Our ATS" }));
    const sheet = screen.getByRole("dialog", { name: "Change Our ATS" });
    await userEvent.click(within(sheet).getByRole("button", { name: "Save changes" }));
    expect(await within(sheet).findByRole("alert")).toHaveTextContent(
      "Give the API key again: the address changed",
    );
  });

  it("asks before removing one", async () => {
    vi.mocked(integrationsApi.removeIntegration).mockResolvedValue();
    renderAdmin(<IntegrationsSettings />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove Our ATS" }));
    expect(integrationsApi.removeIntegration).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog", { name: "Remove Our ATS?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove integration" }));
    expect(integrationsApi.removeIntegration).toHaveBeenCalledWith("i1");
  });
});

describe("API keys", () => {
  const KEY: Awaited<ReturnType<typeof keysApi.listKeys>>[number] = {
    id: "k1",
    name: "Data warehouse",
    prefix: "hv_abc",
    scopes: ["jobs:read"],
    created_at: "2026-12-01T10:00:00Z",
    last_used_at: null,
    expires_at: null,
    revoked_at: null,
  };

  it("makes a key with chosen scopes and shows it once", async () => {
    vi.mocked(keysApi.listKeys).mockResolvedValue([]);
    vi.mocked(keysApi.createKey).mockResolvedValue({ api_key: KEY, key: "hv_abc_secret" });
    renderAdmin(<ApiKeysSettings />);
    await userEvent.click(await screen.findByRole("button", { name: "New API key" }));
    const dialog = screen.getByRole("dialog", { name: "New API key" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Create key" }));
    expect(within(dialog).getByText("Give the key a name.")).toBeVisible();
    expect(within(dialog).getByText("Choose at least one.")).toBeVisible();
    await userEvent.type(within(dialog).getByLabelText("Name (which system uses it)"), "Warehouse");
    await userEvent.click(within(dialog).getByRole("checkbox", { name: /^Jobs/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Create key" }));
    expect(await screen.findByText("hv_abc_secret")).toBeVisible();
    await userEvent.click(
      screen.getAllByRole("button", { name: "I've stored it" })[0] as HTMLElement,
    );
    await waitFor(() => expect(screen.queryByText("hv_abc_secret")).toBeNull());
  });

  it("names every scope, a directory's token too, and asks before revoking", async () => {
    vi.mocked(keysApi.listKeys).mockResolvedValue([
      KEY,
      { ...KEY, id: "k2", name: "SCIM provisioning", scopes: ["scim"] },
    ]);
    vi.mocked(keysApi.revokeKey).mockResolvedValue({ ...KEY, revoked_at: "2026-12-02T10:00:00Z" });
    renderAdmin(<ApiKeysSettings />);
    expect(await screen.findByText("Accounts from your directory (SCIM)")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Revoke Data warehouse" }));
    expect(keysApi.revokeKey).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog", { name: "Revoke Data warehouse?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Revoke key" }));
    expect(vi.mocked(keysApi.revokeKey).mock.calls[0]?.[0]).toBe("k1");
  });
});
