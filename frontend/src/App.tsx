import type { ReactNode } from 'react';
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { ShieldAlert } from 'lucide-react';
import { useAuth } from '@/app/AuthProvider';
import { AppShell } from '@/app/AppShell';
import { Spinner } from '@/components/ui';
import { LoginPage } from '@/pages/LoginPage';
import { DashboardPage } from '@/pages/DashboardPage';
import { IncidentsPage } from '@/pages/IncidentsPage';
import { IncidentDetailPage } from '@/pages/IncidentDetailPage';
import { InvestigationsPage } from '@/pages/InvestigationsPage';
import { InvestigationDetailPage } from '@/pages/InvestigationDetailPage';
import { ApprovalsPage } from '@/pages/ApprovalsPage';
import { LogsPage } from '@/pages/LogsPage';
import { ServicesPage } from '@/pages/ServicesPage';
import { ServiceMapPage } from '@/pages/ServiceMapPage';
import { KnowledgePage } from '@/pages/KnowledgePage';
import { ReportsPage } from '@/pages/ReportsPage';
import { AuditPage } from '@/pages/AuditPage';
import { UsersPage } from '@/pages/UsersPage';
import { CodeOverviewPage } from '@/pages/CodeOverviewPage';
import { CodeRepositoriesPage } from '@/pages/CodeRepositoriesPage';
import { CodeRepositoryDetailPage } from '@/pages/CodeRepositoryDetailPage';
import { CodeScansPage } from '@/pages/CodeScansPage';
import { CodeScanDetailPage } from '@/pages/CodeScanDetailPage';
import { CodeFindingsPage } from '@/pages/CodeFindingsPage';
import { CodeFindingDetailPage } from '@/pages/CodeFindingDetailPage';
import { CodeInvestigationsPage } from '@/pages/CodeInvestigationsPage';
import { CodePatchDetailPage } from '@/pages/CodePatchDetailPage';
import { CodeApprovalsPage } from '@/pages/CodeApprovalsPage';
import { CodePullRequestsPage } from '@/pages/CodePullRequestsPage';
import { CodeActivityPage } from '@/pages/CodeActivityPage';
import { CodeGithubPage } from '@/pages/CodeGithubPage';
import { CodeSettingsPage } from '@/pages/CodeSettingsPage';
import { NotFoundPage } from '@/pages/NotFoundPage';

function BootScreen() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-bg">
      <Spinner label="Restoring session" />
    </div>
  );
}

/**
 * Guards the authenticated shell. The redirect keeps the attempted path so the
 * user lands where they meant to after signing in.
 */
function ProtectedLayout() {
  const { status } = useAuth();
  const location = useLocation();

  if (status === 'loading') return <BootScreen />;
  if (status === 'anonymous') {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  return <AppShell />;
}

function AdminOnly({ children }: { children: ReactNode }) {
  const { can } = useAuth();
  if (!can('admin')) {
    return (
      <div className="flex min-h-[60vh] flex-col items-center justify-center gap-3 text-center">
        <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-critical/10 text-critical">
          <ShieldAlert className="h-6 w-6" />
        </span>
        <div>
          <h1 className="text-lg font-semibold text-ink">Administrators only</h1>
          <p className="mt-1 max-w-md text-sm text-sub">
            This area is restricted to administrators. If you need access, ask an administrator to
            change your role — the server enforces this too, so the UI is not the only gate.
          </p>
        </div>
        <Link to="/" className="btn-ghost">
          Back to the dashboard
        </Link>
      </div>
    );
  }
  return <>{children}</>;
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<ProtectedLayout />}>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/incidents" element={<IncidentsPage />} />
        <Route path="/incidents/:incidentId" element={<IncidentDetailPage />} />
        <Route path="/investigations" element={<InvestigationsPage />} />
        <Route path="/investigations/:runId" element={<InvestigationDetailPage />} />
        <Route path="/approvals" element={<ApprovalsPage />} />
        <Route path="/code" element={<CodeOverviewPage />} />
        <Route path="/code/health" element={<CodeOverviewPage variant="health" />} />
        <Route path="/code/repositories" element={<CodeRepositoriesPage />} />
        <Route path="/code/repositories/:repositoryId" element={<CodeRepositoryDetailPage />} />
        <Route path="/code/scans/new" element={<CodeScansPage variant="new" />} />
        <Route path="/code/scans" element={<CodeScansPage variant="history" />} />
        <Route path="/code/scans/:scanId" element={<CodeScanDetailPage />} />
        <Route path="/code/findings" element={<CodeFindingsPage />} />
        <Route path="/code/findings/:findingId" element={<CodeFindingDetailPage />} />
        <Route path="/code/investigations" element={<CodeInvestigationsPage />} />
        <Route path="/code/fixes" element={<CodeInvestigationsPage variant="fixes" />} />
        <Route path="/code/patches/:patchId" element={<CodePatchDetailPage />} />
        <Route path="/code/approvals" element={<CodeApprovalsPage />} />
        <Route path="/code/validation" element={<CodeApprovalsPage variant="validation" />} />
        <Route path="/code/pull-requests" element={<CodePullRequestsPage />} />
        <Route path="/code/activity" element={<CodeActivityPage />} />
        <Route path="/code/reports" element={<CodeActivityPage variant="reports" />} />
        <Route
          path="/code/github"
          element={
            <AdminOnly>
              <CodeGithubPage />
            </AdminOnly>
          }
        />
        <Route
          path="/code/settings"
          element={
            <AdminOnly>
              <CodeSettingsPage />
            </AdminOnly>
          }
        />
        <Route path="/logs" element={<LogsPage />} />
        <Route path="/services" element={<ServicesPage />} />
        <Route path="/service-map" element={<ServiceMapPage />} />
        <Route path="/knowledge" element={<KnowledgePage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route
          path="/audit"
          element={
            <AdminOnly>
              <AuditPage />
            </AdminOnly>
          }
        />
        <Route
          path="/users"
          element={
            <AdminOnly>
              <UsersPage />
            </AdminOnly>
          }
        />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
