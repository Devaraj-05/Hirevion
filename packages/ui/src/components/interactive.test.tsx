import { zodResolver } from "@hookform/resolvers/zod";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { renderToString } from "react-dom/server";
import { useForm } from "react-hook-form";
import { describe, expect, it, vi } from "vitest";
import { z } from "zod";
import { Button } from "./button";
import { CommandPalette } from "./command-palette";
import { Dialog, DialogContent, DialogTrigger } from "./dialog";
import { Form, FormField, SubmitButton } from "./form";
import { Input } from "./input";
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
      <SubmitButton>{"Continue"}</SubmitButton>
    </Form>
  );
}

describe("Form", () => {
  it("can't put its fields in the address before React hydrates", () => {
    const page = document.createElement("div");
    page.innerHTML = renderToString(<SignUp onSubmit={vi.fn()} />);
    expect(page.querySelector("form")).toHaveAttribute("method", "post");
    // Enter needs an enabled default button, so this stops both ways to submit.
    expect(within(page).getByRole("button", { name: "Continue" })).toBeDisabled();
  });

  it("lets the visitor submit once hydrated", () => {
    render(<SignUp onSubmit={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Continue" })).toBeEnabled();
  });
});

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
