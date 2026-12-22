import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { ReleasesPanel } from "./releases-panel";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getReleaseRegistry: vi.fn(),
  createRelease: vi.fn(),
  updateRelease: vi.fn(),
  updateChannel: vi.fn(),
}));
vi.mock("@/admin/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/admin/api")>()),
  getCandidateAccess: vi.fn(),
  saveCandidateAccess: vi.fn(),
}));

const RELEASE: api.Release = {
  id: "r-1",
  version: "1.5.0",
  channel: "stable",
  arch: "x64",
  notes: "",
  url: "https://downloads.example/AI-Interview_1.5.0_x64-setup.nsis.zip",
  signature: "sig",
  executable_sha256: null,
  status: "draft",
  rollout_percent: 25,
  published_at: null,
  created_at: "2026-10-09T00:00:00Z",
  updated_at: "2026-10-09T00:00:00Z",
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getReleaseRegistry).mockResolvedValue({
    channels: [
      {
        channel: "stable",
        minimum_version: "1.3.0",
        download_url: "",
        updated_at: "2026-10-09T00:00:00Z",
      },
      {
        channel: "beta",
        minimum_version: "0.0.0",
        download_url: "",
        updated_at: "2026-10-09T00:00:00Z",
      },
    ],
    releases: [RELEASE],
  });
});

describe("ReleasesPanel", () => {
  it("lists the channels and releases, and publishes a draft", async () => {
    vi.mocked(api.updateRelease).mockResolvedValue({ ...RELEASE, status: "published" });
    renderAdmin(<ReleasesPanel />);
    expect(await screen.findByText("The stable channel")).toBeInTheDocument();
    expect(screen.getByDisplayValue("1.3.0")).toBeInTheDocument();
    const row = screen.getByRole("row", { name: /1\.5\.0/ });
    expect(within(row).getByText("Draft")).toBeInTheDocument();
    expect(within(row).getByText("25%")).toBeInTheDocument();
    await userEvent.click(within(row).getByRole("button", { name: "Publish 1.5.0" }));
    await waitFor(() =>
      expect(api.updateRelease).toHaveBeenCalledWith("r-1", { status: "published" }),
    );
  });

  it("sets a channel's minimum version", async () => {
    vi.mocked(api.updateChannel).mockResolvedValue({
      channel: "stable",
      minimum_version: "1.4.0",
      download_url: "",
      updated_at: "2026-10-09T00:00:00Z",
    });
    renderAdmin(<ReleasesPanel />);
    const minimum = (await screen.findAllByLabelText("Oldest version that may sign in"))[0];
    if (!minimum) throw new Error("no minimum field");
    await userEvent.clear(minimum);
    await userEvent.type(minimum, "1.4.0");
    await userEvent.click(
      screen.getAllByRole("button", { name: "Save the channel" })[0] as HTMLElement,
    );
    await waitFor(() =>
      expect(api.updateChannel).toHaveBeenCalledWith("stable", {
        minimum_version: "1.4.0",
        download_url: "",
      }),
    );
  });

  it("adds a release as a draft", async () => {
    vi.mocked(api.createRelease).mockResolvedValue(RELEASE);
    renderAdmin(<ReleasesPanel />);
    await userEvent.click(await screen.findByRole("button", { name: "Add a release" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Version"), "1.6.0");
    await userEvent.type(
      within(dialog).getByLabelText(/Download address/),
      "https://downloads.example/a.zip",
    );
    await userEvent.type(within(dialog).getByLabelText(/minisign signature/), "sig");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add the release" }));
    await waitFor(() =>
      expect(api.createRelease).toHaveBeenCalledWith(
        expect.objectContaining({
          version: "1.6.0",
          channel: "stable",
          arch: "x64",
          executable_sha256: null,
        }),
      ),
    );
  });

  it("registers the program file's fingerprint, which a published release then keeps", async () => {
    const released: api.Release = {
      ...RELEASE,
      id: "r-2",
      version: "1.4.0",
      status: "published",
      executable_sha256: "a".repeat(64),
    };
    const registry = await api.getReleaseRegistry();
    vi.mocked(api.getReleaseRegistry).mockResolvedValue({
      ...registry,
      releases: [RELEASE, released],
    });
    vi.mocked(api.updateRelease).mockResolvedValue(RELEASE);
    renderAdmin(<ReleasesPanel />);
    const row = await screen.findByRole("row", { name: /1\.5\.0/ });
    expect(within(row).getByText("No fingerprint: this app can't be verified")).toBeVisible();
    const kept = screen.getByRole("row", { name: /1\.4\.0/ });
    expect(within(kept).queryByRole("button", { name: /Fingerprint/ })).toBeNull();
    await userEvent.click(within(row).getByRole("button", { name: "Fingerprint of 1.5.0" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Program file's SHA-256"), "b".repeat(64));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save the fingerprint" }));
    await waitFor(() =>
      expect(api.updateRelease).toHaveBeenCalledWith("r-1", {
        executable_sha256: "b".repeat(64),
      }),
    );
  });
});
