import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  type CareersSettings as Careers,
  getCareersSettings,
  saveCareersSettings,
} from "@/careers/admin-api";
import { renderAdmin } from "@/test/render";
import { CareersSettings } from "./careers-settings";

vi.mock("@/careers/admin-api", async (original) => ({
  ...(await original<typeof import("@/careers/admin-api")>()),
  getCareersSettings: vi.fn(),
  saveCareersSettings: vi.fn(),
}));

const URL_ = "https://candidate.hirevion.localhost/careers/acme";
const SETTINGS: Careers = {
  slug: "acme",
  enabled: false,
  intro: "",
  privacy_url: null,
  saved: false,
  url: URL_,
  jobs_shown: 0,
};

beforeEach(() => {
  vi.mocked(getCareersSettings).mockReset().mockResolvedValue(SETTINGS);
  vi.mocked(saveCareersSettings)
    .mockReset()
    .mockImplementation(
      async (body) => ({ ...SETTINGS, ...body, saved: true, jobs_shown: 2 }) as Careers,
    );
});

describe("the careers page's settings", () => {
  it("switch the page on and then give its links", async () => {
    const user = userEvent.setup();
    renderAdmin(<CareersSettings />);
    expect(await screen.findByLabelText("Address")).toHaveValue("acme");
    expect(screen.queryByText("Share it")).toBeNull();
    await user.click(screen.getByRole("switch", { name: "Show the careers page" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(saveCareersSettings).toHaveBeenCalledWith({
        enabled: true,
        slug: "acme",
        intro: "",
        privacy_url: null,
      }),
    );
    expect(await screen.findByText("2 jobs are on the page.")).toBeVisible();
    expect(screen.getByLabelText("Page address")).toHaveValue(URL_);
    expect(screen.getByLabelText("Link for your website")).toHaveValue(
      `<a href="${URL_}">See our open jobs</a>`,
    );
  });

  it("refuse an address that can't be one, before asking", async () => {
    const user = userEvent.setup();
    renderAdmin(<CareersSettings />);
    const slug = await screen.findByLabelText("Address");
    await user.clear(slug);
    await user.type(slug, "Acme Jobs");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(slug).toBeInvalid();
    expect(saveCareersSettings).not.toHaveBeenCalled();
  });
});
