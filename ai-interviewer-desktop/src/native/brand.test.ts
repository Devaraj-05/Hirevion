import { describe, expect, it } from "vitest";
import { organizationLabel, organizationLogo } from "./brand";
import type { Organization } from "./commands";

const base: Organization = { id: "o", name: "Acme Pvt Ltd", support_email: null };

describe("organization branding", () => {
  it("names the organisation as candidates see it", () => {
    expect(organizationLabel(base)).toBe("Acme Pvt Ltd");
    expect(
      organizationLabel({
        ...base,
        brand: { name: "Acme Careers", accent_color: "#0b6e4f", logo_url: null },
      }),
    ).toBe("Acme Careers");
  });

  it("shows only the data image the app made", () => {
    expect(organizationLogo(base)).toBeNull();
    expect(organizationLogo({ ...base, logo_data: "data:image/png;base64,iVBORw0KGgo=" })).toBe(
      "data:image/png;base64,iVBORw0KGgo=",
    );
    expect(organizationLogo({ ...base, logo_data: "https://evil.example/x.png" })).toBeNull();
    expect(
      organizationLogo({ ...base, logo_data: "data:image/svg+xml;base64,PHN2Zz4=" }),
    ).toBeNull();
  });
});
