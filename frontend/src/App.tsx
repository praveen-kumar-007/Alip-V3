import { Link, Navigate, Route, Routes } from "react-router-dom";
import { EmptyState } from "./components/kit";
import { CaseLayout, FirstBook, PlainMain, RequireAuth } from "./components/Layout";
import { AdminPage } from "./pages/Admin";
import { AskPage } from "./pages/Ask";
import { CaseOverviewPage } from "./pages/CaseOverview";
import { CasesPage } from "./pages/Cases";
import { ChangePasswordPage } from "./pages/ChangePassword";
import { CompletenessPage } from "./pages/Completeness";
import { ConflictsPage } from "./pages/Conflicts";
import { PeoplePage } from "./pages/People";
import { HelpPage } from "./pages/Help";
import { IndexListPage } from "./pages/IndexList";
import { IssuesPage } from "./pages/Issues";
import { LawPage } from "./pages/Law";
import { OverviewPage } from "./pages/Overview";
import { ProcessingPage } from "./pages/Processing";
import { PageViewPage } from "./pages/PageView";
import { MasterTablesPage } from "./pages/MasterTables";
import { HeaderSourcesPage, PartsPage, PartTablePage } from "./pages/Parts";
import { ReconciliationPage } from "./pages/Reconciliation";
import { RegisterPage } from "./pages/Register";
import { SearchPage } from "./pages/Search";
import { SeizuresPage } from "./pages/Seizures";
import { SignInPage } from "./pages/SignIn";
import { SpansPage } from "./pages/Spans";
import { StatusBoardPage } from "./pages/StatusBoard";
import { UploadPage } from "./pages/Upload";

function NotFound() {
  return (
    <EmptyState icon="alert" title="There is no screen at this address" actions={<Link className="btn btn-primary" to="/">Go to the overview</Link>}>
      <p>The link may be old, or the address may have been typed wrongly.</p>
    </EmptyState>
  );
}

export function App() {
  return (
    <Routes>
      <Route path="/signin" element={<SignInPage />} />
      <Route element={<RequireAuth />}>
        <Route element={<PlainMain />}>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/overview" element={<Navigate to="/" replace />} />
          <Route path="/ask" element={<AskPage />} />
          <Route path="/processing" element={<ProcessingPage />} />
          <Route path="/cases" element={<CasesPage />} />
          <Route path="/change-password" element={<ChangePasswordPage />} />
          <Route path="/law" element={<LawPage />} />
          <Route path="/help" element={<HelpPage />} />
          <Route path="/admin" element={<AdminPage />} />
        </Route>
        <Route path="/cases/:caseId" element={<CaseLayout />}>
          <Route index element={<CaseOverviewPage />} />
          <Route path="upload" element={<UploadPage />} />
          <Route path="index" element={<IndexListPage />} />
          <Route path="pages" element={<FirstBook to="pages" />} />
          <Route path="spans" element={<FirstBook to="spans" />} />
          <Route path="books/:bookId/pages/:filePage" element={<PageViewPage />} />
          <Route path="books/:bookId/spans" element={<SpansPage />} />
          <Route path="status" element={<StatusBoardPage />} />
          <Route path="issues" element={<IssuesPage />} />
          <Route path="parts" element={<PartsPage />} />
          <Route path="parts/header-sources" element={<HeaderSourcesPage />} />
          <Route path="parts/:table" element={<PartTablePage />} />
          <Route path="merged" element={<MasterTablesPage />} />
          <Route path="merged/:part" element={<MasterTablesPage />} />
          <Route path="seizures" element={<SeizuresPage />} />
          <Route path="reconciliation" element={<ReconciliationPage />} />
          <Route path="register" element={<RegisterPage />} />
          <Route path="conflicts" element={<ConflictsPage />} />
          <Route path="people" element={<PeoplePage />} />
          <Route path="completeness" element={<CompletenessPage />} />
          <Route path="search" element={<SearchPage />} />
        </Route>
        <Route element={<PlainMain />}>
          <Route path="*" element={<NotFound />} />
        </Route>
      </Route>
    </Routes>
  );
}
