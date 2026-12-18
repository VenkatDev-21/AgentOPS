import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Beaker, Globe, Play, ScanLine, ShieldQuestion } from 'lucide-react';
import { useAuth } from '@/app/AuthProvider';
import { api } from '@/lib/api';
import type { AuditModule, ScanJobSummary } from '@/lib/codeTypes';
import { humanize, relativeTime } from '@/lib/format';
import { CapabilityStrip, DemoBadge, RepoLink } from '@/components/code';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  PageHeader,
  Pagination,
  Select,
  Spinner,
  StatusBadge,
  Tag,
  Textarea,
} from '@/components/ui';

type Mode = 'sandbox' | 'demo_fixture' | 'website_health';

const STATUSES = [
  'queued',
  'running',
  'succeeded',
  'failed',
  'blocked',
  'cancelled',
  'deduplicated',
];

/**
 * Scan center (`/code/scans/new`) and scan history (`/code/scans`).
 *
 * The center never starts a scan the worker cannot honour. Demo fixtures are
 * only offered for repositories registered as demo; the sandbox option explains
 * that it will be blocked with `sandbox_not_configured` on this deployment.
 */
export function CodeScansPage({ variant = 'history' }: { variant?: 'new' | 'history' }) {
  const { can } = useAuth();
  const canQueue = can('engineer');
  const [params] = useSearchParams();
  const presetRepository = params.get('repository') ?? '';
  const [repositoryId, setRepositoryId] = useState(presetRepository);
  const [branch, setBranch] = useState('');
  const [commitSha, setCommitSha] = useState('');
  const [mode, setMode] = useState<Mode>('sandbox');
  const [scanners, setScanners] = useState<string[]>([]);
  const [modules, setModules] = useState<string[]>([]);
  const [reason, setReason] = useState('manual scan');
  const [statusFilter, setStatusFilter] = useState('');
  const [repoFilter, setRepoFilter] = useState('');
  const [page, setPage] = useState(1);

  const capabilities = useQuery({ queryKey: ['code-capabilities'], queryFn: api.code.capabilities });
  const catalog = useQuery({ queryKey: ['code-scanners'], queryFn: api.code.scanners, staleTime: 300_000 });
  const auditModules = useQuery({
    queryKey: ['code-audit-modules'],
    queryFn: api.code.auditModules,
    staleTime: 120_000,
  });
  const repositories = useQuery({
    queryKey: ['code-repositories', 'picker'],
    queryFn: () => api.code.repositories.list({ page_size: 200 }),
  });

  const repository = useMemo(
    () => repositories.data?.items.find((item) => item.id === repositoryId),
    [repositories.data, repositoryId],
  );

  const repositoryDetail = useQuery({
    queryKey: ['code-repository', repositoryId],
    queryFn: () => api.code.repositories.get(repositoryId),
    enabled: Boolean(repositoryId),
  });
  const websiteReady = Boolean(
    repositoryDetail.data?.website_url && repositoryDetail.data?.website_authorized,
  );

  useEffect(() => {
    if (!repository) return;
    setMode(repository.is_demo ? 'demo_fixture' : 'sandbox');
    setBranch(repository.default_branch);
  }, [repository]);

  const scans = useQuery({
    queryKey: ['code-scans', statusFilter, repoFilter, page],
    queryFn: () =>
      api.code.scans.list({
        status: statusFilter || undefined,
        repository_id: repoFilter || undefined,
        page,
        page_size: 20,
      }),
    enabled: variant === 'history',
  });

  const queryClient = useQueryClient();
  const navigate = useNavigate();

  const trigger = useMutation({
    mutationFn: () =>
      api.code.scans.trigger(repositoryId, {
        mode,
        branch: mode === 'website_health' ? null : branch.trim() || null,
        commit_sha: mode === 'website_health' ? null : commitSha.trim() || null,
        scanners: mode === 'website_health' ? null : scanners.length > 0 ? scanners : null,
        modules: modules.length > 0 ? modules : null,
        reason: reason.trim() || 'manual scan',
      }),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: ['code-scans'] });
      void queryClient.invalidateQueries({ queryKey: ['code-summary'] });
      navigate(`/code/scans/${result.job.id}`);
    },
  });

  const applicable = useMemo(
    () =>
      (catalog.data ?? []).filter(
        (spec) =>
          !repository ||
          repository.language === 'unknown' ||
          spec.languages.includes(repository.language),
      ),
    [catalog.data, repository],
  );

  const toggleScanner = (key: string) =>
    setScanners((current) =>
      current.includes(key) ? current.filter((item) => item !== key) : [...current, key],
    );

  const toggleModule = (key: string) =>
    setModules((current) =>
      current.includes(key) ? current.filter((item) => item !== key) : [...current, key],
    );
  const moduleOptions: AuditModule[] = auditModules.data ?? [];

  if (variant === 'new') {
    return (
      <div className="animate-fade-up">
        <PageHeader
          eyebrow="Code intelligence"
          title="Scan center"
          description="Queue a scan for one repository. The worker claims jobs atomically; duplicate requests inside five minutes collapse into the existing job."
          actions={
            <>
              <Link to="/code/audit" className="btn-ghost">
                Guided audit
              </Link>
              <Link to="/code/scans" className="btn-ghost">
                <ScanLine className="h-4 w-4" />
                Scan history
              </Link>
            </>
          }
        />

        <ErrorNote error={capabilities.error} />
        <CapabilityStrip capabilities={capabilities.data} />

        <div className="grid gap-3 lg:grid-cols-[1.6fr_1fr]">
          <Card>
            <CardHeader title="New scan" subtitle="Every field is recorded on the job for audit" />
            <div className="space-y-3 px-4 pb-4">
              <ErrorNote error={repositories.error} />

              <Field label="Repository" hint="Only active repositories with scanning enabled can be queued.">
                <Select
                  value={repositoryId}
                  onChange={(event) => setRepositoryId(event.target.value)}
                  disabled={repositories.isLoading}
                >
                  <option value="">Select a repository…</option>
                  {(repositories.data?.items ?? []).map((item) => (
                    <option key={item.id} value={item.id} disabled={item.status !== 'active'}>
                      {item.full_name}
                      {item.is_demo ? ' (demo)' : ''}
                      {item.status !== 'active' ? ` — ${item.status}` : ''}
                    </option>
                  ))}
                </Select>
              </Field>

              {repository ? (
                <div className="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-elevated/40 px-3 py-2 text-[11px] text-muted">
                  <RepoLink repositoryId={repository.id} fullName={repository.full_name} />
                  <Tag>{humanize(repository.language)}</Tag>
                  {repository.is_demo ? <DemoBadge /> : null}
                  <span>{repository.open_findings} open findings</span>
                  <span>· last scan {relativeTime(repository.last_scan_at)}</span>
                  {repository.website_url ? (
                    <span>· website {repository.website_url}</span>
                  ) : null}
                </div>
              ) : null}

              {mode !== 'website_health' ? (
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Branch" hint="Defaults to the repository's default branch.">
                  <Input
                    value={branch}
                    onChange={(event) => setBranch(event.target.value)}
                    placeholder={repository?.default_branch ?? 'main'}
                  />
                </Field>
                <Field label="Commit SHA" hint="Optional. 7–64 hexadecimal characters.">
                  <Input
                    value={commitSha}
                    onChange={(event) => setCommitSha(event.target.value.replace(/[^0-9a-fA-F]/g, ''))}
                    placeholder="optional"
                    maxLength={64}
                  />
                </Field>
              </div>
              ) : null}

              <div>
                <p className="label">Execution mode</p>
                <div className="grid gap-2 sm:grid-cols-3">
                  <button
                    type="button"
                    onClick={() => setMode('sandbox')}
                    className={`flex flex-col items-start gap-1 rounded-lg border px-3 py-2 text-left transition-colors ${
                      mode === 'sandbox' ? 'border-primary/60 bg-primary/5' : 'border-line hover:border-line/80'
                    }`}
                  >
                    <span className="flex items-center gap-1.5 text-xs font-medium text-ink">
                      <ShieldQuestion className="h-3.5 w-3.5 text-primary" />
                      Isolated sandbox
                    </span>
                    <span className="text-[11px] leading-snug text-muted">
                      {capabilities.data?.sandbox_execution
                        ? capabilities.data.sandbox_reason
                        : 'Not provisioned here — the job will be recorded as blocked, not simulated.'}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setMode('demo_fixture')}
                    disabled={!capabilities.data?.demo_scans}
                    className={`flex flex-col items-start gap-1 rounded-lg border px-3 py-2 text-left transition-colors disabled:opacity-50 ${
                      mode === 'demo_fixture' ? 'border-primary/60 bg-primary/5' : 'border-line hover:border-line/80'
                    }`}
                  >
                    <span className="flex items-center gap-1.5 text-xs font-medium text-ink">
                      <Beaker className="h-3.5 w-3.5 text-info" />
                      Demo fixture
                    </span>
                    <span className="text-[11px] leading-snug text-muted">
                      Replays recorded scanner output for demo repositories. Findings are labelled
                      synthetic everywhere they appear.
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setMode('website_health')}
                    disabled={!repository || !websiteReady}
                    className={`flex flex-col items-start gap-1 rounded-lg border px-3 py-2 text-left transition-colors disabled:opacity-50 ${
                      mode === 'website_health'
                        ? 'border-primary/60 bg-primary/5'
                        : 'border-line hover:border-line/80'
                    }`}
                  >
                    <span className="flex items-center gap-1.5 text-xs font-medium text-ink">
                      <Globe className="h-3.5 w-3.5 text-primary" />
                      Authorized website audit
                    </span>
                    <span className="text-[11px] leading-snug text-muted">
                      {capabilities.data?.website_scanning_note ||
                        'Bounded HTTP probes for availability, TLS, security headers, redirects and same-host links. No unrestricted crawling.'}
                    </span>
                  </button>
                </div>
              </div>

              {mode === 'website_health' && repository && !websiteReady ? (
                <div className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-[11px] text-warning">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  This repository has no authorized website URL. An administrator must add a website
                  URL and confirm testing authorization before a website audit can run.
                </div>
              ) : null}
              {mode === 'website_health' && repository && websiteReady ? (
                <div className="rounded-lg border border-line bg-elevated/40 px-3 py-2 text-[11px] text-sub">
                  Target: <span className="mono">{repositoryDetail.data?.website_url}</span> ·
                  authorization recorded. Probes run from the scan worker with SSRF protections,
                  private-address blocking, redirect validation and bounded request limits.
                </div>
              ) : null}

              {mode === 'demo_fixture' && repository && !repository.is_demo ? (
                <div className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-[11px] text-warning">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  {repository.full_name} is not registered as a demo repository, so demo fixtures
                  will be rejected. Register a demo repository or use the sandbox.
                </div>
              ) : null}

              {mode !== 'website_health' ? (
              <div>
                <p className="label">Scanners</p>
                {catalog.isLoading ? (
                  <Spinner label="Loading scanner catalog" />
                ) : applicable.length === 0 ? (
                  <p className="text-xs text-muted">
                    No scanner in the registry targets {repository ? humanize(repository.language) : 'this language'}.
                  </p>
                ) : (
                  <div className="grid gap-1.5 sm:grid-cols-2">
                    {applicable.map((spec) => (
                      <label
                        key={spec.key}
                        className="flex cursor-pointer items-start gap-2 rounded-lg border border-line px-2.5 py-1.5 hover:bg-elevated/40"
                      >
                        <input
                          type="checkbox"
                          className="mt-0.5 h-3.5 w-3.5 accent-[var(--accent)]"
                          checked={scanners.includes(spec.key)}
                          onChange={() => toggleScanner(spec.key)}
                        />
                        <span className="min-w-0">
                          <span className="block text-xs font-medium text-ink">{spec.name}</span>
                          <span className="block text-[11px] text-muted">
                            {spec.category} · {spec.produces}
                            {spec.requires_network ? ' · needs network' : ''}
                          </span>
                        </span>
                      </label>
                    ))}
                  </div>
                )}
                <p className="mt-1 text-[11px] text-muted">
                  None selected means the repository's configured scanner set is used.
                </p>
              </div>
              ) : null}

              <Field label="Reason" hint="Shown in the scan history and the audit trail.">
                <Textarea
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  maxLength={255}
                  className="!min-h-[60px]"
                />
              </Field>

              <details className="rounded-lg border border-line px-3 py-2">
                <summary className="cursor-pointer text-xs font-medium text-sub">
                  Audit modules scope (optional){modules.length > 0 ? ` — ${modules.length} selected` : ''}
                </summary>
                <div className="mt-2 space-y-2">
                  <ErrorNote error={auditModules.error} />
                  {auditModules.isLoading ? (
                    <Spinner label="Loading audit modules" />
                  ) : (
                    <div className="grid gap-1.5 sm:grid-cols-2">
                      {moduleOptions.map((module) => (
                        <label
                          key={module.key}
                          className="flex cursor-pointer items-start gap-2 rounded-lg border border-line px-2.5 py-1.5 hover:bg-elevated/40"
                        >
                          <input
                            type="checkbox"
                            className="mt-0.5 h-3.5 w-3.5 accent-[var(--accent)]"
                            checked={modules.includes(module.key)}
                            onChange={() => toggleModule(module.key)}
                          />
                          <span className="min-w-0">
                            <span className="block text-xs font-medium text-ink">
                              {module.name}
                            </span>
                            <span className="block text-[11px] text-muted">
                              {module.status.replace(/_/g, ' ')} · {module.layer}
                            </span>
                          </span>
                        </label>
                      ))}
                    </div>
                  )}
                  <p className="text-[11px] leading-relaxed text-muted">
                    When set, only scanners allowed by the selected modules run, and the modules are
                    recorded on the job for scope and reporting. For website audits they are
                    recorded for reporting only.
                  </p>
                </div>
              </details>

              <ErrorNote error={trigger.error} />

              <div className="flex items-center justify-end gap-2 border-t border-line pt-3">
                <Link to="/code/scans" className="btn-ghost">
                  Cancel
                </Link>
                {canQueue ? (
                  <Button
                    loading={trigger.isPending}
                    disabled={
                      !repositoryId ||
                      trigger.isSuccess ||
                      (mode === 'website_health' && !websiteReady)
                    }
                    onClick={() => trigger.mutate()}
                  >
                    <Play className="h-4 w-4" />
                    Queue scan
                  </Button>
                ) : (
                  <span className="text-[11px] text-muted">
                    Queueing a scan requires the engineer role.
                  </span>
                )}
              </div>
            </div>
          </Card>

          <div className="space-y-3">
            <Card>
              <CardHeader title="How execution works" />
              <ol className="list-decimal space-y-2 px-6 pb-4 text-[11.5px] leading-relaxed text-sub">
                <li>
                  The request is written to <span className="mono">scan_jobs</span> with status{' '}
                  <span className="mono">queued</span> and a dedupe key scoped to the minute.
                </li>
                <li>
                  A worker claims the row with <span className="mono">FOR UPDATE SKIP LOCKED</span>{' '}
                  (or a guarded update on SQLite) and leases it for five minutes.
                </li>
                <li>
                  Sandbox jobs require a configured runner. Without one, the job transitions to{' '}
                  <span className="mono">blocked</span> with a machine-readable reason — never to a
                  fabricated success.
                </li>
                <li>
                  Findings are fingerprinted per rule/location so a repeat scan updates the existing
                  record instead of duplicating it.
                </li>
                <li>
                  Website audits probe only the authorized repository URL and same-host links and
                  assets, recording status codes, redirects, TLS and security headers as evidence.
                </li>
              </ol>
            </Card>
            <Card>
              <CardHeader title="Worker" subtitle="Required for any job to leave the queue" />
              <div className="px-4 pb-4 text-[11.5px] leading-relaxed text-sub">
                Run <span className="mono">python -m app.worker.scan_worker</span> in the backend
                environment, or the <span className="mono">worker</span> service in docker compose.
                Queued jobs stay queued until a worker claims them.
              </div>
            </Card>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Code intelligence"
        title="Scan history"
        description="Every scan attempt, including blocked and failed ones. Blocked jobs keep their reason so an operator can tell configuration gaps from code problems."
        actions={
          <Link to="/code/scans/new" className="btn-primary">
            <ScanLine className="h-4 w-4" />
            Scan center
          </Link>
        }
      />

      <Card className="mb-4">
        <div className="grid gap-2 px-4 py-3 sm:grid-cols-[1fr_1fr_auto]">
          <Select
            value={repoFilter}
            aria-label="Filter by repository"
            onChange={(event) => {
              setRepoFilter(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All repositories</option>
            {(repositories.data?.items ?? []).map((item) => (
              <option key={item.id} value={item.id}>
                {item.full_name}
              </option>
            ))}
          </Select>
          <Select
            value={statusFilter}
            aria-label="Filter by status"
            onChange={(event) => {
              setStatusFilter(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All statuses</option>
            {STATUSES.map((status) => (
              <option key={status} value={status}>
                {humanize(status)}
              </option>
            ))}
          </Select>
          <Button
            variant="subtle"
            disabled={!statusFilter && !repoFilter}
            onClick={() => {
              setStatusFilter('');
              setRepoFilter('');
              setPage(1);
            }}
          >
            Reset
          </Button>
        </div>
      </Card>

      <ErrorNote error={scans.error} />

      {scans.isLoading ? (
        <div className="py-16">
          <Spinner label="Loading scans" />
        </div>
      ) : scans.data && scans.data.items.length > 0 ? (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-sm">
              <thead>
                <tr className="border-b border-line text-left text-[10px] uppercase tracking-[0.1em] text-muted">
                  <th className="px-4 py-2 font-medium">Scan</th>
                  <th className="px-4 py-2 font-medium">Repository</th>
                  <th className="px-4 py-2 font-medium">Mode</th>
                  <th className="px-4 py-2 font-medium">Trigger</th>
                  <th className="px-4 py-2 font-medium">Queued</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60">
                {scans.data.items.map((job: ScanJobSummary) => (
                  <tr key={job.id} className="hover:bg-elevated/40">
                    <td className="px-4 py-2.5">
                      <span className="mono text-[11px] text-sub">{job.id.slice(0, 8)}</span>
                      {job.is_demo ? <DemoBadge /> : null}
                    </td>
                    <td className="px-4 py-2.5">
                      <RepoLink repositoryId={job.repository_id} fullName={job.repository_full_name} />
                      <p className="text-[11px] text-muted">{job.branch}</p>
                    </td>
                    <td className="px-4 py-2.5 text-xs text-sub">
                      {job.execution_mode.replace(/_/g, ' ')}
                    </td>
                    <td className="px-4 py-2.5 text-xs text-sub">{job.trigger}</td>
                    <td className="px-4 py-2.5 text-xs text-sub">{relativeTime(job.queued_at ?? job.created_at)}</td>
                    <td className="px-4 py-2.5">
                      <StatusBadge status={job.status} />
                      {job.blocked_reason ? (
                        <p className="mt-0.5 text-[11px] text-warning">
                          {job.blocked_reason.replace(/_/g, ' ')}
                        </p>
                      ) : null}
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <Link
                        to={`/code/scans/${job.id}`}
                        className="btn-ghost !px-2 !py-1 text-xs"
                      >
                        Open
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={scans.data.page}
            pages={scans.data.pages}
            total={scans.data.total}
            onChange={setPage}
          />
        </Card>
      ) : (
        <Card>
          <EmptyState
            icon={<ScanLine className="h-8 w-8" />}
            title="No scans recorded"
            description="Queue a scan from the scan center. Without a worker the job stays queued; without a sandbox it is blocked."
            action={
              <Link to="/code/scans/new" className="btn-primary">
                Open scan center
              </Link>
            }
          />
        </Card>
      )}
    </div>
  );
}
