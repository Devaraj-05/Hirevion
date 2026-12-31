import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import AuthLayout from "./layout";

vi.mock("next-intl/server", () => ({ getTranslations: async () => () => "Hirevion" }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

describe("the sign-in pages", () => {
  it("open with the product's mark beside its name", async () => {
    renderWithIntl(await AuthLayout({ children: <h1>Sign in</h1> }));
    const header = screen.getByRole("banner");
    expect(header).toHaveTextContent("Hirevion");
    expect(header.querySelector("svg[viewBox='0 0 24 24'] circle")).toBeInTheDocument();
  });
});
