import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { BoardCell, BoardCode, BoardReport } from "../api/types";
import { citation, pageRange, parseBox } from "../lib/format";
import { diffWords } from "./DiffView";
import { SpanOverlay } from "./PageViewer";
import { StatusBadge, statusLabel } from "./StatusBadge";
import { moveFocus, StatusGrid } from "./StatusGrid";
import { ActionDialog, Dialog, ErrorNote, PageLink } from "./ui";

describe("StatusBadge", () => {
  const NINE = ["PRESENT", "PARTIAL", "ERROR", "LATE", "MISSING", "NA", "MISFILED", "NOT_REPEATED", "COPY_ONLY"];

  it("shows every status as a word, with a tone class as an addition", () => {
    for (const s of NINE) {
      const { unmount } = render(<StatusBadge status={s} />);
      const badge = screen.getByText(s.replace(/_/g, " "));
      expect(badge.className).toMatch(/badge-(ok|warn|bad|info|violet|neutral)/);
      unmount();
    }
  });

  it("gives PRESENT, MISSING and PARTIAL different tones", () => {
    render(
      <>
        <StatusBadge status="PRESENT" />
        <StatusBadge status="MISSING" />
        <StatusBadge status="PARTIAL" />
      </>,
    );
    expect(screen.getByText("PRESENT")).toHaveClass("badge-ok");
    expect(screen.getByText("MISSING")).toHaveClass("badge-bad");
    expect(screen.getByText("PARTIAL")).toHaveClass("badge-warn");
  });

  it("an undecided cell says “to decide”, never MISSING", () => {
    render(<StatusBadge status={null} />);
    expect(screen.getByText("to decide")).toHaveClass("badge-pending");
    expect(screen.queryByText(/missing/i)).toBeNull();
    expect(statusLabel(undefined)).toBe("to decide");
  });
});

describe("StatusGrid keyboard navigation", () => {
  const codes: BoardCode[] = [
    { code: "M01", name: "Forwarding report", part_nos: [1], in_form_column: false },
    { code: "M02", name: "Final report form", part_nos: [2], in_form_column: false },
    { code: "M03", name: "Index", part_nos: [3], in_form_column: false },
  ];
  const reports: BoardReport[] = [
    { id: 1, label: "CS 116/02", report_type: "original", report_date: "2002-12-10", known_from_summary_only: false },
    { id: 2, label: "Suppl. 1", report_type: "supplementary", report_date: null, known_from_summary_only: false },
  ];
  const cells: BoardCell[] = [
    { charge_sheet_id: 1, code: "M01", status: "PRESENT", other_charge_sheet_id: null, other_label: null, note: null, suggested_by: "rule:status_from_span", confirmed_by: null, spans: [] },
  ];

  function setup() {
    const onOpen = vi.fn();
    render(<StatusGrid codes={codes} reports={reports} cells={cells} onOpen={onOpen} />);
    return { onOpen, grid: screen.getByRole("grid"), cellsEls: screen.getAllByRole("gridcell") };
  }

  it("is a grid with exactly one cell in the tab order (roving tabindex)", () => {
    const { cellsEls } = setup();
    expect(cellsEls).toHaveLength(6);
    expect(cellsEls.filter((c) => c.tabIndex === 0)).toHaveLength(1);
    expect(cellsEls[0]).toHaveAttribute("tabindex", "0");
  });

  it("shows the status in words in each cell; an empty cell says “to decide”", () => {
    const { cellsEls } = setup();
    expect(within(cellsEls[0]!).getByText("PRESENT")).toBeInTheDocument();
    expect(within(cellsEls[1]!).getByText("to decide")).toBeInTheDocument();
    expect(cellsEls[1]).toHaveAccessibleName("M01 Forwarding report, Suppl. 1: to decide");
    expect(screen.queryByText("MISSING")).toBeNull();
  });

  it("moves the focus with the arrow keys and stops at the edges", async () => {
    const user = userEvent.setup();
    const { cellsEls } = setup();
    act(() => cellsEls[0]!.focus());
    await user.keyboard("{ArrowRight}");
    expect(cellsEls[1]).toHaveFocus();
    await user.keyboard("{ArrowRight}"); // already in the last column
    expect(cellsEls[1]).toHaveFocus();
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(cellsEls[5]).toHaveFocus();
    await user.keyboard("{ArrowDown}"); // already in the last row
    expect(cellsEls[5]).toHaveFocus();
    await user.keyboard("{ArrowLeft}{ArrowUp}");
    expect(cellsEls[2]).toHaveFocus();
    expect(cellsEls[2]).toHaveAttribute("tabindex", "0");
    expect(cellsEls[0]).toHaveAttribute("tabindex", "-1");
    await user.keyboard("{End}");
    expect(cellsEls[3]).toHaveFocus();
    await user.keyboard("{Control>}{Home}{/Control}");
    expect(cellsEls[0]).toHaveFocus();
  });

  it("opens the focused cell with Enter and with Space", async () => {
    const user = userEvent.setup();
    const { onOpen, cellsEls } = setup();
    act(() => cellsEls[0]!.focus());
    await user.keyboard("{Enter}");
    expect(onOpen).toHaveBeenLastCalledWith(codes[0], reports[0], cells[0]);
    await user.keyboard("{ArrowDown}{ArrowRight} ");
    expect(onOpen).toHaveBeenLastCalledWith(codes[1], reports[1], null);
  });

  it("moveFocus is bounded by the grid", () => {
    expect(moveFocus({ row: 0, col: 0 }, "ArrowUp", 33, 2)).toEqual({ row: 0, col: 0 });
    expect(moveFocus({ row: 32, col: 1 }, "ArrowDown", 33, 2)).toEqual({ row: 32, col: 1 });
    expect(moveFocus({ row: 5, col: 0 }, "PageDown", 33, 2)).toEqual({ row: 15, col: 0 });
    expect(moveFocus({ row: 5, col: 1 }, "End", 33, 2, true)).toEqual({ row: 32, col: 1 });
    expect(moveFocus({ row: 5, col: 1 }, "a", 33, 2)).toEqual({ row: 5, col: 1 });
  });
});

describe("citations", () => {
  it("formats a citation as (file name, p. N) with the FILE page", () => {
    expect(citation("synthetic-bundle.pdf", 7)).toBe("(synthetic-bundle.pdf, p. 7)");
  });

  it("never invents a page: a missing page is said to be not recorded", () => {
    expect(citation("synthetic-bundle.pdf", null)).toBe("(synthetic-bundle.pdf, page not recorded)");
    expect(pageRange(null, null)).toBe("page not recorded");
    expect(pageRange(3, 4)).toBe("file pp. 3-4");
    expect(pageRange(9, 9)).toBe("file p. 9");
  });

  it("PageLink links a page to the page viewer, and shows words when there is no page", () => {
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <PageLink caseId={1} bookId={2} page={7} fileName="a.pdf" />
        <PageLink caseId={1} bookId={2} page={3} end={4} />
        <PageLink caseId={1} bookId={2} page={null} />
      </MemoryRouter>,
    );
    expect(screen.getByRole("link", { name: "(a.pdf, p. 7)" })).toHaveAttribute("href", "/cases/1/books/2/pages/7");
    expect(screen.getByRole("link", { name: "file pp. 3-4" })).toHaveAttribute("href", "/cases/1/books/2/pages/3");
    expect(screen.getByText("page not recorded")).toBeInTheDocument();
    expect(screen.getAllByRole("link")).toHaveLength(2);
  });
});

describe("ErrorNote", () => {
  it("shows the server's reason and names the database rule", () => {
    render(<ErrorNote error={new ApiError(409, "MISFILED must name the other charge sheet", "segment_status_check")} />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("MISFILED must name the other charge sheet");
    expect(alert).toHaveTextContent("Rule: segment_status_check");
  });

  it("shows no rule line when the server gave none, and shows the request id when given", () => {
    render(<ErrorNote error={new ApiError(500, "The server could not complete the request.", null, "req-9")} />);
    expect(screen.getByRole("alert")).toHaveTextContent("req-9");
    expect(screen.queryByText(/Rule:/)).toBeNull();
  });
});

describe("text from the papers is data", () => {
  it("renders markup found in a paper as plain text", () => {
    const hostile = '<img src=x onerror="alert(1)"><script>alert(2)</script>';
    const { container } = render(<ErrorNote error={new ApiError(409, hostile)} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent(hostile);
  });
});

describe("page overlay boxes", () => {
  it("parses x,y,w,h fractions and refuses anything else", () => {
    expect(parseBox("0.3228,0.0810,0.0617,0.0180")).toEqual({ x: 0.3228, y: 0.081, w: 0.0617, h: 0.018 });
    expect(parseBox(null)).toBeNull();
    expect(parseBox("1,2,3")).toBeNull();
    expect(parseBox("0.1,0.1,abc,0.1")).toBeNull();
    expect(parseBox("0.1,0.1,5,0.1")).toBeNull();
    expect(parseBox("url(javascript:1),0,0,0")).toBeNull();
  });

  it("draws one rectangle per valid box, marks digit boxes, and reports hover", () => {
    const onHover = vi.fn();
    const { container } = render(
      <SpanOverlay
        activeId={2}
        onHover={onHover}
        boxes={[
          { id: 1, wordBox: "0.1,0.2,0.3,0.05", digit: true, label: "" },
          { id: 2, wordBox: "0.5,0.5,0.1,0.02", digit: false, label: "" },
          { id: 3, wordBox: "nonsense", digit: true, label: "" },
        ]}
      />,
    );
    const boxes = container.querySelectorAll<HTMLElement>(".overlay-box");
    expect(boxes).toHaveLength(2);
    expect(boxes[0]!.style.left).toBe("10%");
    expect(boxes[0]!.style.top).toBe("20%");
    expect(boxes[0]).toHaveClass("overlay-digit");
    expect(boxes[1]).toHaveClass("overlay-active");
    fireEvent.mouseEnter(boxes[0]!);
    expect(onHover).toHaveBeenLastCalledWith(1);
    fireEvent.mouseLeave(boxes[0]!);
    expect(onHover).toHaveBeenLastCalledWith(null);
  });
});

describe("diffWords", () => {
  it("marks only the words that differ", () => {
    const d = diffWords("Cheque No. 984100 dated 19/03/2002", "Cheque No. 984106 dated 19/03/2002");
    expect(d.left.filter((t) => t.changed).map((t) => t.text)).toEqual(["984100"]);
    expect(d.right.filter((t) => t.changed).map((t) => t.text)).toEqual(["984106"]);
    expect(d.left.map((t) => t.text).join("")).toBe("Cheque No. 984100 dated 19/03/2002");
  });
});

describe("dialogs", () => {
  it("closes on Escape, keeps the focus inside, and returns it afterwards", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    function Host({ open }: { open: boolean }) {
      return (
        <div>
          <button type="button">outside</button>
          {open && (
            <Dialog title="A dialog" onClose={onClose}>
              <button type="button">first</button>
              <button type="button">last</button>
            </Dialog>
          )}
        </div>
      );
    }
    const outside = () => screen.getByRole("button", { name: "outside" });
    const { rerender } = render(<Host open={false} />);
    outside().focus();
    rerender(<Host open />);
    const dialog = screen.getByRole("dialog", { name: "A dialog" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog.contains(document.activeElement)).toBe(true);
    for (let i = 0; i < 6; i++) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    await user.tab({ shift: true });
    expect(dialog.contains(document.activeElement)).toBe(true);
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
    rerender(<Host open={false} />);
    expect(outside()).toHaveFocus();
  });

  it("an action that needs a note cannot be confirmed without one, and shows the server's refusal", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn().mockRejectedValue(new ApiError(409, "Other records rest on this span.", "foreign_key"));
    const onClose = vi.fn();
    render(
      <ActionDialog title="Reopen" noteLabel="Reason" noteRequired noteMin={3} confirmLabel="Reopen it" onConfirm={onConfirm} onClose={onClose} />,
    );
    const button = screen.getByRole("button", { name: "Reopen it" });
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText(/Reason/), "ab");
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText(/Reason/), "c");
    expect(button).toBeEnabled();
    await user.click(button);
    expect(onConfirm).toHaveBeenCalledWith("abc");
    expect(await screen.findByRole("alert")).toHaveTextContent("Rule: foreign_key");
    expect(onClose).not.toHaveBeenCalled();
  });
});
