import { ApiProblem } from "@hirevion/api-client";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { ResumePreview } from "./resume-preview";

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getResumePreview: vi.fn(),
}));

const IMAGE = "data:image/jpeg;base64,/9j/";

function preview(overrides: Partial<api.ResumePreview> = {}): api.ResumePreview {
  return {
    document_id: "d-1",
    filename: "asha.pdf",
    content_type: "application/pdf",
    candidate: { id: "c-1", name: "Asha Rao" },
    page_count: 4,
    pages: [1, 2, 3].map((number) => ({ number, image: IMAGE })),
    next_page: 4,
    text: "Asha Rao\nPython",
    ...overrides,
  };
}

function refused(code: string): ApiProblem {
  return new ApiProblem({ type: "about:blank", title: "No", status: 409, code });
}

beforeEach(() => {
  vi.mocked(api.getResumePreview).mockReset();
});

describe("ResumePreview", () => {
  it("shows a resume's pages, more when asked, and its words", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getResumePreview)
      .mockResolvedValueOnce(preview())
      .mockResolvedValueOnce(preview({ pages: [{ number: 4, image: IMAGE }], next_page: null }));
    renderAdmin(<ResumePreview documentId="d-1" onClose={() => {}} />);
    const sheet = await screen.findByRole("dialog", { name: "Asha Rao's resume" });
    expect(within(sheet).getAllByRole("img")).toHaveLength(3);
    await user.click(within(sheet).getByRole("button", { name: "Show more pages" }));
    const last = await within(sheet).findByRole("img", { name: /Page 4 of 4/ });
    expect(last).toHaveAttribute("src", IMAGE);
    expect(vi.mocked(api.getResumePreview).mock.calls).toEqual([
      ["d-1", 1],
      ["d-1", 4],
    ]);
    expect(within(sheet).queryByRole("button", { name: "Show more pages" })).toBeNull();
    await user.click(within(sheet).getByRole("button", { name: "Text" }));
    expect(within(sheet).getByRole("region", { name: "Resume text" })).toHaveTextContent("Python");
    expect(within(sheet).getByRole("link", { name: "Download the original" })).toHaveAttribute(
      "href",
      "/api/v1/documents/d-1/download",
    );
  });

  it("never runs or frames what the file says", async () => {
    vi.mocked(api.getResumePreview).mockResolvedValue(
      preview({
        content_type: "text/html",
        page_count: 0,
        pages: [],
        next_page: null,
        text: '<img src=x onerror="alert(1)"><script>alert(1)</script>',
      }),
    );
    renderAdmin(<ResumePreview documentId="d-1" onClose={() => {}} />);
    const text = await screen.findByRole("region", { name: "Resume text" });
    expect(text).toHaveTextContent("<script>alert(1)</script>");
    expect(document.querySelector("iframe, object, embed, script, [onerror]")).toBeNull();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("says when pages couldn't be drawn, or there is nothing to show", async () => {
    vi.mocked(api.getResumePreview).mockResolvedValueOnce(
      preview({ pages: [], page_count: 0, next_page: null }),
    );
    const { unmount } = renderAdmin(<ResumePreview documentId="d-1" onClose={() => {}} />);
    expect(await screen.findByRole("note")).toHaveTextContent("The pages couldn't be shown");
    unmount();
    vi.mocked(api.getResumePreview).mockResolvedValueOnce(
      preview({ pages: [], page_count: 0, next_page: null, text: null }),
    );
    renderAdmin(<ResumePreview documentId="d-1" onClose={() => {}} />);
    expect(await screen.findByText(/There's no preview of this file/)).toBeInTheDocument();
  });

  it.each([
    ["quarantined", /flagged as unsafe/],
    ["not-scanned", /hasn't been checked for viruses/],
    ["file-changed", /changed after it was checked/],
    ["document-not-found", /isn't here any more/],
  ])("says why a file can't be opened: %s", async (code, words) => {
    vi.mocked(api.getResumePreview).mockRejectedValue(refused(code));
    renderAdmin(<ResumePreview documentId="d-1" name="Asha Rao" onClose={() => {}} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(words);
    expect(screen.queryByRole("link")).toBeNull();
    expect(api.getResumePreview).toHaveBeenCalledTimes(1);
  });

  it("offers to try again after a failure", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getResumePreview)
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce(preview());
    renderAdmin(<ResumePreview documentId="d-1" onClose={() => {}} />);
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findAllByRole("img")).toHaveLength(3);
  });
});
