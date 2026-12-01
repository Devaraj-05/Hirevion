import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  createPlatformRule,
  listCategories,
  listPlatformRules,
  saveCategory,
} from "@/admin/proctoring/api";
import { renderAdmin } from "@/test/render";
import { CatalogPanel } from "./catalog-panel";

vi.mock("@/admin/proctoring/api", async (original) => ({
  ...(await original<typeof import("@/admin/proctoring/api")>()),
  listCategories: vi.fn(),
  saveCategory: vi.fn(),
  listPlatformRules: vi.fn(),
  createPlatformRule: vi.fn(),
  deletePlatformRule: vi.fn(),
}));

const CATEGORY = {
  key: "messaging",
  name: "Messaging",
  description: "",
  severity: "WARNING",
  created_at: "2026-10-11T00:00:00Z",
};

beforeEach(() => {
  vi.mocked(listCategories).mockResolvedValue([CATEGORY]);
  vi.mocked(saveCategory).mockResolvedValue(CATEGORY);
  vi.mocked(listPlatformRules).mockResolvedValue([]);
  vi.mocked(createPlatformRule).mockResolvedValue({
    id: "r-9",
    platform: true,
    action: "block",
    match: "publisher",
    value: "Chat Corp",
    label: "",
    category: "messaging",
    conditions: [],
    enabled: true,
  });
});

describe("CatalogPanel", () => {
  it("changes what a category's hit weighs and adds a category", async () => {
    const user = userEvent.setup();
    renderAdmin(<CatalogPanel />);
    await user.selectOptions(
      await screen.findByLabelText("What a hit in Messaging weighs"),
      "CRITICAL",
    );
    expect(saveCategory).toHaveBeenLastCalledWith({
      key: "messaging",
      name: "Messaging",
      description: "",
      severity: "CRITICAL",
    });
    await user.type(screen.getByLabelText("Key"), "note_takers");
    await user.type(screen.getByLabelText("Name"), "Note takers");
    await user.click(screen.getByRole("button", { name: "Add category" }));
    expect(saveCategory).toHaveBeenLastCalledWith({
      key: "note_takers",
      name: "Note takers",
      description: "",
      severity: "WARNING",
    });
  });

  it("adds a rule every organisation inherits", async () => {
    const user = userEvent.setup();
    renderAdmin(<CatalogPanel />);
    await screen.findByLabelText("What a hit in Messaging weighs");
    await user.type(screen.getByLabelText("Value"), "Chat Corp");
    await user.click(screen.getByRole("button", { name: "Add rule" }));
    // The categories loaded after the form: the first one is the category, not an empty one.
    expect(createPlatformRule).toHaveBeenCalledWith(
      expect.objectContaining({
        action: "block",
        match: "publisher",
        value: "Chat Corp",
        category: "messaging",
      }),
    );
  });
});
