import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { brandLook, PortalBrand } from "./brand";

const SHA = "a".repeat(64);

describe("PortalBrand", () => {
  it("shows the organisation's logo and name once signed in", () => {
    const { container } = render(
      <PortalBrand
        brand={{
          name: "Acme Careers",
          accent_color: "#0b6e4f",
          logo_url: `/api/v1/branding/logos/${SHA}`,
        }}
        fallback="Hirevion"
      />,
    );
    expect(screen.getByText("Acme Careers")).toBeVisible();
    expect(container.querySelector("img")?.getAttribute("src")).toBe(
      `/api/v1/branding/logos/${SHA}`,
    );
    expect(screen.queryByText("Hirevion")).toBeNull();
  });

  it("shows Hirevion's name before sign-in, and no image without a logo", () => {
    const { container } = render(<PortalBrand brand={null} fallback="Hirevion" />);
    expect(screen.getByText("Hirevion")).toBeVisible();
    expect(container.querySelector("img")).toBeNull();
  });
});

describe("brandLook", () => {
  it("drops a logo or accent the API wouldn't give", () => {
    expect(
      brandLook({ name: "Acme", accent_color: "red", logo_url: "https://tracker.example/x.png" }),
    ).toEqual({ logo: null, accent: null });
    expect(brandLook(null)).toEqual({ logo: null, accent: null });
  });
});
