import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "@/data/api";
import { renderAdmin } from "@/test/render";
import { IdentitySettings } from "./identity-settings";

vi.mock("@/data/api", () => ({ apiClient: vi.fn() }));
vi.mock("./leave-guard", () => ({ LeaveGuard: () => null }));

function api(view: object) {
  const GET = vi.fn().mockResolvedValue({ data: view });
  const PUT = vi.fn(async (_path: string, { body }: { body: object }) => ({
    data: { ...view, ...body },
  }));
  vi.mocked(apiClient).mockReturnValue({ GET, PUT } as unknown as ReturnType<typeof apiClient>);
  return PUT;
}

beforeEach(() => vi.mocked(apiClient).mockReset());

describe("IdentitySettings", () => {
  it("is off until chosen, and leaves Aadhaar out unless that is chosen too", async () => {
    const PUT = api({ mode: "off", accept_aadhaar: false, can_encrypt: true });
    const user = userEvent.setup();
    renderAdmin(<IdentitySettings />);
    expect(await screen.findByRole("radio", { name: "Don't ask for photos" })).toBeChecked();
    expect(screen.queryByRole("switch")).toBeNull();
    await user.click(screen.getByRole("radio", { name: /one of their ID/ }));
    expect(screen.getByRole("switch", { name: /Aadhaar/ })).not.toBeChecked();
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(PUT).toHaveBeenCalledWith("/api/v1/organization/identity-check", {
        body: { mode: "photo_and_id", accept_aadhaar: false },
      }),
    );
  });

  it("can't be switched on where the photos couldn't be encrypted", async () => {
    api({ mode: "off", accept_aadhaar: false, can_encrypt: false });
    renderAdmin(<IdentitySettings />);
    expect(await screen.findByText(/HV_IDENTITY_PHOTOS_KEY/)).toBeVisible();
    expect(screen.getByRole("radio", { name: "A photo of the candidate" })).toBeDisabled();
    expect(screen.getByRole("radio", { name: "Don't ask for photos" })).toBeEnabled();
  });
});
