import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PortalBrand } from "./brand";

describe("PortalBrand", () => {
  it("shows the organisation's logo and name once signed in", () => {
    const { container } = render(
      <PortalBrand
        brand={{
          name: "Acme Careers",
          accent_color: "#0b6e4f",
          logo_url: "/api/v1/branding/logos/ab",
        }}
        fallback="Hirevion"
      />,
    );
    expect(screen.getByText("Acme Careers")).toBeVisible();
    expect(container.querySelector("img")?.getAttribute("src")).toBe("/api/v1/branding/logos/ab");
    expect(screen.queryByText("Hirevion")).toBeNull();
  });

  it("shows Hirevion's name before sign-in, and no image without a logo", () => {
    const { container } = render(<PortalBrand brand={null} fallback="Hirevion" />);
    expect(screen.getByText("Hirevion")).toBeVisible();
    expect(container.querySelector("img")).toBeNull();
  });
});
