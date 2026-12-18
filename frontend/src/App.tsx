import type { ReactNode } from 'react';
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { ShieldAlert } from 'lucide-react';
import { useAuth } from '@/app/AuthProvider';
import { AppShell } from '@/app/AppShell';
import { Spinner } from '@/components/ui';
import { LoginPage } from '@/pages/LoginPage';
import { DashboardPage } from '@/pages/DashboardPage';
import { AuditPage } from '@/pages/AuditPage';
import { UsersPage } from '@/pages/UsersPage';
import { SettingsPage } from '@/pages/SettingsPage';
import { CodeConnectionsPage } from '@/pages/CodeConnectionsPage';
import { CodeAuditWorkflowPage } from '@/pages/CodeAuditWorkflowPage';
import { CodeAuditReportPage } from '@/pages/CodeAuditReportPage';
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

        {/* Projects */}
        <Route path="/code/repositories" element={<CodeRepositoriesPage />} />
        <Route path="/code/repositories/:repositoryId" element={<CodeRepositoryDetailPage />} />

        {/* Analysis */}
        <Route path="/code/audit" element={<CodeAuditWorkflowPage />} />
        <Route path="/code/reports/audit" element={<CodeAuditReportPage />} />
        <Route path="/code/scans/new" element={<CodeScansPage variant="new" />} />
        <Route path="/code/scans" element={<CodeScansPage variant="history" />} />
        <Route path="/code/scans/:scanId" element={<CodeScanDetailPage />} />

        {/* Findings & Fixes */}
        <Route path="/code/findings" element={<CodeFindingsPage />} />
        <Route path="/code/findings/:findingId" element={<CodeFindingDetailPage />} />
        <Route path="/code/investigations" element={<CodeInvestigationsPage />} />
        <Route path="/code/fixes" element={<CodeInvestigationsPage variant="fixes" />} />
        <Route path="/code/patches/:patchId" element={<CodePatchDetailPage />} />
        <Route path="/code/approvals" element={<CodeApprovalsPage />} />
        <Route path="/code/pull-requests" element={<CodePullRequestsPage />} />
        <Route path="/code/activity" element={<CodeActivityPage />} />

        {/* Integrations */}
        <Route path="/code/connections" element={<CodeConnectionsPage />} />

        {/* Settings */}
        <Route path="/settings" element={<SettingsPage />} />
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

        {/* Removed surfaces: send old bookmarks to the surviving destination. */}
        <Route path="/code" element={<Navigate to="/" replace />} />
        <Route path="/code/health" element={<Navigate to="/" replace />} />
        <Route path="/code/validation" element={<Navigate to="/code/approvals" replace />} />
        <Route path="/code/reports" element={<Navigate to="/code/reports/audit" replace />} />

        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
