import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Activity, FileText, Search } from 'lucide-react';
import { api } from '@/lib/api';
import type { CodeAuditEvent, RepositorySummary } from '@/lib/codeTypes';
import { humanize, relativeTime } from '@/lib/format';
import { DemoBadge, RepoLink, SeverityBars } from '@/components/code';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Input,
  PageHeader,
  Pagination,
  Select,
  Spinner,
  Stat,
  StatusBadge,
  Tag,
} from '@/components/ui';

/**
 * Activity trail (`/code/activity`) and portfolio report (`/code/reports`).
 *
 * The activity view reads the domain audit table (`repository_audit_events`),
 * which is written in the same transaction as each mutation. The report view
 * derives every figure from repository rows — there is no separate cache of
 * numbers that could drift from the truth.
 */
export function CodeActivityPage({ variant = 'activity' }: { variant?: 'activity' | 'reports' }) {
  const [repositoryId, setRepositoryId] = useState('');
  const [action, setAction] = useState('');
  const [q, setQ] = useState('');
  const [page, setPage] = useState(1);

  const repositories = useQuery({
    queryKey: ['code-repositories', 'picker'],
    queryFn: () => api.code.repositories.list({ page_size: 200 }),
  });

  const audit = useQuery({
    queryKey: ['code-audit', repositoryId, action, page],
    queryFn: () =>
      api.code.audit({
        repository_id: repositoryId || undefined,
        action: action || undefined,
        page,
        page_size: 30,
      }),
    enabled: variant === 'activity',
  });

  const summary = useQuery({ queryKey: ['code-summary'], queryFn: api.code.summary });
  const trend = useQuery({ queryKey: ['code-trend', 14], queryFn: () => api.code.trend(14) });

  const actions = useMemo(
    () => Array.from(new Set((audit.data?.items ?? []).map((event) => event.action))).sort(),
    [audit.data],
  );

  const filteredRepositories = useMemo(() => {
    const items = repositories.data?.items ?? [];
    if (!q.trim()) return items;
    const needle = q.trim().toLowerCase();
    return items.filter((repository) => repository.full_name.toLowerCase().includes(needle));
  }, [repositories.data, q]);

  if (variant === 'reports') {
    const repos = filteredRepositories;
    const totalOpen = repos.reduce((sum, repository) => sum + repository.open_findings, 0);
    const totalCritical = repos.reduce((sum, repository) => sum + repository.critical_findings, 0);
    const severity = summary.data?.findings_by_severity ?? {};
    const maxOpened = Math.max(1, ...(trend.data?.points ?? []).map((point) => point.opened));

    return (
      <div className="animate-fade-up">
        <PageHeader
          eyebrow="Code intelligence"
          title="Portfolio report"
          description="Scan coverage and open risk per repository. Figures come from the repository records and the summary endpoint; nothing is projected or estimated."
          actions={
            <Link to="/code/health" className="btn-ghost">
              <FileText className="h-4 w-4" />
              Code health
            </Link>
          }
        />

        <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <Stat label="Repositories" value={repos.length} hint={`${summary.data?.repositories_demo ?? 0} demo · ${summary.data?.repositories_active ?? 0} active`} />
          <Stat label="Open findings" value={totalOpen} hint="across the repositories below" />
          <Stat
            label="Critical open"
            value={totalCritical}
            tone={totalCritical > 0 ? 'text-critical' : 'text-ink'}
            hint="requires triage"
          />
          <Stat
            label="Scans (24h)"
            value={summary.data?.scans_24h ?? '—'}
            hint={`${summary.data?.scans_failed_24h ?? 0} failed`}
          />
        </div>

        <div className="mb-4 grid gap-3 lg:grid-cols-2">
          <Card>
            <CardHeader title="Open findings by severity" subtitle="Organization-wide, from the summary endpoint" />
            <div className="px-4 pb-4">
              <SeverityBars counts={severity} />
              <dl className="mt-4 grid grid-cols-2 gap-2 text-xs">
                <div>
                  <dt className="text-muted">Patch proposals pending approval</dt>
                  <dd className="text-ink">{summary.data?.patches_pending_approval ?? '—'}</dd>
                </div>
                <div>
                  <dt className="text-muted">Open pull requests</dt>
                  <dd className="text-ink">{summary.data?.pull_requests_open ?? '—'}</dd>
                </div>
                <div>
                  <dt className="text-muted">Last scan</dt>
                  <dd className="text-ink">{relativeTime(summary.data?.last_scan_at)}</dd>
                </div>
                <div>
                  <dt className="text-muted">Scanners reporting</dt>
                  <dd className="text-ink">
                    {summary.data?.findings_by_scanner ? Object.keys(summary.data.findings_by_scanner).length : 0}
                  </dd>
                </div>
              </dl>
            </div>
          </Card>

          <Card>
            <CardHeader title="Findings opened per day" subtitle="Last 14 days; fixed findings shown as tally" />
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
            </div>
          </Card>
        </div>

        <Card>
          <CardHeader
            title="Repositories"
            subtitle="Sorted by open findings"
            action={
              <div className="relative">
                <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-muted" />
                <Input
                  className="!w-56 !py-1 !pl-7 text-xs"
                  placeholder="Filter repositories…"
                  value={q}
                  onChange={(event) => setQ(event.target.value)}
                />
              </div>
            }
          />
          <ErrorNote error={repositories.error} />
          {repositories.isLoading ? (
            <div className="px-4 pb-4">
              <Spinner label="Loading repositories" />
            </div>
          ) : repos.length === 0 ? (
            <div className="px-4 pb-4 text-xs text-muted">No repositories match.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-sm">
                <thead>
                  <tr className="border-y border-line text-left text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2 font-medium">Repository</th>
                    <th className="px-4 py-2 font-medium">Language</th>
                    <th className="px-4 py-2 font-medium">Open</th>
                    <th className="px-4 py-2 font-medium">Critical</th>
                    <th className="px-4 py-2 font-medium">Scans 7d</th>
                    <th className="px-4 py-2 font-medium">Last scan</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {[...repos]
                    .sort((a, b) => b.open_findings - a.open_findings)
                    .map((repository: RepositorySummary) => (
                      <tr key={repository.id} className="hover:bg-elevated/40">
                        <td className="px-4 py-2.5">
                          <span className="flex items-center gap-1.5">
                            <RepoLink repositoryId={repository.id} fullName={repository.full_name} />
                            {repository.is_demo ? <DemoBadge /> : null}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-xs text-sub">{humanize(repository.language)}</td>
                        <td className="px-4 py-2.5 text-xs text-ink">{repository.open_findings}</td>
                        <td className="px-4 py-2.5 text-xs">
                          <span className={repository.critical_findings > 0 ? 'text-critical' : 'text-muted'}>
                            {repository.critical_findings}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-xs text-sub">{repository.scans_7d}</td>
                        <td className="px-4 py-2.5 text-[11px] text-sub">
                          {repository.last_scan_status ? (
                            <>
                              <StatusBadge status={repository.last_scan_status} />
                              <span className="ml-1 text-muted">{relativeTime(repository.last_scan_at)}</span>
                            </>
                          ) : (
                            <span className="text-muted">never</span>
                          )}
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    );
  }

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Code intelligence"
        title="Activity trail"
        description="Domain audit events written alongside each mutation: repository registration, scans, finding transitions, patch decisions and pull request attempts."
        actions={
          <Link to="/code/reports" className="btn-ghost">
            <FileText className="h-4 w-4" />
            Portfolio report
          </Link>
        }
      />

      <Card className="mb-4">
        <div className="grid gap-2 px-4 py-3 sm:grid-cols-[1.4fr_1fr_auto]">
          <Select
            value={repositoryId}
            aria-label="Repository"
            onChange={(event) => {
              setRepositoryId(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All repositories</option>
            {(repositories.data?.items ?? []).map((repository) => (
              <option key={repository.id} value={repository.id}>
                {repository.full_name}
              </option>
            ))}
          </Select>
          <Select
            value={action}
            aria-label="Action"
            onChange={(event) => {
              setAction(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All actions</option>
            {actions.map((value) => (
              <option key={value} value={value}>
                {value.replace(/\./g, ' · ')}
              </option>
            ))}
          </Select>
          <button
            type="button"
            className="btn-subtle"
            disabled={!repositoryId && !action}
            onClick={() => {
              setRepositoryId('');
              setAction('');
              setPage(1);
            }}
          >
            Reset
          </button>
        </div>
      </Card>

      <ErrorNote error={audit.error} />

      {audit.isLoading ? (
        <div className="py-16">
          <Spinner label="Loading activity" />
        </div>
      ) : audit.data && audit.data.items.length > 0 ? (
        <Card>
          <ul className="divide-y divide-line/60">
            {audit.data.items.map((event: CodeAuditEvent) => (
              <li key={event.id} className="flex flex-wrap items-start gap-2 px-4 py-2.5">
                <Activity className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted" />
                <div className="min-w-0 flex-1">
                  <p className="flex flex-wrap items-center gap-1.5 text-xs">
                    <Tag>{event.action.replace(/\./g, ' · ')}</Tag>
                    <span className="text-sub">{event.description}</span>
                  </p>
                  <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
                    <span>{event.actor_label}</span>
                    <span>·</span>
                    <span>{event.entity_type}</span>
                    {event.repository_id ? (
                      <>
                        <span>·</span>
                        <RepoLink
                          repositoryId={event.repository_id}
                          fullName={repositoryName(repositories.data?.items, event.repository_id)}
                        />
                      </>
                    ) : null}
                  </p>
                </div>
                <span className="text-[11px] text-muted">{relativeTime(event.created_at)}</span>
              </li>
            ))}
          </ul>
          <Pagination
            page={audit.data.page}
            pages={audit.data.pages}
            total={audit.data.total}
            onChange={setPage}
          />
        </Card>
      ) : (
        <Card>
          <EmptyState
            icon={<Activity className="h-8 w-8" />}
            title="No activity recorded"
            description="Register a repository, queue a scan or triage a finding — each action writes an audit event."
          />
        </Card>
      )}
    </div>
  );
}

function repositoryName(items: RepositorySummary[] | undefined, id: string): string {
  return items?.find((item) => item.id === id)?.full_name ?? id.slice(0, 8);
}
