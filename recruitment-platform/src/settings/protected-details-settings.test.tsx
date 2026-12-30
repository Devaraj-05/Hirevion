import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/fairness/api";
import { renderAdmin } from "@/test/render";
import { ProtectedDetailsSettings } from "./protected-details-settings";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@/fairness/api", async (original) => ({
  ...(await original<typeof api>()),
  getProtectedSettings: vi.fn(),
  saveProtectedSettings: vi.fn(),
}));

const OFF: api.ProtectedSettings = {
  enabled: false,
  country: "IN",
  questions: ["sex"],
  least_group: 10,
  keep_days: 730,
  advice_confirmed_at: null,
  advice_confirmed_by: null,
  advice_note: null,
  countries: [
    { country: "IN", questions: ["sex", "age_band", "disability", "caste_category"] },
    { country: "US", questions: ["sex", "race_ethnicity", "age_band", "disability", "veteran"] },
    { country: "other", questions: ["sex", "age_band", "disability"] },
  ],
  ready: true,
};
const ON: api.ProtectedSettings = {
  ...OFF,
  enabled: true,
  advice_confirmed_at: "2026-12-20T10:00:00Z",
  advice_confirmed_by: "Meera Iyer",
};

beforeEach(() => {
  vi.mocked(api.getProtectedSettings).mockReset().mockResolvedValue(OFF);
  vi.mocked(api.saveProtectedSettings).mockReset().mockResolvedValue(ON);
});

describe("asking candidates for fairness details", () => {
  it("is off, and can't be switched on before legal advice is confirmed", async () => {
    renderAdmin(<ProtectedDetailsSettings />);
    const ask = await screen.findByRole("switch", { name: "Ask candidates for these details" });
    expect(ask).not.toBeChecked();
    await userEvent.click(ask);
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(api.saveProtectedSettings).not.toHaveBeenCalled();
    expect(screen.getByText("Confirm this before you switch it on.")).toBeVisible();
    await userEvent.click(screen.getByRole("checkbox", { name: /we took legal advice.*India/ }));
    await userEvent.type(screen.getByLabelText(/Who gave the advice/), "Our counsel, December");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(api.saveProtectedSettings).toHaveBeenCalledWith({
        enabled: true,
        country: "IN",
        questions: ["sex"],
        least_group: 10,
        keep_days: 730,
        advice_taken: true,
        advice_note: "Our counsel, December",
      }),
    );
    expect(await screen.findByText(/Meera Iyer confirmed on 20 December 2026/)).toBeVisible();
  });

  it("follows the country, and asks for the advice again when it changes", async () => {
    vi.mocked(api.getProtectedSettings).mockResolvedValue(ON);
    renderAdmin(<ProtectedDetailsSettings />);
    expect(await screen.findByRole("checkbox", { name: "Category" })).toBeVisible();
    expect(screen.queryByRole("checkbox", { name: "Race and ethnicity" })).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Country the questions follow"), "US");
    expect(screen.queryByRole("checkbox", { name: "Category" })).toBeNull();
    expect(screen.getByRole("checkbox", { name: "Race and ethnicity" })).toBeVisible();
    expect(screen.getByRole("checkbox", { name: /legal advice.*United States/ })).not.toBeChecked();
  });

  it("won't go below a group of five", async () => {
    vi.mocked(api.getProtectedSettings).mockResolvedValue(ON);
    renderAdmin(<ProtectedDetailsSettings />);
    const least = await screen.findByLabelText("Smallest group shown");
    await userEvent.clear(least);
    await userEvent.type(least, "4");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(screen.getByText("Enter a whole number from 5 to 100.")).toBeVisible();
    expect(api.saveProtectedSettings).not.toHaveBeenCalled();
  });

  it("says when the server has no key for the answers", async () => {
    vi.mocked(api.getProtectedSettings).mockResolvedValue({ ...OFF, ready: false });
    renderAdmin(<ProtectedDetailsSettings />);
    expect(await screen.findByRole("alert")).toHaveTextContent("no key");
    expect(screen.getByRole("switch", { name: /Ask candidates/ })).toBeDisabled();
  });
});
