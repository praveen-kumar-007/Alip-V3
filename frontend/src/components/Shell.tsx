/** The frame around every screen: the side bar, the top bar with the breadcrumb, the case finder and the user menu. */
import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useState, type KeyboardEvent, type ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { CaseListItem } from "../api/types";
import { useAuth } from "../auth";
import { fieldLabel, initials } from "../lib/format";
import { readPref, writePref } from "../lib/prefs";
import { BrandMark, Icon, type IconName } from "./icons";
import { useProcessing } from "./Progress";
import { usePopup } from "./usePopup";

// ---------------------------------------------------------------- navigation model
export interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  /** Active only on exactly this address. */
  end?: boolean;
}

export interface NavGroup {
  title: string;
  items: NavItem[];
}

/** The side bar. The Administration group exists only for an administrator. */
export function navGroups(isAdmin: boolean): NavGroup[] {
  const groups: NavGroup[] = [
    {
      title: "Work",
      items: [
        { to: "/", label: "Overview", icon: "overview", end: true },
        { to: "/ask", label: "Ask ALIP", icon: "chat" },
        { to: "/processing", label: "Processing", icon: "activity" },
        { to: "/cases", label: "Cases", icon: "cases" },
      ],
    },
    {
      title: "Reference",
      items: [
        { to: "/law", label: "Law table", icon: "law" },
        { to: "/help", label: "Help", icon: "help" },
      ],
    },
  ];
  if (isAdmin) {
    groups.push({
      title: "Administration",
      items: [
        { to: "/admin?tab=users", label: "Users", icon: "users" },
        { to: "/admin?tab=members", label: "Case members", icon: "members" },
        { to: "/admin?tab=audit", label: "Audit log", icon: "audit" },
      ],
    });
  }
  return groups;
}

/** The screens of one case, in the order the work is done. Shown as tabs under the case header. */
export const CASE_SCREENS: { to: string; label: string; end?: boolean }[] = [
  { to: "", label: "Overview", end: true },
  { to: "upload", label: "Upload" },
  { to: "completeness", label: "Completeness" },
  { to: "index", label: "Index" },
  { to: "pages", label: "Pages" },
  { to: "spans", label: "Spans" },
  { to: "status", label: "Status board" },
  { to: "issues", label: "Issues" },
  { to: "parts", label: "Parts" },
  { to: "merged", label: "Merged charge sheets" },
  { to: "people", label: "People and places" },
  { to: "seizures", label: "Seizure list" },
  { to: "register", label: "Tally" },
  { to: "conflicts", label: "Conflicts" },
  { to: "search", label: "Search" },
];

export interface Crumb {
  label: string;
  to?: string;
}

const TOP_SCREENS: Record<string, string> = { ask: "Ask ALIP", processing: "Processing", cases: "Cases", law: "Law table", help: "Help", admin: "Administration", "change-password": "Change password" };

/** The trail shown in the top bar, worked out from the address alone (plus the label of the open case). */
export function breadcrumb(pathname: string, caseLabel: string | null): Crumb[] {
  const parts = pathname.split("/").filter(Boolean);
  if (parts.length === 0) return [{ label: "Overview" }];
  const [first, id, screen, ...rest] = parts;
  if (first !== "cases") return [{ label: TOP_SCREENS[first ?? ""] ?? "Not found" }];
  if (!id) return [{ label: "Cases" }];
  const base = `/cases/${id}`;
  const crumbs: Crumb[] = [{ label: "Cases", to: "/cases" }, { label: caseLabel ?? `Case ${id}`, to: base }];
  if (!screen) return crumbs;
  if (screen === "books") {
    const kind = rest[1] === "spans" ? "spans" : "pages";
    crumbs.push({ label: kind === "spans" ? "Spans" : "Pages", to: `${base}/${kind}` });
    if (kind === "pages" && rest[2]) crumbs.push({ label: `File page ${rest[2]}` });
    return crumbs;
  }
  const known = CASE_SCREENS.find((s) => s.to === screen);
  crumbs.push({ label: known?.label ?? fieldLabel(screen), to: rest.length > 0 ? `${base}/${screen}` : undefined });
  if (screen === "parts" && rest[0]) crumbs.push({ label: rest[0] === "header-sources" ? "Header sources" : fieldLabel(rest[0]) });
  return crumbs;
}

// ---------------------------------------------------------------- shell
export function AppShell({ children }: { children: ReactNode }) {
  const { isAdmin } = useAuth();
  const location = useLocation();
  const [collapsed, setCollapsed] = useState(() => readPref<boolean>("sidebar.collapsed", false));
  const [navOpen, setNavOpen] = useState(false);
  // how many jobs are running or queued: shown beside "Processing" on every screen
  const summary = useProcessing().data?.summary;
  const working = summary ? summary.running + summary.queued : 0;

  // on a small screen the side bar is a drawer: it closes when a screen is chosen
  useEffect(() => setNavOpen(false), [location.pathname, location.search]);

  function toggle() {
    setCollapsed((c) => {
      writePref("sidebar.collapsed", !c);
      return !c;
    });
  }

  return (
    <div className={`app${collapsed ? " is-collapsed" : ""}${navOpen ? " nav-open" : ""}`}>
      <a className="skip-link" href="#main">
        Skip to the main content
      </a>
      <aside className="sidebar" aria-label="Side bar">
        <Link to="/" className="brand" aria-label="ALIP v3, overview">
          <BrandMark />
          <span className="brand-text">
            <span className="brand-name">ALIP</span>
            <span className="brand-sub">Charge sheet analysis · v3</span>
          </span>
        </Link>
        <nav className="sidebar-scroll" aria-label="Main">
          {navGroups(isAdmin).map((g) => (
            <div className="nav-group" key={g.title}>
              <p className="nav-group-title">{g.title}</p>
              <ul className="nav-list">
                {g.items.map((item) => (
                  <li key={item.to}>
                    <SideLink item={item} collapsed={collapsed} badge={item.to === "/processing" ? working : 0} />
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <button type="button" className="sidebar-toggle" aria-pressed={collapsed} aria-label={collapsed ? "Expand the side bar" : "Collapse the side bar"} onClick={toggle}>
            <Icon name={collapsed ? "expand" : "collapse"} />
            <span className="nav-label">Collapse</span>
          </button>
        </div>
      </aside>
      <button type="button" className="nav-backdrop" aria-label="Close the menu" tabIndex={navOpen ? 0 : -1} onClick={() => setNavOpen(false)} />
      <div className="app-main">
        <TopBar onMenu={() => setNavOpen(true)} />
        {children}
      </div>
    </div>
  );
}

function SideLink({ item, collapsed, badge = 0 }: { item: NavItem; collapsed: boolean; badge?: number }) {
  const location = useLocation();
  const [path = "", query] = item.to.split("?");
  // two links may share a path and differ in "?tab=": the tab decides which one is the current screen
  const tab = query ? new URLSearchParams(query).get("tab") : null;
  const tabNow = new URLSearchParams(location.search).get("tab") ?? "users";
  const onPath = item.end ? location.pathname === path : location.pathname === path || location.pathname.startsWith(`${path}/`);
  const active = onPath && (!tab || tab === tabNow);
  return (
    <Link to={item.to} title={collapsed ? item.label : undefined} className={`nav-link${active ? " active" : ""}`} aria-current={active ? "page" : undefined}>
      <Icon name={item.icon} large />
      <span className="nav-label">{item.label}</span>
      {badge > 0 && (
        <>
          {" "}
          <span className="nav-badge">
            <span className="tnum">{badge}</span> <span className="sr-only">running or queued</span>
          </span>
        </>
      )}
    </Link>
  );
}

// ---------------------------------------------------------------- top bar
function TopBar({ onMenu }: { onMenu: () => void }) {
  const location = useLocation();
  const match = /^\/cases\/(\d+)/.exec(location.pathname);
  const caseId = match ? Number(match[1]) : null;
  // the same question the case screen asks: one request, one cached answer, shared
  const open = useQuery({ queryKey: ["case", caseId], queryFn: () => ep.getCase(caseId as number), enabled: caseId !== null });
  const crumbs = breadcrumb(location.pathname, open.data?.label ?? null);

  return (
    <header className="topbar">
      <button type="button" className="btn btn-icon topbar-menu" aria-label="Open the menu" onClick={onMenu}>
        <Icon name="menu" large />
      </button>
      <nav className="breadcrumb" aria-label="Where you are">
        <ol>
          {crumbs.map((c, n) => (
            <li key={`${n}-${c.label}`}>
              {n > 0 && <Icon name="chevronRight" />}
              {c.to && n < crumbs.length - 1 ? <Link to={c.to}>{c.label}</Link> : <span aria-current={n === crumbs.length - 1 ? "page" : undefined}>{c.label}</span>}
            </li>
          ))}
        </ol>
      </nav>
      <div className="topbar-tools">
        <CaseJump />
        <Link className="btn btn-quiet" to="/help">
          <Icon name="help" /> <span className="topbar-help-label">Help</span>
        </Link>
        <UserMenu />
      </div>
    </header>
  );
}

/** Words of the case that the finder looks in. Only what GET /cases returns. */
function haystack(c: CaseListItem): string {
  return [c.label, c.court, c.fir_numbers, c.police_stations, c.notes].filter(Boolean).join(" ").toLowerCase();
}

/** "Go to case": type part of a label, FIR number, court or police station; arrows and Enter choose. */
export function CaseJump() {
  const navigate = useNavigate();
  const listId = useId();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const cases = useQuery({ queryKey: ["cases"], queryFn: ep.listCases, enabled: open });
  const words = text.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (cases.data ?? []).filter((c) => words.every((w) => haystack(c).includes(w))).slice(0, 8);

  function go(c: CaseListItem) {
    setOpen(false);
    setText("");
    navigate(`/cases/${c.id}`);
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Escape") {
      setOpen(false);
      return;
    }
    if (!open) {
      if (e.key === "ArrowDown") setOpen(true);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => Math.min(matches.length - 1, a + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(0, a - 1));
    } else if (e.key === "Enter") {
      const chosen = matches[active];
      if (chosen) go(chosen);
    }
  }

  return (
    <div className="jump">
      <Icon name="search" />
      <input
        type="search"
        role="combobox"
        aria-label="Go to a case"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && matches[active] ? `${listId}-${matches[active].id}` : undefined}
        placeholder="Go to a case…"
        autoComplete="off"
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setActive(0);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
      />
      {open && (
        <ul className="jump-list" role="listbox" id={listId} aria-label="Cases">
          {cases.isPending && <li className="jump-note">Loading the cases…</li>}
          {cases.isError && <li className="jump-note">The cases could not be loaded.</li>}
          {cases.data && matches.length === 0 && <li className="jump-note">{cases.data.length === 0 ? "No case is open to you yet." : "No case matches."}</li>}
          {matches.map((c, n) => (
            <li
              key={c.id}
              id={`${listId}-${c.id}`}
              role="option"
              aria-selected={n === active}
              onMouseEnter={() => setActive(n)}
              onMouseDown={(e) => {
                e.preventDefault(); // keep the focus in the box until the screen changes
                go(c);
              }}
            >
              {c.label}
              {(c.fir_numbers || c.court) && <span className="jump-sub">{[c.fir_numbers ? `FIR ${c.fir_numbers}` : null, c.court].filter(Boolean).join(" · ")}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function UserMenu() {
  const { user, signOut } = useAuth();
  const popup = usePopup<HTMLDivElement>();
  const location = useLocation();
  const { setOpen } = popup;
  useEffect(() => setOpen(false), [location.pathname, setOpen]);
  if (!user) return null;
  return (
    <div className="menu-wrap" ref={popup.ref}>
      <button type="button" className="user-button" aria-expanded={popup.open} aria-haspopup="true" aria-label={`Your account: ${user.full_name}, ${user.role}`} onClick={() => popup.setOpen(!popup.open)}>
        <span className="avatar" aria-hidden="true">
          {initials(user.full_name)}
        </span>
        <span className="user-text">
          <span className="user-name">{user.full_name}</span>
          <span className="user-role">{user.role}</span>
        </span>
        <Icon name="chevronDown" />
      </button>
      {popup.open && (
        <div className="menu" role="group" aria-label="Your account">
          <div className="menu-head">
            <strong>{user.full_name}</strong>
            <span className="user-role">
              Signed in as {user.username} · {user.role}
            </span>
          </div>
          <Link className="menu-item" to="/change-password">
            <Icon name="key" /> Change password
          </Link>
          <button type="button" className="menu-item" onClick={() => void signOut()}>
            <Icon name="signOut" /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}
