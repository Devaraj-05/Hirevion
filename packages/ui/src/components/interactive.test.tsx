import { zodResolver } from "@hookform/resolvers/zod";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { describe, expect, it, vi } from "vitest";
import { z } from "zod";
import { Button } from "./button";
import { CommandPalette } from "./command-palette";
import { Dialog, DialogContent, DialogTrigger } from "./dialog";
import { Form, FormField } from "./form";
import { Input } from "./input";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "./menus";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./tabs";

const schema = z.object({ email: z.email("Enter a valid email address") });

function SignUp({ onSubmit }: { onSubmit: (values: z.infer<typeof schema>) => void }) {
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { email: "" },
  });
  return (
    <Form form={form} onSubmit={onSubmit}>
      <FormField
        control={form.control}
        name="email"
        label="Work email"
        description="We send the invitation here."
        render={(field) => <Input {...field} />}
      />
      <Button type="submit">{"Continue"}</Button>
    </Form>
  );
}

describe("FormField", () => {
  it("labels the control and describes it", () => {
    render(<SignUp onSubmit={vi.fn()} />);
    const input = screen.getByLabelText("Work email");
    expect(input).toHaveAccessibleDescription("We send the invitation here.");
    expect(input).toHaveAttribute("aria-invalid", "false");
  });

  it("shows the zod message after submit and links it to the control", async () => {
    const onSubmit = vi.fn();
    render(<SignUp onSubmit={onSubmit} />);
    await userEvent.type(screen.getByLabelText("Work email"), "not-an-email");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    const input = screen.getByLabelText("Work email");
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a valid email address");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription(/Enter a valid email address/);
    expect(onSubmit).not.toHaveBeenCalled();
  });
});

describe("Dialog", () => {
  it("traps focus and returns it to the trigger", async () => {
    render(
      <Dialog>
        <DialogTrigger asChild>
          <Button>{"Invite"}</Button>
        </DialogTrigger>
        <DialogContent
          title="Invite a recruiter"
          description="They get an email."
          closeLabel="Close"
        >
          <Input aria-label="Email" />
        </DialogContent>
      </Dialog>,
    );
    const trigger = screen.getByRole("button", { name: "Invite" });
    await userEvent.click(trigger);
    const dialog = screen.getByRole("dialog", { name: "Invite a recruiter" });
    expect(dialog).toHaveAccessibleDescription("They get an email.");
    for (let i = 0; i < 4; i++) {
      await userEvent.tab();
      expect(dialog).toContainElement(document.activeElement as HTMLElement);
    }
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
});

describe("Dialog height", () => {
  it("keeps a tall dialog inside the window, scrolling its content", () => {
    render(
      <Dialog open>
        <DialogContent title="Schedule interviews" closeLabel="Close">
          <Input aria-label="Email" />
        </DialogContent>
      </Dialog>,
    );
    // jsdom has no layout, so the limits are checked as the classes that set them.
    const dialog = screen.getByRole("dialog", { name: "Schedule interviews" });
    expect(dialog).toHaveClass("max-h-[calc(100dvh-2rem)]", "overflow-y-auto");
  });
});

describe("Tabs", () => {
  it("move with the arrow keys", async () => {
    render(
      <Tabs defaultValue="open">
        <TabsList label="Job status">
          <TabsTrigger value="open">{"Open"}</TabsTrigger>
          <TabsTrigger value="closed">{"Closed"}</TabsTrigger>
        </TabsList>
        <TabsContent value="open">{"Open jobs"}</TabsContent>
        <TabsContent value="closed">{"Closed jobs"}</TabsContent>
      </Tabs>,
    );
    await userEvent.click(screen.getByRole("tab", { name: "Open" }));
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Closed" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveTextContent("Closed jobs");
  });
});

describe("CommandPalette", () => {
  it("filters items and runs the chosen one", async () => {
    const goJobs = vi.fn();
    const goCandidates = vi.fn();
    render(
      <CommandPalette
        open
        onOpenChange={vi.fn()}
        label="Go to"
        placeholder="Search pages"
        emptyLabel="Nothing found"
        groups={[
          {
            heading: "Pages",
            items: [
              { id: "jobs", label: "Jobs", onSelect: goJobs },
              { id: "candidates", label: "Candidates", onSelect: goCandidates },
            ],
          },
        ]}
      />,
    );
    const dialog = screen.getByRole("dialog", { name: "Go to" });
    await userEvent.type(within(dialog).getByPlaceholderText("Search pages"), "cand");
    expect(within(dialog).queryByText("Jobs")).not.toBeInTheDocument();
    await userEvent.keyboard("{Enter}");
    expect(goCandidates).toHaveBeenCalledOnce();
    expect(goJobs).not.toHaveBeenCalled();
  });

  // It has no Radix trigger (a shortcut or any button opens it), so it must remember the focus.
  it("returns focus to where it was when it closes", async () => {
    const user = userEvent.setup();
    function Harness() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <Button onClick={() => setOpen(true)}>Search</Button>
          <CommandPalette
            open={open}
            onOpenChange={setOpen}
            label="Go to"
            placeholder="Search pages"
            emptyLabel="Nothing found"
            groups={[]}
          />
        </>
      );
    }
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: "Search" }));
    expect(screen.getByRole("dialog", { name: "Go to" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Search" })).toHaveFocus();
  });
});

describe("Tabs", () => {
  it("hides a kept (force-mounted) panel while another tab is open", async () => {
    const { Tabs, TabsContent, TabsList, TabsTrigger } = await import("./tabs");
    const user = userEvent.setup();
    render(
      <Tabs defaultValue="details">
        <TabsList label="Job">
          <TabsTrigger value="details">Details</TabsTrigger>
          <TabsTrigger value="description">Description</TabsTrigger>
        </TabsList>
        <TabsContent value="details" forceMount>
          <label>
            Title <input />
          </label>
        </TabsContent>
        <TabsContent value="description" forceMount>
          <label>
            Title <input />
          </label>
        </TabsContent>
      </Tabs>,
    );
    await user.click(screen.getByRole("tab", { name: "Description" }));
    const panels = screen.getAllByRole("tabpanel", { hidden: true });
    const details = panels.find((panel) => panel.dataset.state === "inactive");
    expect(details).toBeDefined();
    // Radix renders a kept panel without `hidden`; the class keeps it off screen (Tailwind).
    expect(details?.className).toContain("data-[state=inactive]:hidden");
  });
});

describe("Dialog without a trigger", () => {
  /** Opened from state, as most dialogs in the apps are. */
  function Opened({ removes = false }: { removes?: boolean }) {
    const [open, setOpen] = useState(false);
    const [there, setThere] = useState(true);
    return (
      <main tabIndex={-1}>
        {there ? (
          <Button onClick={() => setOpen(true)}>Delete</Button>
        ) : (
          <p>Nothing is left here.</p>
        )}
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogContent title="Delete it?" closeLabel="Close">
            <Button
              autoFocus
              onClick={() => {
                if (removes) setThere(false);
                setOpen(false);
              }}
            >
              Yes
            </Button>
          </DialogContent>
        </Dialog>
      </main>
    );
  }

  it("gives the focus back to the button that opened it", async () => {
    const user = userEvent.setup();
    render(<Opened />);
    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByRole("button", { name: "Yes" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Delete" })).toHaveFocus();
  });

  it("gives it to the page's content when that button is gone", async () => {
    const user = userEvent.setup();
    render(<Opened removes />);
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Yes" }));
    expect(screen.getByText("Nothing is left here.")).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveFocus();
  });

  it("gives it to the button of the menu it was chosen from", async () => {
    const user = userEvent.setup();
    function FromMenu() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <DropdownMenu>
            <DropdownMenuTrigger>More</DropdownMenuTrigger>
            <DropdownMenuContent>
              <DropdownMenuItem onSelect={() => setOpen(true)}>Rename</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogContent title="Rename" closeLabel="Close" />
          </Dialog>
        </>
      );
    }
    render(<FromMenu />);
    await user.click(screen.getByRole("button", { name: "More" }));
    await user.click(screen.getByRole("menuitem", { name: "Rename" }));
    expect(screen.getByRole("dialog", { name: "Rename" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "More" })).toHaveFocus();
  });
});
