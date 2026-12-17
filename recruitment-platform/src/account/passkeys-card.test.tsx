import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  listPasskeys,
  type Passkey,
  registerPasskey,
  removePasskey,
  renamePasskey,
} from "@/auth/passkeys";
import { PasskeyError, passkeysSupported } from "@/auth/webauthn";
import { renderAdmin } from "@/test/render";
import { PasskeysCard } from "./passkeys-card";

vi.setConfig({ testTimeout: 15_000 });

vi.mock("@/auth/api", () => ({ stepUp: vi.fn(), startSsoStepUp: vi.fn() }));
vi.mock("@/auth/passkeys", () => ({
  listPasskeys: vi.fn(),
  registerPasskey: vi.fn(),
  renamePasskey: vi.fn(),
  removePasskey: vi.fn(),
  confirmWithPasskey: vi.fn(),
}));
vi.mock("@/auth/webauthn", async (original) => ({
  ...(await original<typeof import("@/auth/webauthn")>()),
  passkeysSupported: vi.fn(() => true),
}));

const laptop: Passkey = {
  id: "0b7c7f4e-0000-7000-8000-000000000001",
  name: "Work laptop",
  created_at: "2026-12-01T09:30:00Z",
  last_used_at: null,
  synced: false,
  transports: ["internal"],
};
const phone: Passkey = {
  ...laptop,
  id: "0b7c7f4e-0000-7000-8000-000000000002",
  name: "Phone",
  synced: true,
};

beforeEach(() => {
  for (const mock of [listPasskeys, registerPasskey, renamePasskey, removePasskey]) {
    vi.mocked(mock).mockReset();
  }
  vi.mocked(passkeysSupported).mockReturnValue(true);
});

describe("PasskeysCard", () => {
  it("lists the passkeys, synced ones marked", async () => {
    vi.mocked(listPasskeys).mockResolvedValue([laptop, phone]);
    renderAdmin(<PasskeysCard />);
    const items = await screen.findAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(within(items[0] as HTMLElement).getByText("Work laptop")).toBeVisible();
    expect(within(items[0] as HTMLElement).getByText(/not used yet/)).toBeVisible();
    expect(within(items[1] as HTMLElement).getByText("Synced")).toBeVisible();
  });

  it("adds a passkey under the name given", async () => {
    vi.mocked(listPasskeys).mockResolvedValueOnce([]).mockResolvedValue([laptop]);
    vi.mocked(registerPasskey).mockResolvedValue(laptop);
    const user = userEvent.setup();
    renderAdmin(<PasskeysCard />);
    expect(await screen.findByText("You haven't added a passkey yet.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Add a passkey" }));
    await user.type(screen.getByLabelText("Name"), "Work laptop");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(registerPasskey).toHaveBeenCalledWith("Work laptop");
    expect(await screen.findByText("Work laptop")).toBeVisible();
  });

  it("says when the device already has one", async () => {
    vi.mocked(listPasskeys).mockResolvedValue([laptop]);
    vi.mocked(registerPasskey).mockRejectedValue(new PasskeyError("exists"));
    const user = userEvent.setup();
    renderAdmin(<PasskeysCard />);
    await user.click(await screen.findByRole("button", { name: "Add a passkey" }));
    await user.type(screen.getByLabelText("Name"), "Again");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This device already has a passkey for your account.",
    );
  });

  it("renames and removes one", async () => {
    vi.mocked(listPasskeys).mockResolvedValue([laptop]);
    vi.mocked(renamePasskey).mockResolvedValue({ ...laptop, name: "Old laptop" });
    vi.mocked(removePasskey).mockResolvedValue();
    const user = userEvent.setup();
    renderAdmin(<PasskeysCard />);
    await user.click(await screen.findByRole("button", { name: "Rename Work laptop" }));
    const name = screen.getByLabelText("Name");
    await user.clear(name);
    await user.type(name, "Old laptop");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(renamePasskey).toHaveBeenCalledWith(laptop.id, "Old laptop");
    await user.click(screen.getByRole("button", { name: "Remove Work laptop" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Remove" }),
    );
    await waitFor(() => expect(removePasskey).toHaveBeenCalledWith(laptop.id));
  });

  it("explains when the browser can't make passkeys", async () => {
    vi.mocked(passkeysSupported).mockReturnValue(false);
    vi.mocked(listPasskeys).mockResolvedValue([]);
    renderAdmin(<PasskeysCard />);
    expect(await screen.findByText("This browser can't make passkeys.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Add a passkey" })).toBeNull();
  });
});
