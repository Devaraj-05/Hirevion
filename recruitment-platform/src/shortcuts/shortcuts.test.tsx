import { Button, Dialog, DialogContent, Input } from "@hirevion/ui";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { GroupedTable } from "@/ui/grouped-table";
import { Shortcuts } from "./shortcuts";
import { useShortcut } from "./use-shortcut";

const PEOPLE = ["Asha Rao", "Ravi Kumar", "Meera Iyer"];

function List({ onKey, hidden = false }: { onKey?: (name: string) => void; hidden?: boolean }) {
  return (
    <div hidden={hidden}>
      <GroupedTable
        caption="People"
        columns={[
          {
            id: "tick",
            header: "Tick",
            cell: (name) => <input type="checkbox" aria-label={name} />,
          },
          { id: "name", header: "Name", cell: (name) => <a href={`#${name}`}>{name}</a> },
        ]}
        rows={PEOPLE}
        getRowId={(name) => name}
        {...(onKey ? { rowKeys: { x: onKey } } : {})}
      />
    </div>
  );
}

function Page({ children }: { children: React.ReactNode }) {
  const [help, setHelp] = useState(false);
  return (
    <>
      <main id="main">{children}</main>
      <Shortcuts help={help} onHelp={setHelp} />
    </>
  );
}

const link = (name: string) => screen.getByRole("link", { name });

describe("Shortcuts", () => {
  it("moves the focus from row to row with J and K, and stops at the ends", async () => {
    const user = userEvent.setup();
    renderWithIntl(
      <Page>
        <List hidden />
        <List />
      </Page>,
    );
    await user.keyboard("j");
    expect(link("Asha Rao")).toHaveFocus();
    await user.keyboard("jj");
    expect(link("Meera Iyer")).toHaveFocus();
    await user.keyboard("j");
    expect(link("Meera Iyer")).toHaveFocus();
    await user.keyboard("k");
    expect(link("Ravi Kumar")).toHaveFocus();
  });

  it("gives a row's own keys the row that has the focus", async () => {
    const user = userEvent.setup();
    const onKey = vi.fn();
    renderWithIntl(
      <Page>
        <List onKey={onKey} />
      </Page>,
    );
    await user.keyboard("x");
    expect(onKey).not.toHaveBeenCalled();
    await user.keyboard("jjx");
    expect(onKey).toHaveBeenCalledExactlyOnceWith("Ravi Kumar");
  });

  it("presses the button that names the key, unless it is disabled or hidden", async () => {
    const user = userEvent.setup();
    const next = vi.fn();
    const never = vi.fn();
    renderWithIntl(
      <Page>
        <div hidden>
          <Button aria-keyshortcuts="S" onClick={never}>
            Hidden
          </Button>
        </div>
        <Button aria-keyshortcuts="R" disabled onClick={never}>
          Reject
        </Button>
        <Button aria-keyshortcuts="J" onClick={next}>
          Next
        </Button>
        <List />
      </Page>,
    );
    await user.keyboard("jsr");
    expect(next).toHaveBeenCalledTimes(1);
    expect(never).not.toHaveBeenCalled();
  });

  it("leaves typing, other keys' combinations and anything under a dialog alone", async () => {
    const user = userEvent.setup();
    const below = vi.fn();
    const inside = vi.fn();
    const typed = vi.fn();
    function Both() {
      const [open, setOpen] = useState(false);
      useShortcut("s", below);
      return (
        <>
          <Input aria-label="Reason" onChange={(event) => typed(event.target.value)} />
          <Button aria-keyshortcuts="R" onClick={below}>
            Reject
          </Button>
          <Button onClick={() => setOpen(true)}>Open</Button>
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogContent title="Asha" closeLabel="Close">
              <Button aria-keyshortcuts="J" onClick={inside}>
                Next
              </Button>
            </DialogContent>
          </Dialog>
        </>
      );
    }
    renderWithIntl(
      <Page>
        <Both />
      </Page>,
    );
    await user.type(screen.getByRole("textbox", { name: "Reason" }), "rs?");
    expect(typed).toHaveBeenLastCalledWith("rs?");
    expect(below).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Open" }));
    await screen.findByRole("dialog", { name: "Asha" });
    await user.keyboard("rsj");
    expect(below).not.toHaveBeenCalled();
    expect(inside).toHaveBeenCalledTimes(1);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.keyboard("{Control>}r{/Control}{Alt>}s{/Alt}");
    expect(below).not.toHaveBeenCalled();
    await user.keyboard("rs");
    expect(below).toHaveBeenCalledTimes(2);
  });

  it("lists the keys with ?, and can be turned off for good", async () => {
    const user = userEvent.setup();
    const { unmount } = renderWithIntl(
      <Page>
        <List />
      </Page>,
    );
    await user.keyboard("?");
    const help = await screen.findByRole("dialog", { name: "Keyboard shortcuts" });
    expect(help).toHaveTextContent("Next row");
    expect(help).toHaveTextContent("Shortlist or select");
    const single = within(help).getByRole("switch", { name: "Single-key shortcuts" });
    expect(single).toBeChecked();
    await user.click(single);
    expect(single).not.toBeChecked();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    act(() => (document.activeElement as HTMLElement | null)?.blur());
    await user.keyboard("j?");
    expect(link("Asha Rao")).not.toHaveFocus();
    expect(screen.queryByRole("dialog")).toBeNull();
    unmount();

    renderWithIntl(
      <Page>
        <List />
      </Page>,
    );
    await user.keyboard("j");
    expect(link("Asha Rao")).not.toHaveFocus();
  });
});
