import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DEV_SESSIONS } from "@/auth/dev-sessions";
import { resolveSession } from "@/auth/session";
import { OrganizationMark } from "@/shell/brand-mark";
import { renderAdmin, renderWithIntl } from "@/test/render";
import { contrastWithWhite, getBranding, removeLogo, saveBranding, uploadLogo } from "./api";
import { acceptedLogo, BrandingPanel } from "./branding-panel";

vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  getBranding: vi.fn(),
  saveBranding: vi.fn(),
  uploadLogo: vi.fn(),
  removeLogo: vi.fn(),
}));

const BRANDING = {
  display_name: null,
  accent_color: null,
  logo_url: null,
  organization_name: "Acme",
  default_accent_color: "#4f46e5",
};

beforeEach(() => {
  vi.mocked(getBranding).mockResolvedValue(BRANDING);
  vi.mocked(saveBranding).mockImplementation(async (body) => ({ ...BRANDING, ...body }));
  vi.mocked(uploadLogo).mockResolvedValue({ ...BRANDING, logo_url: "/api/v1/branding/logos/ab" });
  vi.mocked(removeLogo).mockResolvedValue(BRANDING);
});

describe("BrandingPanel", () => {
  it("saves the name and an accent that carries white text, and refuses a light one", async () => {
    const user = userEvent.setup();
    renderAdmin(<BrandingPanel />);
    await user.type(await screen.findByLabelText("Name candidates see"), "Acme Careers");
    const accent = screen.getByLabelText("Accent colour");
    await user.type(accent, "#ffcc00");
    expect(screen.getByText(/reaches only 1\.\d:1/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Save name and accent" })).toBeDisabled();
    await user.clear(accent);
    await user.type(accent, "#0b6e4f");
    expect(screen.getByText("Acme Careers has invited you to an interview.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Save name and accent" }));
    expect(saveBranding).toHaveBeenCalledWith({
      display_name: "Acme Careers",
      accent_color: "#0b6e4f",
    });
  });

  it("uploads a logo of an accepted type and size, and refuses others before sending", async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderAdmin(<BrandingPanel />);
    const input = await screen.findByLabelText("Logo file");
    await user.upload(input, new File(["<svg/>"], "logo.svg", { type: "image/svg+xml" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose a PNG, JPEG or WebP image.");
    expect(uploadLogo).not.toHaveBeenCalled();
    await user.upload(input, new File([new Uint8Array(300_000)], "big.png", { type: "image/png" }));
    expect(screen.getByRole("alert")).toHaveTextContent("That image is over 256 KB.");
    const logo = new File([new Uint8Array(10)], "logo.png", { type: "image/png" });
    await user.upload(input, logo);
    expect(uploadLogo).toHaveBeenCalledWith(logo);
    await user.click(await screen.findByRole("button", { name: "Remove logo" }));
    expect(removeLogo).toHaveBeenCalled();
  });
});

describe("branding in the shell", () => {
  it("shows the organisation's logo and chosen name when it has a logo", () => {
    const session = {
      ...DEV_SESSIONS.org_admin,
      organization: {
        id: "o1",
        name: "Acme",
        displayName: "Acme Careers",
        logoUrl: "/api/v1/branding/logos/ab",
      },
    };
    const { container } = renderWithIntl(
      <OrganizationMark session={session} collapsed={false} fallback="Hirevion" />,
    );
    expect(screen.getByText("Acme Careers")).toBeVisible();
    expect(container.querySelector("img")?.getAttribute("src")).toBe("/api/v1/branding/logos/ab");
  });

  it("keeps Hirevion's mark without a logo", () => {
    renderWithIntl(
      <OrganizationMark session={DEV_SESSIONS.org_admin} collapsed={false} fallback="Hirevion" />,
    );
    expect(screen.getByText("Hirevion")).toBeVisible();
  });

  it("reads the organisation's branding from the API's session", async () => {
    const body = {
      user: { id: "u", name: "Asha", email: "a@x.test" },
      organization: {
        id: "o1",
        name: "Acme",
        display_name: "Acme Careers",
        accent_color: "#0b6e4f",
        logo_url: null,
      },
      roles: ["org_admin"],
      custom_roles: [],
      permissions: [],
    };
    const fetcher = vi.fn(async () => new Response(JSON.stringify(body), { status: 200 }));
    const session = await resolveSession({ hv_session: "x" }, {}, fetcher as typeof fetch);
    expect(session?.organization).toEqual({
      id: "o1",
      name: "Acme",
      displayName: "Acme Careers",
      logoUrl: null,
    });
  });
});

describe("acceptedLogo", () => {
  it("goes by the reported type, or by the name when there is none", () => {
    expect(acceptedLogo({ type: "image/png", name: "a.png" })).toBe(true);
    expect(acceptedLogo({ type: "image/svg+xml", name: "a.png" })).toBe(false);
    expect(acceptedLogo({ type: "", name: "logo.webp" })).toBe(true);
    expect(acceptedLogo({ type: "", name: "logo.jfif" })).toBe(true);
    expect(acceptedLogo({ type: "", name: "logo.svg" })).toBe(false);
  });
});

describe("contrastWithWhite", () => {
  it("matches the API's rule", () => {
    expect(contrastWithWhite("#000000")).toBeCloseTo(21);
    expect(contrastWithWhite("#4f46e5")).toBeGreaterThan(4.5);
    expect(contrastWithWhite("#ffcc00")).toBeLessThan(4.5);
    expect(contrastWithWhite("green")).toBeNull();
  });
});
