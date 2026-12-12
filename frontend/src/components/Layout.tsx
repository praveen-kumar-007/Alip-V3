import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, NavLink, Outlet, useLocation, useOutletContext, useParams } from "react-router-dom";
import * as ep from "../api/endpoints";
import type { CaseDetail } from "../api/types";
import { useAuth } from "../auth";
import { formatDate } from "../lib/format";
import { Icon } from "./icons";
import { EmptyState } from "./kit";
import { AppShell, CASE_SCREENS } from "./Shell";
import { ErrorNote, Loading } from "./ui";

/** Everything behind the sign-in. A user who must change their password sees only that screen. */
export function RequireAuth() {
  const { phase, user } = useAuth();
  const location = useLocation();
  if (phase === "loading") return <Loading what="Checking your sign-in" />;
  if (phase === "out" || !user) return <Navigate to="/signin" replace state={{ from: location.pathname + location.search }} />;
  if (user.must_change_password && location.pathname !== "/change-password") return <Navigate to="/change-password" replace />;
  return (
    <AppShell>
      <Outlet />
    </AppShell>
  );
}

export function PlainMain() {
  return (
    <main id="main" className="main" tabIndex={-1}>
      <Outlet />
    </main>
  );
}

export interface CaseContext {
  caseId: number;
  caseData: CaseDetail;
}

export function useCase() {
  return useOutletContext<CaseContext>();
}

function distinct(values: (string | null)[]): string | null {
  const set = Array.from(new Set(values.filter((v): v is string => Boolean(v && v.trim()))));
  return set.length > 0 ? set.join(", ") : null;
}

/** The band at the top of every screen of a case: what case this is, and the tabs to its screens. */
function CaseHeader({ caseId, data }: { caseId: number; data: CaseDetail | undefined }) {
  const { canWrite } = useAuth();
  const location = useLocation();
  const base = `/cases/${caseId}`;
  const inBook = (segment: string) => new RegExp(`^${base}/books/\\d+/${segment}`).test(location.pathname);
  const fir = data ? distinct(data.reports.map((r) => r.fir_no)) : null;
  const station = data ? distinct(data.reports.map((r) => r.ps_name)) : null;

  return (
    <div className="case-head">
      <div className="case-head-row">
        <div>
          <p className="case-title">{data ? data.label : `Case ${caseId}`}</p>
          {data && (
            <div className="case-meta">
              <span>
                FIR <strong>{fir ?? "not read yet"}</strong>
              </span>
              <span>
                Police station <strong>{station ?? "not read yet"}</strong>
              </span>
              <span>
                Court <strong>{data.court ?? "not stated"}</strong>
              </span>
              <span>
                <strong className="tnum">{data.books.length}</strong> file{data.books.length === 1 ? "" : "s"} · <strong className="tnum">{data.reports.length}</strong> report
                {data.reports.length === 1 ? "" : "s"}
              </span>
              <span>
                Created <strong className="tnum">{formatDate(data.created_at)}</strong>
              </span>
            </div>
          )}
        </div>
        {canWrite && data && (
          <Link className="btn btn-primary" to={`${base}/upload`}>
            <Icon name="upload" /> Upload
          </Link>
        )}
      </div>
      <nav aria-label="Screens of this case">
        <ul className="case-tabs">
          {CASE_SCREENS.map((s) => (
            <li key={s.to}>
              <NavLink
                to={s.to ? `${base}/${s.to}` : base}
                end={s.end}
                className={({ isActive }) => `case-tab${isActive || (s.to === "pages" && inBook("pages")) || (s.to === "spans" && inBook("spans")) ? " active" : ""}`}
              >
                {s.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </div>
  );
}

export function CaseLayout() {
  const params = useParams();
  const caseId = Number(params.caseId);
  const valid = Number.isInteger(caseId) && caseId > 0;
  const query = useQuery({ queryKey: ["case", caseId], queryFn: () => ep.getCase(caseId), enabled: valid });

  return (
    <>
      {valid && !query.isError && <CaseHeader caseId={caseId} data={query.data} />}
      <main id="main" className="main" tabIndex={-1}>
        {!valid ? (
          <ErrorNote error={new Error("This address does not name a case.")} />
        ) : query.isPending ? (
          <Loading what="Loading the case" lines={5} />
        ) : query.isError ? (
          <>
            <ErrorNote error={query.error} title="Could not open the case." />
            <p>
              <Link to="/cases">Back to the list of cases</Link>
            </p>
          </>
        ) : (
          <Outlet context={{ caseId, caseData: query.data } satisfies CaseContext} />
        )}
      </main>
    </>
  );
}

/** "Pages" and "Spans" need a file: go to the first one, or say there is none. */
export function FirstBook({ to }: { to: "pages" | "spans" }) {
  const { caseId, caseData } = useCase();
  const { canWrite } = useAuth();
  const book = caseData.books[0];
  if (!book) {
    return (
      <EmptyState
        icon="file"
        title="No file has been uploaded for this case yet"
        actions={
          canWrite && (
            <Link className="btn btn-primary" to={`/cases/${caseId}/upload`}>
              Upload a charge sheet
            </Link>
          )
        }
      >
        <p>{to === "pages" ? "The pages appear here once a charge sheet PDF has been uploaded and read." : "The spans appear here once a charge sheet PDF has been uploaded and read."}</p>
      </EmptyState>
    );
  }
  return <Navigate replace to={`/cases/${caseId}/books/${book.id}/${to === "pages" ? "pages/1" : "spans"}`} />;
}
