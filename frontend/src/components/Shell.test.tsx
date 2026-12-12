/** The frame around every screen: side bar by role, collapse, breadcrumb, case finder, user menu. Data is SYNTHETIC. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setCsrfToken } from "../api/client";
import { clearPrefs, readPref } from "../lib/prefs";
import { CASE, demoUser, renderApp, stubApi } from "../test/stub";
import { breadcrumb, navGroups } from "./Shell";

const CASES = [
  { id: 1, label: "SYNTHETIC CASE", court: "Sessions Court (synthetic)", notes: null, created_at: "2026-11-30T21:26:09+05:30", books: 1, pages: 12, reports: 1, open_issues: 0, created_by: "reviewer", fir_numbers: "116/02", police_stations: null, files_finished: 0, files_processing: 0, files_failed: 0, last_activity: null },
  { id: 2, label: "SECOND SYNTHETIC CASE", court: null, notes: null, created_at: "2026-11-30T21:26:09+05:30", books: 0, pages: 0, reports: 0, open_issues: 0, created_by: "reviewer", fir_numbers: null, police_stations: null, files_finished: 0, files_processing: 0, files_failed: 0, last_activity: null },
];

describe("navigation model", () => {
  it("gives the Administration group to an administrator only", () => {
    const labels = (admin: boolean) => navGroups(admin).flatMap((g) => g.items.map((i) => i.label));
    expect(labels(false)).toEqual(["Overview", "Ask ALIP", "Processing", "Cases", "Law table", "Help"]);
    expect(labels(true)).toEqual(["Overview", "Ask ALIP", "Processing", "Cases", "Law table", "Help", "Users", "Case members", "Audit log"]);
  });

  it("works out the breadcrumb from the address", () => {
    expect(breadcrumb("/", null)).toEqual([{ label: "Overview" }]);
    expect(breadcrumb("/cases", null)).toEqual([{ label: "Cases" }]);
    expect(breadcrumb("/cases/7", "ALPHA")).toEqual([{ label: "Cases", to: "/cases" }, { label: "ALPHA", to: "/cases/7" }]);
    expect(breadcrumb("/cases/7/register", "ALPHA").map((c) => c.label)).toEqual(["Cases", "ALPHA", "Tally"]);
    expect(breadcrumb("/cases/7/parts/accused", null).map((c) => c.label)).toEqual(["Cases", "Case 7", "Parts", "Accused"]);
    expect(breadcrumb("/cases/7/books/3/pages/12", "ALPHA").map((c) => c.label)).toEqual(["Cases", "ALPHA", "Pages", "File page 12"]);
    expect(breadcrumb("/cases/7/books/3/spans", "ALPHA").map((c) => c.label)).toEqual(["Cases", "ALPHA", "Spans"]);
    expect(breadcrumb("/law", null)).toEqual([{ label: "Law table" }]);
  });
});

describe("the shell", () => {
  beforeEach(() => {
    setCsrfToken(null);
    clearPrefs();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("a reader sees Overview, Cases, Law table and Help; an administrator also sees the administration links", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /cases": CASES });
    const first = renderApp("/cases");
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual(["Overview", "Ask ALIP", "Processing", "Cases", "Law table", "Help"]);
    expect(within(nav).getByRole("link", { name: "Cases" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Overview" })).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("link", { name: "Skip to the main content" })).toHaveAttribute("href", "#main");
    first.unmount();

    stubApi({ "GET /auth/me": { user: demoUser("administrator"), csrf_token: "t" }, "GET /cases": CASES });
    renderApp("/cases");
    const adminNav = await screen.findByRole("navigation", { name: "Main" });
    expect(within(adminNav).getByRole("link", { name: "Users" })).toHaveAttribute("href", "/admin?tab=users");
    expect(within(adminNav).getByRole("link", { name: "Audit log" })).toHaveAttribute("href", "/admin?tab=audit");
  });

  it("folds the side bar down to icons, keeps the links reachable by name, and remembers it", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /cases": CASES });
    const u = userEvent.setup();
    const first = renderApp("/cases");
    const toggle = await screen.findByRole("button", { name: "Collapse the side bar" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    await u.click(toggle);
    expect(first.container.querySelector(".app")).toHaveClass("is-collapsed");
    expect(screen.getByRole("button", { name: "Expand the side bar" })).toHaveAttribute("aria-pressed", "true");
    expect(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Law table" })).toHaveAttribute("title", "Law table");
    expect(readPref("sidebar.collapsed", false)).toBe(true);
    first.unmount();

    const second = renderApp("/cases");
    await screen.findByRole("button", { name: "Expand the side bar" });
    expect(second.container.querySelector(".app")).toHaveClass("is-collapsed");
  });

  it("shows the breadcrumb and the tabs of a case, with the open screen marked", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /cases/1": CASE, "GET /cases/1/seizures": [], "GET /cases/1/supplied": [] });
    renderApp("/cases/1/seizures");
    const crumbs = await screen.findByRole("navigation", { name: "Where you are" });
    await waitFor(() => expect(crumbs).toHaveTextContent("SYNTHETIC CASE"));
    expect(within(crumbs).getByRole("link", { name: "Cases" })).toHaveAttribute("href", "/cases");
    expect(within(crumbs).getByText("Seizure list")).toHaveAttribute("aria-current", "page");
    const tabs = screen.getByRole("navigation", { name: "Screens of this case" });
    expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(["Overview", "Upload", "Completeness", "Index", "Pages", "Spans", "Status board", "Issues", "Parts", "Merged charge sheets", "People and places", "Seizure list", "Tally", "Conflicts", "Search"]);
    expect(within(tabs).getByRole("link", { name: "Seizure list" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "Tally" })).toHaveAttribute("href", "/cases/1/register");
    // a reader has no Upload button in the case header
    expect(screen.getAllByRole("link", { name: "Upload" })).toHaveLength(1);
  });

  it("the case finder lists the cases that match and opens the chosen one from the keyboard", async () => {
    stubApi({ "GET /auth/me": { user: demoUser("reader"), csrf_token: "t" }, "GET /cases": CASES, "GET /cases/2": { ...CASE, id: 2, label: "SECOND SYNTHETIC CASE", reports: [] } });
    const u = userEvent.setup();
    renderApp("/help");
    const box = await screen.findByRole("combobox", { name: "Go to a case" });
    await u.click(box);
    expect(await screen.findAllByRole("option")).toHaveLength(2);
    await u.type(box, "116/02");
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(["SYNTHETIC CASEFIR 116/02 · Sessions Court (synthetic)"]);
    await u.clear(box);
    await u.type(box, "second");
    await u.keyboard("{Enter}");
    expect(await screen.findByRole("heading", { name: "Case overview" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Where you are" })).toHaveTextContent("SECOND SYNTHETIC CASE");
  });

  it("the user menu shows the name and role, and signs out", async () => {
    const calls = stubApi({ "GET /auth/me": { user: demoUser("reviewer"), csrf_token: "csrf-9" }, "GET /cases": CASES, "POST /auth/logout": { status: "ok" } });
    const u = userEvent.setup();
    renderApp("/cases");
    const button = await screen.findByRole("button", { name: "Your account: Demo User, reviewer" });
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
    await u.click(button);
    const menu = screen.getByRole("group", { name: "Your account" });
    expect(menu).toHaveTextContent("Signed in as u · reviewer");
    expect(within(menu).getByRole("link", { name: "Change password" })).toHaveAttribute("href", "/change-password");
    await u.click(within(menu).getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(calls.find((c) => c.path.endsWith("/auth/logout"))?.headers["X-CSRF-Token"]).toBe("csrf-9");
  });
});
