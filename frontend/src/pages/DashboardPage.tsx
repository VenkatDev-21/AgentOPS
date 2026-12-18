import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Activity,
  ArrowRight,
  Bot,
  CheckCircle2,
  FileDiff,
  FolderGit2,
  Github,
  Globe,
  Lock,
  ScanSearch,
  ShieldAlert,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { api } from '@/lib/api';
import type { CodeCapabilities, CodeSummary } from '@/lib/codeTypes';
import { humanize, relativeTime } from '@/lib/format';
import { DemoBadge, RepoLink, SeverityBars } from '@/components/code';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  PageHeader,
  SeverityBadge,
  Spinner,
  Stat,
  StatusBadge,
} from '@/components/ui';

interface IntegrationStatus {
  key: string;
  ok: boolean;
  icon: LucideIcon;
  label: string;
  detail: string;
}

function integrationStatuses(capabilities: CodeCapabilities): IntegrationStatus[] {
  const items: IntegrationStatus[] = [
    {
      key: 'github',
      ok: capabilities.github_configured,
      icon: capabilities.github_configured ? CheckCircle2 : Github,
      label: capabilities.github_configured ? 'GitHub App connected' : 'GitHub App not configured',
      detail: capabilities.github_configured
        ? 'Repository sync and pull requests are available.'
        : `Missing: ${capabilities.github_missing_settings.join(', ') || 'credentials'}`,
    },
    {
      key: 'ai',
      ok: capabilities.ai_investigation,
      icon: capabilities.ai_investigation ? CheckCircle2 : Bot,
      label: capabilities.ai_investigation
        ? `AI analysis via ${capabilities.ai_provider}`
        : 'Deterministic analysis only',
      detail: capabilities.ai_note,
    },
    {
      key: 'sandbox',
      ok: capabilities.sandbox_execution,
      icon: capabilities.sandbox_execution ? CheckCircle2 : Lock,
      label: capabilities.sandbox_execution ? 'Sandbox validation ready' : 'Sandbox not provisioned',
      detail: capabilities.sandbox_reason,
    },
  ];
  if (capabilities.website_scanning !== undefined) {
    items.push({
      key: 'website',
      ok: capabilities.website_scanning,
      icon: capabilities.website_scanning ? CheckCircle2 : Globe,
      label: capabilities.website_scanning ? 'Website diagnostics ready' : 'Website diagnostics unavailable',
      detail: capabilities.website_scanning_note ?? '',
    });
  }
  return items;
}

/**
 * One dashboard for every signed-in role, built only from real records:
 * repository, scan, finding, patch and activity endpoints. Nothing here is
 * projected or cached separately from the data it describes.
 */
export function DashboardPage() {
  const summary = useQuery({ queryKey: ['code-summary'], queryFn: api.code.summary });
  const trend = useQuery({ queryKey: ['code-trend', 14], queryFn: () => api.code.trend(14) });
  const scans = useQuery({
    queryKey: ['code-scans', 'recent'],
    queryFn: () => api.code.scans.list({ page_size: 6 }),
  });
  const findings = useQuery({
    queryKey: ['code-findings', 'dashboard'],
    queryFn: () => api.code.findings.list({ open_only: true, sort: 'severity', page_size: 6 }),
  });
  const patches = useQuery({
    queryKey: ['code-patches', 'dashboard'],
    queryFn: () => api.code.patches.list({ page_size: 5 }),
  });
  const activity = useQuery({
    queryKey: ['code-audit', 'dashboard'],
    queryFn: () => api.code.audit({ page_size: 8 }),
  });
  const repositories = useQuery({
    queryKey: ['code-repositories', 'dashboard'],
    queryFn: () => api.code.repositories.list({ page_size: 6 }),
  });

  if (summary.isLoading) {
    return (
      <div className="py-24">
        <Spinner label="Loading your workspace" />
      </div>
    );
  }

  if (!summary.data) {
    return <ErrorNote error={summary.error ?? 'Dashboard metrics are unavailable.'} />;
  }

  const data: CodeSummary = summary.data;
  const severity = data.findings_by_severity ?? {};
  const maxOpened = Math.max(1, ...(trend.data?.points ?? []).map((point) => point.opened));
  const scanRows = scans.data?.items ?? [];
  const findingRows = findings.data?.items ?? [];
  const patchRows = patches.data?.items ?? [];
  const activityRows = activity.data?.items ?? [];
  const repositoryRows = repositories.data?.items ?? [];
  const integrations = integrationStatuses(data.capabilities);

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Overview"
        title="Dashboard"
        description="Projects, recent analyses, active issues and fixes across your organization. Every figure comes from live records."
        actions={
          <>
            <Link to="/code/repositories" className="btn-ghost">
              <FolderGit2 className="h-4 w-4" />
              Projects
            </Link>
            <Link to="/code/audit" className="btn-primary">
              <ScanSearch className="h-4 w-4" />
              Run analysis
            </Link>
          </>
        }
      />

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          label="Projects"
          value={data.repositories}
          hint={`${data.repositories_active} active · ${data.repositories_demo} synthetic`}
        />
        <Stat
          label="Active issues"
          value={data.findings_open}
          hint={`${data.scans_24h} analyses in the last 24h`}
        />
        <Stat
          label="Critical findings"
          value={data.findings_critical}
          tone={data.findings_critical > 0 ? 'text-critical' : 'text-ink'}
          hint={`${data.findings_high} high · requires triage`}
        />
        <Stat
          label="Pending fixes"
          value={data.patches_pending_approval}
          hint={`${data.patches_total} proposals · ${data.pull_requests_open} open pull requests`}
        />
      </div>

      <div className="mb-4 grid gap-3 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader
            title="Recent analyses"
            subtitle="Latest scan runs across every project"
            action={
              <Link to="/code/scans" className="btn-ghost !px-2 !py-1 text-xs">
                History
              </Link>
            }
          />
          <ErrorNote error={scans.error} />
          {scans.isLoading ? (
            <div className="px-4 pb-4">
              <Spinner label="Loading analyses" />
            </div>
          ) : scanRows.length === 0 ? (
            <EmptyState
              icon={<ScanSearch className="h-6 w-6" />}
              title="No analyses yet"
              description="Connect a project and run an analysis to see results here."
              action={
                <Link to="/code/audit" className="btn-primary">
                  Run analysis
                </Link>
              }
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-y border-line text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2 font-medium">Project</th>
                    <th className="px-4 py-2 font-medium">Status</th>
                    <th className="px-4 py-2 font-medium">Mode</th>
                    <th className="px-4 py-2 font-medium">Started</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {scanRows.map((job) => (
                    <tr key={job.id} className="hover:bg-elevated/40">
                      <td className="px-4 py-2.5">
                        <Link
                          to={`/code/scans/${job.id}`}
                          className="flex items-center gap-1.5 font-medium text-ink hover:text-primary"
                        >
                          <span className="truncate">{job.repository_full_name}</span>
                          {job.is_demo ? <DemoBadge /> : null}
                        </Link>
                      </td>
                      <td className="px-4 py-2.5">
                        <StatusBadge status={job.status} />
                      </td>
                      <td className="px-4 py-2.5 text-xs text-sub">
                        {humanize(job.execution_mode)}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-sub">
                        {relativeTime(job.started_at ?? job.created_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <div className="space-y-3">
          <Card>
            <CardHeader title="Findings by severity" subtitle="Open findings, organization-wide" />
            <div className="px-4 pb-4">
              <SeverityBars counts={severity} />
            </div>
          </Card>

          <Card>
            <CardHeader
              title="Integration status"
              subtitle={`${data.installations} GitHub installation(s)`}
              action={
                <Link to="/code/connections" className="btn-ghost !px-2 !py-1 text-xs">
                  Manage
                </Link>
              }
            />
            <ul className="space-y-2 px-4 pb-4">
              {integrations.map((item) => (
                <li key={item.key} className="flex gap-2">
                  <item.icon
                    className={`mt-0.5 h-4 w-4 shrink-0 ${item.ok ? 'text-success' : 'text-warning'}`}
                  />
                  <div className="min-w-0">
                    <p className="text-xs font-medium text-ink">{item.label}</p>
                    {item.detail ? <p className="text-[11px] text-muted">{item.detail}</p> : null}
                  </div>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>

      <div className="mb-4 grid gap-3 lg:grid-cols-2">
        <Card>
          <CardHeader
            title="Active issues"
            subtitle="Open findings ordered by severity"
            action={
              <Link to="/code/findings" className="btn-ghost !px-2 !py-1 text-xs">
                All findings
              </Link>
            }
          />
          <ErrorNote error={findings.error} />
          {findings.isLoading ? (
            <div className="px-4 pb-4">
              <Spinner label="Loading findings" />
            </div>
          ) : findingRows.length === 0 ? (
            <EmptyState
              icon={<ShieldAlert className="h-6 w-6" />}
              title="No open findings"
              description="Nothing is waiting for triage right now."
            />
          ) : (
            <ul className="divide-y divide-line/60">
              {findingRows.map((finding) => (
                <li key={finding.id} className="px-4 py-2.5">
                  <Link
                    to={`/code/findings/${finding.id}`}
                    className="flex items-start justify-between gap-3 hover:text-primary"
                  >
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-medium text-ink">
                        {finding.title}
                      </span>
                      <span className="block truncate text-[11px] text-muted">
                        {finding.repository_full_name} · {finding.rule_id} · {finding.scanner}
                      </span>
                    </span>
                    <SeverityBadge severity={finding.severity} />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card>
          <CardHeader
            title="Recent fixes"
            subtitle="Patch proposals generated from findings"
            action={
              <Link to="/code/fixes" className="btn-ghost !px-2 !py-1 text-xs">
                Fix proposals
              </Link>
            }
          />
          <ErrorNote error={patches.error} />
          {patches.isLoading ? (
            <div className="px-4 pb-4">
              <Spinner label="Loading fixes" />
            </div>
          ) : patchRows.length === 0 ? (
            <EmptyState
              icon={<FileDiff className="h-6 w-6" />}
              title="No fix proposals yet"
              description="Open a finding and generate a fix to see it here."
            />
          ) : (
            <ul className="divide-y divide-line/60">
              {patchRows.map((patch) => (
                <li key={patch.id} className="px-4 py-2.5">
                  <Link
                    to={`/code/patches/${patch.id}`}
                    className="flex items-start justify-between gap-3 hover:text-primary"
                  >
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-medium text-ink">
                        {patch.title}
                      </span>
                      <span className="block truncate text-[11px] text-muted">
                        {patch.repository_full_name} · {relativeTime(patch.created_at)}
                      </span>
                    </span>
                    <StatusBadge status={patch.status} />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <Card>
          <CardHeader
            title="Projects"
            subtitle="Registered repositories and websites"
            action={
              <Link to="/code/repositories" className="btn-ghost !px-2 !py-1 text-xs">
                All projects
              </Link>
            }
          />
          <ErrorNote error={repositories.error} />
          {repositories.isLoading ? (
            <div className="px-4 pb-4">
              <Spinner label="Loading projects" />
            </div>
          ) : repositoryRows.length === 0 ? (
            <EmptyState
              icon={<FolderGit2 className="h-6 w-6" />}
              title="No projects connected"
              description="Add a website URL or GitHub repository to get started."
              action={
                <Link to="/code/repositories" className="btn-primary">
                  Add project
                </Link>
              }
            />
          ) : (
            <ul className="divide-y divide-line/60">
              {repositoryRows.map((repository) => (
                <li key={repository.id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                  <span className="flex min-w-0 items-center gap-1.5">
                    <RepoLink repositoryId={repository.id} fullName={repository.full_name} />
                    {repository.is_demo ? <DemoBadge /> : null}
                  </span>
                  <span className="flex shrink-0 items-center gap-2 text-[11px] text-muted">
                    <span>{repository.open_findings} open</span>
                    <span
                      className={repository.critical_findings > 0 ? 'text-critical' : 'text-muted'}
                    >
                      {repository.critical_findings} critical
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card>
          <CardHeader
            title="Analysis activity"
            subtitle="Latest events across projects and fixes"
            action={
              <Link to="/code/activity" className="btn-ghost !px-2 !py-1 text-xs">
                Full activity
              </Link>
            }
          />
          <ErrorNote error={activity.error} />
          {activity.isLoading ? (
            <div className="px-4 pb-4">
              <Spinner label="Loading activity" />
            </div>
          ) : activityRows.length === 0 ? (
            <EmptyState
              icon={<Activity className="h-6 w-6" />}
              title="No activity recorded"
              description="Repository, scan and fix events will appear here as they happen."
            />
          ) : (
            <ul className="divide-y divide-line/60">
              {activityRows.map((event) => (
                <li key={event.id} className="flex items-start gap-3 px-4 py-2.5">
                  <ArrowRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm text-ink">{event.description}</p>
                    <p className="text-[11px] text-muted">
                      {event.actor_label} · {relativeTime(event.created_at)}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="mt-4">
        <Card>
          <CardHeader
            title="Findings opened per day"
            subtitle="Last 14 days; opened/fixed shown per day"
          />
          <div className="space-y-1 px-4 pb-4">
            {(trend.data?.points ?? []).map((point) => (
              <div key={point.day} className="flex items-center gap-2 text-[11px]">
                <span className="w-14 shrink-0 text-muted">{point.day.slice(5)}</span>
                <div className="h-2 flex-1 overflow-hidden rounded-full bg-elevated">
                  <div
                    className="h-full bg-critical/80"
                    style={{ width: `${(point.opened / maxOpened) * 100}%` }}
                    title={`${point.opened} opened`}
                  />
                </div>
                <span className="w-12 shrink-0 text-right text-sub">
                  {point.opened}/{point.fixed}
                </span>
              </div>
            ))}
            {trend.data && trend.data.points.length === 0 ? (
              <p className="text-xs text-muted">No finding history in this window.</p>
            ) : null}
          </div>
        </Card>
      </div>
    </div>
  );
}

export default DashboardPage;
