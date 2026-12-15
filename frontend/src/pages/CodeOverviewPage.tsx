import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, GitPullRequest, Radar, ScanLine, ShieldAlert } from 'lucide-react';
import { api } from '@/lib/api';
import { relativeTime } from '@/lib/format';
import { CapabilityStrip, DemoBadge, RepoLink, SeverityBars } from '@/components/code';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  PageHeader,
  Spinner,
  Stat,
  StatusBadge,
} from '@/components/ui';

/**
 * Repository Overview (`/code`) and Code Health Dashboard (`/code/health`).
 * Every number comes from the summary endpoint; nothing is computed twice.
 */
export function CodeOverviewPage({ variant = 'overview' }: { variant?: 'overview' | 'health' }) {
  const summary = useQuery({
    queryKey: ['code-summary'],
    queryFn: api.code.summary,
    refetchInterval: 30_000,
  });
  const trend = useQuery({ queryKey: ['code-trend', 14], queryFn: () => api.code.trend(14) });
  const scans = useQuery({
    queryKey: ['code-scans', 'recent'],
    queryFn: () => api.code.scans.list({ page_size: 6 }),
  });
  const repositories = useQuery({
    queryKey: ['code-repositories', 'top'],
    queryFn: () => api.code.repositories.list({ page_size: 6 }),
  });

  const data = summary.data;
  const maxTrend = Math.max(1, ...(trend.data?.points ?? []).map((point) => point.opened));

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Code intelligence"
        title={variant === 'health' ? 'Code health dashboard' : 'Repository overview'}
        description={
          variant === 'health'
            ? 'Open findings by severity and scanner, the trend over the last two weeks, and the scan jobs that produced them.'
            : 'Repositories AgentOps watches, the findings their scans produced, and the reviews waiting on a human decision.'
        }
        actions={
          <>
            <Link to="/code/findings" className="btn-ghost">
              <ShieldAlert className="h-4 w-4" />
              Findings explorer
            </Link>
            <Link to="/code/scans/new" className="btn-primary">
              <ScanLine className="h-4 w-4" />
              Scan center
            </Link>
          </>
        }
      />

      <ErrorNote error={summary.error} />
      {data ? <CapabilityStrip capabilities={data.capabilities} /> : null}

      {summary.isLoading ? (
        <div className="py-16">
          <Spinner label="Loading code intelligence" />
        </div>
      ) : data ? (
        <>
          <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Repositories"
              value={data.repositories}
              hint={`${data.repositories_active} active · ${data.installations} GitHub installation(s)`}
              icon={<Radar className="h-4 w-4" />}
            />
            <Stat
              label="Open findings"
              value={data.findings_open}
              tone={data.findings_open > 0 ? 'text-ink' : 'text-success'}
              hint={`${data.findings_by_scanner ? Object.keys(data.findings_by_scanner).length : 0} scanners reporting`}
            />
            <Stat
              label="Critical / high"
              value={`${data.findings_critical} / ${data.findings_high}`}
              tone={data.findings_critical > 0 ? 'text-critical' : 'text-ink'}
              hint="open, not yet triaged away"
              icon={<AlertTriangle className="h-4 w-4" />}
            />
            <Stat
              label="Awaiting approval"
              value={data.patches_pending_approval}
              tone={data.patches_pending_approval > 0 ? 'text-warning' : 'text-ink'}
              hint={`${data.patches_total} patch proposals total`}
              icon={<GitPullRequest className="h-4 w-4" />}
            />
          </div>

          <div className="mb-4 grid gap-3 lg:grid-cols-2">
            <Card>
              <CardHeader
                title="Open findings by severity"
                subtitle={`${data.findings_open} open · ${data.scans_24h} scan(s) in the last 24 hours`}
              />
              <div className="px-4 pb-4">
                <SeverityBars counts={data.findings_by_severity} />
                <dl className="mt-4 grid grid-cols-2 gap-3 text-xs">
                  <div>
                    <dt className="text-muted">Scans queued or running</dt>
                    <dd className="text-ink">{data.scans_queued}</dd>
                  </div>
                  <div>
                    <dt className="text-muted">Failed scans (24h)</dt>
                    <dd className={data.scans_failed_24h > 0 ? 'text-critical' : 'text-ink'}>
                      {data.scans_failed_24h}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-muted">Last scan</dt>
                    <dd className="text-ink">{relativeTime(data.last_scan_at)}</dd>
                  </div>
                  <div>
                    <dt className="text-muted">Open pull requests</dt>
                    <dd className="text-ink">{data.pull_requests_open}</dd>
                  </div>
                </dl>
              </div>
            </Card>

            <Card>
              <CardHeader
                title="Findings opened vs fixed"
                subtitle={`Last ${trend.data?.window_days ?? 14} days`}
              />
              <div className="space-y-1.5 px-4 pb-4">
                {trend.isLoading ? <Spinner label="Loading trend" /> : null}
                <ErrorNote error={trend.error} />
                {(trend.data?.points ?? []).map((point) => (
                  <div key={point.day} className="flex items-center gap-2 text-[11px]">
                    <span className="w-16 shrink-0 text-muted">{point.day.slice(5)}</span>
                    <div className="flex h-2 flex-1 overflow-hidden rounded-full bg-elevated">
                      <div
                        className="h-full bg-critical/80"
                        style={{ width: `${(point.opened / maxTrend) * 100}%` }}
                        title={`${point.opened} opened`}
                      />
                    </div>
                    <div className="flex h-2 w-1/3 overflow-hidden rounded-full bg-elevated">
                      <div
                        className="h-full bg-success/80"
                        style={{ width: `${(point.fixed / maxTrend) * 100}%` }}
                        title={`${point.fixed} fixed`}
                      />
                    </div>
                    <span className="w-14 shrink-0 text-right text-sub">
                      {point.opened}/{point.fixed}
                    </span>
                  </div>
                ))}
              </div>
            </Card>
          </div>

          <div className="grid gap-3 lg:grid-cols-2">
            <Card>
              <CardHeader
                title="Recent scans"
                action={
                  <Link to="/code/scans" className="btn-ghost !px-2 !py-1 text-xs">
                    Scan history
                  </Link>
                }
              />
              <ErrorNote error={scans.error} />
              {scans.isLoading ? (
                <div className="px-4 pb-4">
                  <Spinner label="Loading scans" />
                </div>
              ) : scans.data && scans.data.items.length > 0 ? (
                <ul className="divide-y divide-line/60">
                  {scans.data.items.map((job) => (
                    <li key={job.id} className="flex items-center gap-2 px-4 py-2 text-xs">
                      <StatusBadge status={job.status} />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-ink">{job.repository_full_name || '—'}</p>
                        <p className="text-[11px] text-muted">
                          {job.execution_mode.replace(/_/g, ' ')} · {job.branch} ·{' '}
                          {relativeTime(job.created_at)}
                        </p>
                      </div>
                      {job.is_demo ? <DemoBadge /> : null}
                      <Link
                        to={`/code/scans/${job.id}`}
                        className="shrink-0 text-[11px] text-primary hover:underline"
                      >
                        detail
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState
                  icon={<ScanLine className="h-7 w-7" />}
                  title="No scans yet"
                  description="Queue a scan from the scan center. Without a sandbox runner only demo repositories can produce findings."
                  action={
                    <Link to="/code/scans/new" className="btn-primary">
                      Open scan center
                    </Link>
                  }
                />
              )}
            </Card>

            <Card>
              <CardHeader
                title="Repositories"
                action={
                  <Link to="/code/repositories" className="btn-ghost !px-2 !py-1 text-xs">
                    Manage
                  </Link>
                }
              />
              <ErrorNote error={repositories.error} />
              {repositories.data && repositories.data.items.length > 0 ? (
                <ul className="divide-y divide-line/60">
                  {repositories.data.items.map((repository) => (
                    <li key={repository.id} className="px-4 py-2 text-xs">
                      <div className="flex items-center gap-2">
                        <RepoLink repositoryId={repository.id} fullName={repository.full_name} />
                        {repository.is_demo ? <DemoBadge /> : null}
                        <StatusBadge status={repository.status} className="ml-auto" />
                      </div>
                      <p className="mt-0.5 text-[11px] text-muted">
                        {repository.language} · {repository.open_findings} open ·{' '}
                        {repository.critical_findings} critical · scanned{' '}
                        {relativeTime(repository.last_scan_at)}
                      </p>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState
                  icon={<Radar className="h-7 w-7" />}
                  title="No repositories registered"
                  description="Register a repository manually or connect a GitHub App installation."
                  action={
                    <Link to="/code/repositories" className="btn-ghost">
                      Register repository
                    </Link>
                  }
                />
              )}
            </Card>
          </div>
        </>
      ) : (
        <Card>
          <EmptyState
            icon={<ShieldAlert className="h-8 w-8" />}
            title="Code intelligence is not reachable"
            description="The summary endpoint did not answer. Check that the API is running and that the database migration has been applied."
            action={<Button onClick={() => summary.refetch()}>Retry</Button>}
          />
        </Card>
      )}
    </div>
  );
}
