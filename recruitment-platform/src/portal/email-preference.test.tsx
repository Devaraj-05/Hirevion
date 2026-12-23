import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { changeEmailPreference } from "./api";
import { EmailPreference } from "./email-preference";

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  changeEmailPreference: vi.fn(),
}));

beforeEach(() => vi.mocked(changeEmailPreference).mockReset());

describe("EmailPreference", () => {
  it("stops a company's emails on the press, not on opening the page, and takes it back", async () => {
    const user = userEvent.setup();
    vi.mocked(changeEmailPreference)
      .mockResolvedValueOnce({ company: "Acme", stopped: true })
      .mockResolvedValueOnce({ company: "Acme", stopped: false });
    renderWithIntl(<EmailPreference token="tok" initial={{ company: "Acme", stopped: false }} />);
    expect(changeEmailPreference).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: /Stop/ }));
    expect(changeEmailPreference).toHaveBeenLastCalledWith("tok", "stop");
    expect(await screen.findByRole("status")).toHaveTextContent("Acme");
    await user.click(screen.getByRole("button"));
    expect(changeEmailPreference).toHaveBeenLastCalledWith("tok", "resume");
  });

  it("says when it didn't work, and when the link isn't known", async () => {
    vi.mocked(changeEmailPreference).mockResolvedValue(null);
    const { unmount } = renderWithIntl(
      <EmailPreference token="tok" initial={{ company: "Acme", stopped: false }} />,
    );
    await userEvent.click(screen.getByRole("button"));
    expect(await screen.findByRole("alert")).toBeVisible();
    unmount();
    renderWithIntl(<EmailPreference token="tok" initial={null} />);
    expect(screen.queryByRole("button")).toBeNull();
  });
});
