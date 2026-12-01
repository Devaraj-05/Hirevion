import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import { ApiKeysPanel, createKey, listKeys, revokeKey } from "./api-keys-panel";

vi.mock("./api-keys-panel", async (original) => original());
vi.mock("@/data/api", () => ({ apiClient: vi.fn() }));

const KEY = {
  id: "k1",
  name: "ATS sync",
  prefix: "hv_0123456789ab_",
  scopes: ["jobs:read"],
  created_at: "2026-12-01T10:00:00Z",
  last_used_at: null,
  expires_at: null,
  revoked_at: null,
};

const calls = { GET: vi.fn(), POST: vi.fn(), DELETE: vi.fn() };

beforeEach(async () => {
  const { apiClient } = await import("@/data/api");
  vi.mocked(apiClient).mockReturnValue(calls as never);
  calls.GET.mockResolvedValue({ data: [KEY] });
  calls.POST.mockResolvedValue({ data: { api_key: KEY, key: "hv_0123456789ab_secret" } });
  calls.DELETE.mockResolvedValue({ data: { ...KEY, revoked_at: "2026-12-01T11:00:00Z" } });
});

describe("ApiKeysPanel", () => {
  it("lists keys by prefix and scope, creates one and shows it once", async () => {
    const user = userEvent.setup();
    renderAdmin(<ApiKeysPanel />);
    expect(await screen.findByText("hv_0123456789ab_…")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "New API key" }));
    const dialog = screen.getByRole("dialog", { name: "New API key" });
    const create = within(dialog).getByRole("button", { name: "Create key" });
    expect(create).toBeDisabled();
    await user.type(within(dialog).getByLabelText("Name (what uses it)"), "Warehouse");
    await user.click(within(dialog).getByLabelText("results:read"));
    await user.click(create);
    expect(calls.POST).toHaveBeenCalledWith("/api/v1/organization/api-keys", {
      body: { name: "Warehouse", scopes: ["results:read"], expires_at: null },
    });
    expect(await screen.findByText("hv_0123456789ab_secret")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "I've stored it" }));
    expect(screen.queryByText("hv_0123456789ab_secret")).toBeNull();
  });

  it("revokes after confirming", async () => {
    const user = userEvent.setup();
    renderAdmin(<ApiKeysPanel />);
    await user.click(await screen.findByRole("button", { name: "Revoke" }));
    const dialog = screen.getByRole("dialog", { name: "Revoke ATS sync?" });
    await user.click(within(dialog).getByRole("button", { name: "Revoke" }));
    expect(calls.DELETE).toHaveBeenCalledWith("/api/v1/organization/api-keys/{key_id}", {
      params: { path: { key_id: "k1" } },
    });
  });

  it("exports its API calls", () => {
    expect([listKeys, createKey, revokeKey].every((f) => typeof f === "function")).toBe(true);
  });
});
