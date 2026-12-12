/** The small shared pieces: provenance badges, tabs, the typed confirmation, toasts. Data is SYNTHETIC. */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { fieldLabel, initials, sourceOf } from "../lib/format";
import { Confirmed, Dash, Source, Tabs, Val } from "./kit";
import { ToastProvider, useToast } from "./Toast";
import { TypedConfirmDialog } from "./ui";

describe("provenance", () => {
  it("tells a rule, the language model and a person apart, in words", () => {
    expect(sourceOf("rule:accused_from_col_11")).toEqual({ kind: "rule", detail: "accused_from_col_11" });
    expect(sourceOf("llm:synthetic-model")).toEqual({ kind: "model", detail: "synthetic-model" });
    expect(sourceOf("reviewer")).toEqual({ kind: "person", detail: "reviewer" });
    expect(sourceOf(null)).toBeNull();
    render(
      <>
        <Source by="rule:accused_from_col_11" />
        <Source by="llm:synthetic-model" />
        <Source by="reviewer" />
      </>,
    );
    expect(screen.getByText("Rule")).toHaveClass("badge-neutral");
    expect(screen.getByText("Language model")).toHaveClass("badge-ai");
    expect(screen.getByText("Language model")).toHaveAttribute("title", expect.stringContaining("A suggestion until a person confirms it."));
    expect(screen.getByText("reviewer")).toHaveClass("badge-info");
  });

  it("a row nobody confirmed says so; a confirmed row names the person", () => {
    render(
      <>
        <Confirmed by={null} />
        <Confirmed by="reviewer" />
      </>,
    );
    expect(screen.getByText("not confirmed")).toHaveClass("badge-pending");
    expect(screen.getByText("reviewer")).toHaveClass("badge-ok");
  });

  it("an empty value is a dash that is read out as “not stated”", () => {
    const { container } = render(
      <>
        <Val>{null}</Val>
        <Val>{""}</Val>
        <Val>{0}</Val>
        <Dash />
      </>,
    );
    expect(screen.getAllByText("not stated")).toHaveLength(3);
    expect(container).toHaveTextContent("0");
    expect(container.textContent).not.toMatch(/null|undefined/);
  });

  it("turns a database name into a heading a lawyer can read", () => {
    expect(fieldLabel("father_name")).toBe("Father name");
    expect(fieldLabel("fir_no")).toBe("FIR no.");
    expect(fieldLabel("is_absconding")).toBe("Absconding");
    expect(fieldLabel("io_name")).toBe("IO name");
    expect(initials("Demo Reviewer")).toBe("DR");
    expect(initials("")).toBe("?");
  });
});

describe("Tabs", () => {
  function Demo() {
    const [tab, setTab] = useState<"a" | "b" | "c">("a");
    return (
      <>
        <Tabs label="Demo" active={tab} onChange={setTab} tabs={[{ id: "a", label: "First" }, { id: "b", label: "Second", count: 3 }, { id: "c", label: "Third" }]} />
        <p>showing {tab}</p>
      </>
    );
  }

  it("marks the open tab, moves with the arrow keys and wraps round", async () => {
    const u = userEvent.setup();
    render(<Demo />);
    const first = screen.getByRole("tab", { name: "First" });
    expect(first).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Second 3" })).toHaveAttribute("tabindex", "-1");
    first.focus();
    await u.keyboard("{ArrowRight}");
    expect(screen.getByText("showing b")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Second 3" })).toHaveFocus();
    await u.keyboard("{End}");
    expect(screen.getByText("showing c")).toBeInTheDocument();
    await u.keyboard("{ArrowRight}");
    expect(screen.getByText("showing a")).toBeInTheDocument();
    await u.click(screen.getByRole("tab", { name: "Third" }));
    expect(screen.getByText("showing c")).toBeInTheDocument();
  });
});

describe("TypedConfirmDialog", () => {
  it("keeps the delete button off until the exact words are typed, then sends those words", async () => {
    const u = userEvent.setup();
    const onConfirm = vi.fn(() => Promise.resolve());
    const onClose = vi.fn();
    render(
      <TypedConfirmDialog title="Delete the file “synthetic.pdf”" phrase="synthetic.pdf" what="the file name" confirmLabel="Delete the file" onConfirm={onConfirm} onClose={onClose}>
        <p>It cannot be undone.</p>
      </TypedConfirmDialog>,
    );
    const button = screen.getByRole("button", { name: "Delete the file" });
    const box = screen.getByLabelText(/Type the file name exactly to confirm/);
    expect(box).toHaveFocus();
    expect(button).toBeDisabled();
    await u.type(box, "Synthetic.pdf");
    expect(button).toBeDisabled();
    expect(screen.getByText(/This does not match yet/)).toBeInTheDocument();
    await u.keyboard("{Enter}");
    expect(onConfirm).not.toHaveBeenCalled();
    await u.clear(box);
    await u.type(box, "synthetic.pdf");
    expect(button).toBeEnabled();
    await u.click(button);
    expect(onConfirm).toHaveBeenCalledWith("synthetic.pdf");
    await vi.waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("shows the server's refusal inside the dialog and stays open", async () => {
    const u = userEvent.setup();
    const onClose = vi.fn();
    render(<TypedConfirmDialog title="Delete" phrase="X" what="the label" confirmLabel="Delete it" onConfirm={() => Promise.reject(new Error("A supplementary upload depends on it."))} onClose={onClose} />);
    await u.type(screen.getByLabelText(/Type the label exactly/), "X");
    await u.click(screen.getByRole("button", { name: "Delete it" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("A supplementary upload depends on it.");
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe("Toast", () => {
  function Demo() {
    const toast = useToast();
    return (
      <button type="button" onClick={() => toast("Span confirmed")}>
        go
      </button>
    );
  }

  it("announces a short message that can be closed, and does nothing outside a provider", async () => {
    const u = userEvent.setup();
    const { unmount } = render(
      <ToastProvider>
        <Demo />
      </ToastProvider>,
    );
    await u.click(screen.getByRole("button", { name: "go" }));
    expect(screen.getByRole("status")).toHaveTextContent("Span confirmed");
    await u.click(screen.getByRole("button", { name: "Close this message" }));
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    unmount();
    render(<Demo />);
    await u.click(screen.getByRole("button", { name: "go" }));
    expect(screen.queryByText("Span confirmed")).toBeNull();
  });
});
