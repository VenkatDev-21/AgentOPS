import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Beaker,
  FileCode2,
  FileText,
  Globe,
  Play,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { api } from '@/lib/api';
import type { AuditModule, RepositorySummary } from '@/lib/codeTypes';
import { cx, humanize, relativeTime } from '@/lib/format';
import { useAuth } from '@/app/AuthProvider';
import {
  CapabilityStrip,
  DemoBadge,
  KindTag,
  LayerTags,
  Location,
  RepoLink,
} from '@/components/code';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  KeyValue,
  PageHeader,
  ProgressBar,
  Select,
  Spinner,
  Stat,
  StatusBadge,
  Tag,
} from '@/components/ui';

type Mode = 'website_health' | 'sandbox' | 'demo_fixture';

const MODULE_STATUS_TONE: Record<string, string> = {
  supported: 'border-success/30 bg-success/10 text-success',
  partial: 'border-info/30 bg-info/10 text-info',
  requires_configuration: 'border-warning/30 bg-warning/10 text-warning',
  unsupported: 'border-line bg-elevated text-muted',
};

const CHECK_STATUS_TONE: Record<string, string> = {
  supported: 'text-success',
  requires_configuration: 'text-warning',
  unsupported: 'text-muted',
};

const MODULE_STATUS_LABEL: Record<string, string> = {
  supported: 'Supported',
  partial: 'Partial',
  requires_configuration: 'Requires configuration',
  unsupported: 'Unsupported',
};

function ModuleStatusChip({ status }: { status: string }) {
  return (
    <span
      className={cx(
        'inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide',
        MODULE_STATUS_TONE[status] ?? MODULE_STATUS_TONE.unsupported,
      )}
    >
      {MODULE_STATUS_LABEL[status] ?? humanize(status)}
    </span>
  );
}

export function CodeAuditWorkflowPage() {
  const { can } = useAuth();
  const canQueue = can('engineer');
  const isAdmin = can('admin');
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();

  const [repositoryId, setRepositoryId] = useState(params.get('repository') ?? '');
  const [scanId, setScanId] = useState(params.get('scan') ?? '');
  const [selectedModules, setSelectedModules] = useState<string[] | null>(null);
  const [mode, setMode] = useState<Mode>('sandbox');
  const [modeTouched, setModeTouched] = useState(false);
  const [branch, setBranch] = useState('');
  const [commitSha, setCommitSha] = useState('');
  const [reason, setReason] = useState('guided audit');

  useEffect(() => {
    const next = new URLSearchParams();
    if (repositoryId) next.set('repository', repositoryId);
    if (scanId) next.set('scan', scanId);
    setParams(next, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [repositoryId, scanId]);

  const repositories = useQuery({
    queryKey: ['code-repositories', 'audit-picker'],
    queryFn: () => api.code.repositories.list({ page_size: 200 }),
  });

  const repoItems: RepositorySummary[] = repositories.data?.items ?? [];
  const repository = useMemo(
    () => repoItems.find((item) => item.id === repositoryId) ?? null,
    [repoItems, repositoryId],
  );

  const capabilities = useQuery({ queryKey: ['code-capabilities'], queryFn: api.code.capabilities });
  const modulesQuery = useQuery({
    queryKey: ['code-audit-modules'],
    queryFn: api.code.auditModules,
    staleTime: 120_000,
  });
  const catalog = useQuery({
    queryKey: ['code-scanners'],
    queryFn: api.code.scanners,
    staleTime: 300_000,
  });

  const repositoryDetail = useQuery({
    queryKey: ['code-repository', repositoryId],
    queryFn: () => api.code.repositories.get(repositoryId),
    enabled: Boolean(repositoryId),
  });

  useEffect(() => {
    setModeTouched(false);
    setBranch(repository?.default_branch ?? '');
    setCommitSha('');
    setScanId('');
  }, [repositoryId, repository?.default_branch]);

  const websiteReady = Boolean(
    repositoryDetail.data?.website_url && repositoryDetail.data?.website_authorized,
  );

  useEffect(() => {
    if (!repository || modeTouched) return;
    if (websiteReady) setMode('website_health');
    else if (repository.is_demo && capabilities.data?.demo_scans) setMode('demo_fixture');
    else setMode('sandbox');
  }, [repository, websiteReady, capabilities.data?.demo_scans, modeTouched]);

  const modules: AuditModule[] = modulesQuery.data ?? [];
  const defaultSelection = useMemo(
    () => modules.filter((m) => m.status === 'supported' || m.status === 'partial').map((m) => m.key),
    [modules],
  );
  const selectedKeys = selectedModules ?? defaultSelection;
  const selectedDefs = useMemo(
    () => modules.filter((module) => selectedKeys.includes(module.key)),
    [modules, selectedKeys],
  );
  const toggleModule = (key: string) =>
    setSelectedModules(
      selectedKeys.includes(key) ? selectedKeys.filter((item) => item !== key) : [...selectedKeys, key],
    );

  const applicableScannerKeys = useMemo(
    () =>
      new Set(
        (catalog.data ?? [])
          .filter(
            (spec) =>
              !repository ||
              repository.language === 'unknown' ||
              spec.languages.includes(repository.language),
          )
          .map((spec) => spec.key),
      ),
    [catalog.data, repository],
  );

  const baseScannerKeys = useMemo(() => {
    const configured = repositoryDetail.data?.scanners ?? [];
    return new Set(configured.length > 0 ? configured : Array.from(applicableScannerKeys));
  }, [repositoryDetail.data, applicableScannerKeys]);

  const moduleScannerKeys = useMemo(() => {
    const keys = new Set<string>();
    selectedDefs.forEach((module) => module.scanners.forEach((key) => keys.add(key)));
    return keys;
  }, [selectedDefs]);

  const runtimeScanners = useMemo(
    () => Array.from(moduleScannerKeys).filter((key) => baseScannerKeys.has(key)).sort(),
    [moduleScannerKeys, baseScannerKeys],
  );

  const websiteMode = mode === 'website_health';
  const demoAllowed = Boolean(repository?.is_demo && capabilities.data?.demo_scans);
  const noRuntimeScanner =
    !websiteMode &&
    ((selectedKeys.length > 0 && runtimeScanners.length === 0) ||
      (selectedKeys.length === 0 && baseScannerKeys.size === 0));

  const findings = useQuery({
    queryKey: ['code-repository-findings', 'workflow', repositoryId],
    queryFn: () =>
      api.code.findings.list({
        repository_id: repositoryId,
        open_only: true,
        sort: 'severity',
        page_size: 8,
      }),
    enabled: Boolean(repositoryId),
  });

  const recentScans = useQuery({
    queryKey: ['code-repository-scans', 'workflow', repositoryId],
    queryFn: () => api.code.scans.forRepository(repositoryId, { page_size: 5 }),
    enabled: Boolean(repositoryId),
  });

  const trigger = useMutation({
    mutationFn: () =>
      api.code.scans.trigger(repositoryId, {
        mode,
        branch: websiteMode ? null : branch.trim() || null,
        commit_sha: websiteMode ? null : commitSha.trim() || null,
        scanners: null,
        modules: selectedKeys.length > 0 ? selectedKeys : null,
        reason: reason.trim() || 'guided audit',
      }),
    onSuccess: (result) => {
      setScanId(result.job.id);
      void queryClient.invalidateQueries({ queryKey: ['code-scans'] });
      void queryClient.invalidateQueries({ queryKey: ['code-repository-scans'] });
      void queryClient.invalidateQueries({ queryKey: ['code-summary'] });
    },
  });

  const moduleKey = selectedKeys.join(',');
  useEffect(() => {
    trigger.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [repositoryId, mode, moduleKey]);

  const scan = useQuery({
    queryKey: ['code-scan', scanId],
    queryFn: () => api.code.scans.get(scanId),
    enabled: Boolean(scanId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === 'queued' || status === 'running' ? 4_000 : false;
    },
  });

  const cancelScan = useMutation({
    mutationFn: () => api.code.scans.cancel(scanId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['code-scan', scanId] });
      void queryClient.invalidateQueries({ queryKey: ['code-scans'] });
    },
  });

  const queueDisabled =
    !repositoryId ||
    !repository ||
    repository.status !== 'active' ||
    trigger.isPending ||
    (websiteMode && !websiteReady) ||
    (mode === 'demo_fixture' && !demoAllowed) ||
    noRuntimeScanner;

  const job = scan.data;
  const jobActive = job?.status === 'queued' || job?.status === 'running';
  const completedChecks = job?.checks_completed ?? 0;
  const totalChecks = job?.checks_total ?? 0;

  const supportedCount = modules.filter(
    (m) => m.status === 'supported' || m.status === 'partial',
  ).length;

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Guided audit"
        title="Run a security & quality audit"
        description="Connections → scope → run → findings → report. Every stage shows what is supported, blocked or unsupported on this deployment, and queued work is never shown as completed."
        actions={
          <>
            <Link to="/code/connections" className="btn-ghost">
              Connections
            </Link>
            {repositoryId ? (
              <Link
                to={`/code/reports/audit?repository=${repositoryId}`}
                className="btn-primary"
              >
                <FileText className="h-4 w-4" />
                Final report
              </Link>
            ) : null}
          </>
        }
      />

      {/* Stepper */}
      <div className="mb-4 grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
        {[
          { n: '1', title: 'Connections', hint: 'Website + GitHub', to: '/code/connections' },
          { n: '2', title: 'Audit scope', hint: 'Modules & checks', to: null },
          { n: '3', title: 'Run audit', hint: 'Queue & progress', to: null },
          { n: '4', title: 'Findings', hint: 'Evidence & AI analysis', to: null },
          { n: '5', title: 'Final report', hint: 'Executive output', to: repositoryId ? `/code/reports/audit?repository=${repositoryId}` : null },
        ].map((step) => (
          <div
            key={step.n}
            className="flex items-center gap-2.5 rounded-xl border border-line bg-surface/60 px-3 py-2"
          >
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-primary/40 bg-primary/10 text-[11px] font-semibold text-primary">
              {step.n}
            </span>
            <div className="min-w-0">
              <p className="text-xs font-medium text-ink">{step.title}</p>
              {step.to ? (
                <Link to={step.to} className="text-[10.5px] text-primary hover:underline">
                  {step.hint}
                </Link>
              ) : (
                <p className="text-[10.5px] text-muted">{step.hint}</p>
              )}
            </div>
          </div>
        ))}
      </div>

      <ErrorNote error={capabilities.error} />
      <CapabilityStrip capabilities={capabilities.data} />

      {/* Target selection */}
      <Card className="mb-3">
        <CardHeader
          title="Audit target"
          subtitle="One repository record carries the website URL, GitHub link, findings and reports"
          action={
            <Link to="/code/connections" className="btn-ghost !px-2 !py-1 text-xs">
              Manage connections
            </Link>
          }
        />
        <div className="space-y-3 px-4 pb-4">
          <ErrorNote error={repositories.error} />
          <Field label="Repository" hint="Select the repository (or website-only record) to audit.">
            <Select
              value={repositoryId}
              onChange={(event) => setRepositoryId(event.target.value)}
              disabled={repositories.isLoading}
            >
              <option value="">Select a repository…</option>
              {repoItems.map((item) => (
                <option key={item.id} value={item.id} disabled={item.status !== 'active'}>
                  {item.full_name}
                  {item.is_demo ? ' (demo)' : ''}
                  {item.status !== 'active' ? ` — ${item.status}` : ''}
                </option>
              ))}
            </Select>
          </Field>

          {repository ? (
            <div className="grid gap-3 rounded-lg border border-line bg-elevated/40 px-3 py-2.5 sm:grid-cols-2 xl:grid-cols-4">
              <KeyValue label="Repository">
                <span className="flex flex-wrap items-center gap-1.5">
                  <RepoLink repositoryId={repository.id} fullName={repository.full_name} />
                  {repository.is_demo ? <DemoBadge /> : null}
                </span>
              </KeyValue>
              <KeyValue label="Website">
                {repositoryDetail.isLoading ? (
                  'checking…'
                ) : websiteReady ? (
                  <span className="text-success">authorized · ready</span>
                ) : repositoryDetail.data?.website_url ? (
                  <span className="text-warning">registered · not authorized</span>
                ) : (
                  <span className="text-muted">not registered</span>
                )}
              </KeyValue>
              <KeyValue label="GitHub link">
                {repositoryDetail.isLoading ? (
                  'checking…'
                ) : repositoryDetail.data?.github_linked ? (
                  <span className="text-success">linked via installation</span>
                ) : (
                  <span className="text-muted">not linked</span>
                )}
              </KeyValue>
              <KeyValue label="Default branch">{repository.default_branch}</KeyValue>
              {repository.website_url ? (
                <div className="sm:col-span-2 xl:col-span-4 text-[11px] text-muted">
                  Website URL: <span className="mono">{repository.website_url}</span>
                  {repository.last_website_scan_at ? (
                    <> · last website audit {relativeTime(repository.last_website_scan_at)}</>
                  ) : (
                    <> · no website audit recorded yet</>
                  )}
                </div>
              ) : null}
            </div>
          ) : (
            <p className="text-[11px] text-muted">
              No target selected. Register a website or connect a GitHub repository on the{' '}
              <Link to="/code/connections" className="text-primary hover:underline">
                Connections page
              </Link>
              .
            </p>
          )}
          <ErrorNote error={repositoryDetail.error} />
        </div>
      </Card>

      {/* Scope selection */}
      <div className="mb-3 grid gap-3 xl:grid-cols-[1.5fr_1fr]">
        <Card>
          <CardHeader
            title="Audit scope"
            subtitle={`${selectedKeys.length} of ${modules.length} modules selected · ${supportedCount} runnable on this deployment`}
            action={
              <div className="flex items-center gap-1.5">
                <Button
                  variant="ghost"
                  className="!px-2 !py-1 text-xs"
                  disabled={modules.length === 0}
                  onClick={() => setSelectedModules(modules.map((m) => m.key))}
                >
                  Select all
                </Button>
                <Button
                  variant="ghost"
                  className="!px-2 !py-1 text-xs"
                  disabled={modules.length === 0}
                  onClick={() => setSelectedModules([])}
                >
                  Clear
                </Button>
              </div>
            }
          />
          <div className="space-y-2 px-4 pb-4">
            <ErrorNote error={modulesQuery.error} />
            {modulesQuery.isLoading ? (
              <Spinner label="Loading audit modules" />
            ) : modules.length === 0 ? (
              <p className="text-xs text-muted">No audit modules are available from the server.</p>
            ) : (
              modules.map((module) => {
                const checked = selectedKeys.includes(module.key);
                return (
                  <div
                    key={module.key}
                    className={cx(
                      'rounded-lg border px-3 py-2.5 transition-colors',
                      checked ? 'border-primary/50 bg-primary/5' : 'border-line',
                    )}
                  >
                    <label className="flex cursor-pointer items-start gap-2.5">
                      <input
                        type="checkbox"
                        className="mt-0.5 h-3.5 w-3.5 accent-[var(--accent)]"
                        checked={checked}
                        onChange={() => toggleModule(module.key)}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-xs font-medium text-ink">{module.name}</span>
                          <ModuleStatusChip status={module.status} />
                          <LayerTags layers={[module.layer]} />
                        </div>
                        <p className="mt-0.5 text-[11px] leading-relaxed text-muted">
                          {module.description}
                        </p>
                        <ul className="mt-1.5 space-y-1">
                          {module.checks.map((check) => (
                            <li key={check.key} className="flex items-start gap-1.5 text-[11px]">
                              <span
                                className={cx(
                                  'mt-[3px] h-1.5 w-1.5 shrink-0 rounded-full',
                                  check.status === 'supported'
                                    ? 'bg-success'
                                    : check.status === 'requires_configuration'
                                      ? 'bg-warning'
                                      : 'bg-muted',
                                )}
                              />
                              <span className="min-w-0 text-sub">
                                {check.name}{' '}
                                <span
                                  className={cx(
                                    'font-medium',
                                    CHECK_STATUS_TONE[check.status] ?? 'text-muted',
                                  )}
                                >
                                  · {check.status.replace(/_/g, ' ')}
                                </span>
                                {check.note ? (
                                  <span className="block text-[10.5px] leading-snug text-muted">
                                    {check.note}
                                  </span>
                                ) : null}
                              </span>
                            </li>
                          ))}
                        </ul>
                        {module.requirements.length > 0 ? (
                          <p className="mt-1 text-[10.5px] text-muted">
                            <span className="font-medium text-sub">Requires:</span>{' '}
                            {module.requirements.join(' ')}
                          </p>
                        ) : null}
                        {module.notes ? (
                          <p className="mt-0.5 text-[10.5px] leading-snug text-muted">{module.notes}</p>
                        ) : null}
                      </div>
                    </label>
                  </div>
                );
              })
            )}
          </div>
        </Card>

        {/* Run panel */}
        <div className="space-y-3">
          <Card>
            <CardHeader title="Run the audit" subtitle="Queue a scan for the selected modules" />
            <div className="space-y-3 px-4 pb-4">
              <div>
                <p className="label">Execution mode</p>
                <div className="space-y-2">
                  <button
                    type="button"
                    disabled={!websiteReady}
                    onClick={() => {
                      setMode('website_health');
                      setModeTouched(true);
                    }}
                    className={cx(
                      'flex w-full flex-col items-start gap-0.5 rounded-lg border px-3 py-2 text-left transition-colors disabled:opacity-50',
                      mode === 'website_health' ? 'border-primary/60 bg-primary/5' : 'border-line',
                    )}
                  >
                    <span className="flex items-center gap-1.5 text-xs font-medium text-ink">
                      <Globe className="h-3.5 w-3.5 text-primary" />
                      Deployed website audit
                    </span>
                    <span className="text-[11px] leading-snug text-muted">
                      {websiteReady
                        ? 'Bounded HTTP probes (TLS, security headers, cookies, redirects, same-host links/API responses) against the authorized URL.'
                        : 'Requires an authorized website URL on the repository — configure it on the Connections page.'}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setMode('sandbox');
                      setModeTouched(true);
                    }}
                    className={cx(
                      'flex w-full flex-col items-start gap-0.5 rounded-lg border px-3 py-2 text-left transition-colors',
                      mode === 'sandbox' ? 'border-primary/60 bg-primary/5' : 'border-line',
                    )}
                  >
                    <span className="flex items-center gap-1.5 text-xs font-medium text-ink">
                      <ShieldCheck className="h-3.5 w-3.5 text-primary" />
                      Repository scan in isolated sandbox
                    </span>
                    <span className="text-[11px] leading-snug text-muted">
                      {capabilities.data?.sandbox_execution
                        ? capabilities.data.sandbox_reason
                        : 'No sandbox runner is configured. The job is recorded as blocked (not simulated, not counted as completed).'}
                    </span>
                  </button>
                  <button
                    type="button"
                    disabled={!demoAllowed}
                    onClick={() => {
                      setMode('demo_fixture');
                      setModeTouched(true);
                    }}
                    className={cx(
                      'flex w-full flex-col items-start gap-0.5 rounded-lg border px-3 py-2 text-left transition-colors disabled:opacity-50',
                      mode === 'demo_fixture' ? 'border-primary/60 bg-primary/5' : 'border-line',
                    )}
                  >
                    <span className="flex items-center gap-1.5 text-xs font-medium text-ink">
                      <Beaker className="h-3.5 w-3.5 text-info" />
                      Demo fixture replay
                    </span>
                    <span className="text-[11px] leading-snug text-muted">
                      Only for repositories registered as demo; every finding is labelled synthetic.
                    </span>
                  </button>
                </div>
              </div>

              {!websiteMode ? (
                <div className="grid gap-2 sm:grid-cols-2">
                  <Field label="Branch">
                    <Input
                      value={branch}
                      onChange={(event) => setBranch(event.target.value)}
                      placeholder={repository?.default_branch ?? 'main'}
                      maxLength={160}
                    />
                  </Field>
                  <Field label="Commit SHA">
                    <Input
                      value={commitSha}
                      onChange={(event) =>
                        setCommitSha(event.target.value.replace(/[^0-9a-fA-F]/g, ''))
                      }
                      placeholder="optional"
                      maxLength={64}
                    />
                  </Field>
                </div>
              ) : null}

              <Field label="Reason" hint="Recorded on the job and the audit trail.">
                <Input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={255} />
              </Field>

              {websiteMode ? (
                <div className="rounded-lg border border-line bg-elevated/40 px-3 py-2 text-[11px] text-sub">
                  The deployed website audit probes only{' '}
                  <span className="mono">{repositoryDetail.data?.website_url}</span> and same-host
                  assets. Selected modules are recorded on the job for scope and reporting.
                </div>
              ) : null}

              {mode === 'sandbox' && capabilities.data && !capabilities.data.sandbox_execution ? (
                <div className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-[11px] text-warning">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  The sandbox is not provisioned. Queueing records an honest blocked job with reason
                  sandbox not configured; no scanner runs and no result is fabricated.
                </div>
              ) : null}

              {!websiteMode && selectedKeys.length > 0 && runtimeScanners.length > 0 ? (
                <p className="text-[11px] text-muted">
                  Repository scanners in scope for the selected modules:{' '}
                  <span className="mono">{runtimeScanners.join(', ')}</span>
                </p>
              ) : null}

              {selectedKeys.length > 0 &&
              !websiteMode &&
              runtimeScanners.length === 0 ? (
                <div className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-[11px] text-warning">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  None of the selected modules&apos; scanners target this repository
                  {repository ? ` (${humanize(repository.language)})` : ''}. Choose modules with
                  deployed checks or switch to the deployed website audit.
                </div>
              ) : null}

              {!websiteMode &&
              selectedKeys.length === 0 &&
              !repositoryDetail.isLoading &&
              baseScannerKeys.size === 0 ? (
                <div className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-[11px] text-warning">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  No scanner applies to this repository. Select modules with deployed checks or
                  use the deployed website audit.
                </div>
              ) : null}

              {mode === 'demo_fixture' && repository && !repository.is_demo ? (
                <div className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-[11px] text-warning">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  {repository.full_name} is not registered as a demo repository.
                </div>
              ) : null}

              <ErrorNote error={trigger.error} />

              {canQueue ? (
                <Button
                  className="w-full"
                  loading={trigger.isPending}
                  disabled={queueDisabled}
                  onClick={() => trigger.mutate()}
                >
                  <Play className="h-4 w-4" />
                  {selectedKeys.length > 0
                    ? `Queue audit (${selectedKeys.length} module${selectedKeys.length === 1 ? '' : 's'})`
                    : 'Queue audit'}
                </Button>
              ) : (
                <p className="text-[11px] text-muted">
                  Queueing a scan requires the engineer role.
                </p>
              )}
              {!isAdmin ? null : repository && !websiteReady ? (
                <p className="text-[11px] text-muted">
                  Add/authorize the website on{' '}
                  <Link to="/code/connections" className="text-primary hover:underline">
                    Connections
                  </Link>{' '}
                  to enable deployed website audits.
                </p>
              ) : null}
            </div>
          </Card>
        </div>
      </div>

      {/* Job progress */}
      {scanId ? (
        <Card className="mb-3">
          <CardHeader
            title="Scan progress"
            subtitle={
              job
                ? `${job.execution_mode.replace(/_/g, ' ')} · ${job.branch}`
                : 'Loading scan record'
            }
            action={
              job ? (
                <div className="flex items-center gap-1.5">
                  {jobActive && canQueue ? (
                    <Button
                      variant="danger"
                      className="!px-2 !py-1 text-xs"
                      loading={cancelScan.isPending}
                      onClick={() => cancelScan.mutate()}
                    >
                      Cancel scan
                    </Button>
                  ) : null}
                  <Link
                    to={`/code/scans/${job.id}`}
                    className="btn-ghost !px-2 !py-1 text-xs"
                  >
                    Evidence &amp; scan detail
                  </Link>
                </div>
              ) : undefined
            }
          />
          <div className="space-y-3 px-4 pb-4">
            <ErrorNote error={scan.error} />
            <ErrorNote error={cancelScan.error} />
            {scan.isLoading ? (
              <Spinner label="Loading scan" />
            ) : job ? (
              <>
                {trigger.data?.deduplicated ? (
                  <div className="rounded-lg border border-info/30 bg-info/5 px-3 py-2 text-[11px] text-info">
                    Deduplicated onto an active job queued in the last five minutes — nothing was
                    queued twice.
                  </div>
                ) : null}
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={job.status} />
                  {job.is_demo ? <DemoBadge /> : null}
                  <Tag>{humanize(job.execution_mode)}</Tag>
                  <Tag>stage: {job.stage ? humanize(job.stage) : humanize(job.status)}</Tag>
                  {job.audit_modules && job.audit_modules.length > 0 ? (
                    <Tag>{job.audit_modules.length} module(s) in scope</Tag>
                  ) : null}
                  <span className="text-[11px] text-muted">
                    queued {relativeTime(job.queued_at ?? job.created_at)}
                  </span>
                </div>
                {job.status === 'queued' ? (
                  <p className="text-[11.5px] text-info">
                    Queued — waiting for a scan worker to claim this job. Nothing is complete yet;
                    this panel refreshes every few seconds.
                  </p>
                ) : null}
                {job.blocked_reason ? (
                  <div className="rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-[12px] text-warning">
                    Blocked: {job.blocked_reason.replace(/_/g, ' ')}. The job never ran; nothing was
                    recorded as a scan result.
                  </div>
                ) : null}
                {job.error ? (
                  <div className="rounded-lg border border-critical/30 bg-critical/10 px-3 py-2 text-[12px] text-critical">
                    {job.error}
                  </div>
                ) : null}
                {jobActive ? (
                  <div>
                    <ProgressBar value={job.progress} />
                    <p className="mt-1 text-[11px] text-muted">
                      {job.progress}% reported by the worker
                      {totalChecks > 0 ? ` · ${completedChecks} of ${totalChecks} checks completed` : ''}
                    </p>
                  </div>
                ) : null}
                <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                  <Stat label="Findings created" value={job.findings_created} hint="new fingerprints" />
                  <Stat label="Findings updated" value={job.findings_updated} hint="re-confirmed" />
                  <Stat
                    label="Checks completed"
                    value={totalChecks > 0 ? `${completedChecks}/${totalChecks}` : job.executions.length}
                    hint={totalChecks > 0 ? 'reported by worker' : 'scanner executions'}
                  />
                  <Stat
                    label="Blocked checks"
                    value={(job.blocked_checks ?? []).length}
                    tone={(job.blocked_checks ?? []).length > 0 ? 'text-warning' : 'text-ink'}
                    hint="unsupported or unconfigured"
                  />
                </div>
                {job.blocked_checks && job.blocked_checks.length > 0 ? (
                  <div>
                    <p className="mb-1 text-[11px] font-medium uppercase tracking-[0.08em] text-warning">
                      Blocked checks and reasons
                    </p>
                    <ul className="space-y-1">
                      {job.blocked_checks.map((check, index) => (
                        <li
                          key={`${check.scanner}-${index}`}
                          className="rounded border border-warning/25 bg-warning/5 px-2.5 py-1.5 text-[11px] text-warning"
                        >
                          <span className="mono">{check.scanner}</span> — {check.reason}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {job.audit_modules && job.audit_modules.length > 0 ? (
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
                    <span>Audit modules recorded:</span>
                    {job.audit_modules.map((key) => (
                      <Tag key={key}>
                        {modules.find((m) => m.key === key)?.name ?? key}
                      </Tag>
                    ))}
                  </div>
                ) : null}
                <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3 text-[11px]">
                  <Link
                    to={`/code/scans/new?repository=${job.repository_id}`}
                    className="btn-ghost !px-2 !py-1 text-xs"
                  >
                    Retry in scan center
                  </Link>
                  <Link
                    to={`/code/findings?repository=${job.repository_id}`}
                    className="btn-ghost !px-2 !py-1 text-xs"
                  >
                    <ShieldAlert className="h-3.5 w-3.5" />
                    Findings explorer
                  </Link>
                </div>
              </>
            ) : (
              <p className="text-xs text-muted">Scan record could not be loaded.</p>
            )}
          </div>
        </Card>
      ) : null}

      {/* Findings preview + report */}
      <div className="grid gap-3 xl:grid-cols-[1.5fr_1fr]">
        <Card>
          <CardHeader
            title="Findings for this target"
            subtitle="Open findings with affected layer, evidence location and investigation link"
            action={
              repositoryId ? (
                <Link
                  to={`/code/findings?repository=${repositoryId}`}
                  className="btn-ghost !px-2 !py-1 text-xs"
                >
                  Open explorer
                </Link>
              ) : undefined
            }
          />
          <ErrorNote error={findings.error} />
          {!repositoryId ? (
            <div className="px-4 pb-4 text-xs text-muted">Select a target to see findings.</div>
          ) : findings.isLoading ? (
            <div className="px-4 pb-4">
              <Spinner label="Loading findings" />
            </div>
          ) : findings.data && findings.data.items.length > 0 ? (
            <ul className="divide-y divide-line/60">
              {findings.data.items.map((finding) => (
                <li key={finding.id} className="px-4 py-2.5 text-xs">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <StatusBadge status={finding.severity} />
                    <Link
                      to={`/code/findings/${finding.id}`}
                      className="font-medium text-ink hover:text-primary"
                    >
                      {finding.title}
                    </Link>
                    <KindTag kind={finding.kind} />
                    {finding.is_demo ? <DemoBadge /> : null}
                    <StatusBadge status={finding.status} />
                    <span className="ml-auto text-[11px] text-muted">
                      {relativeTime(finding.last_seen_at)}
                    </span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-muted">
                    <span className="mono">{finding.rule_id}</span>
                    <LayerTags
                      layers={
                        finding.affected_layers && finding.affected_layers.length > 0
                          ? finding.affected_layers
                          : undefined
                      }
                    />
                    <Location path={finding.file_path} line={finding.start_line} />
                    <span>confidence {Math.round(finding.confidence * 100)}%</span>
                  </div>
                  {finding.detection_source ? (
                    <p className="mt-0.5 text-[11px] text-muted">
                      Detection source: {finding.detection_source}
                    </p>
                  ) : null}
                  <div className="mt-1 flex flex-wrap items-center gap-2">
                    <Link
                      to={`/code/findings/${finding.id}`}
                      className="text-[11px] font-medium text-primary hover:underline"
                    >
                      Open AI investigation workspace →
                    </Link>
                    {finding.primary_layer ? (
                      <span className="text-[10.5px] text-muted">
                        Primary layer: {humanize(finding.primary_layer)}
                      </span>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="px-4 pb-4">
              <EmptyState
                icon={<ShieldAlert className="h-7 w-7" />}
                title="No open findings on this target yet"
                description="Run a scan above. Findings appear here only after a scanner actually records them."
              />
            </div>
          )}
        </Card>

        <div className="space-y-3">
          <Card>
            <CardHeader title="Recent scans" subtitle="History including queued, blocked and failed jobs" />
            <ErrorNote error={recentScans.error} />
            {!repositoryId ? (
              <div className="px-4 pb-4 text-xs text-muted">Select a target to see scan history.</div>
            ) : recentScans.data && recentScans.data.items.length > 0 ? (
              <ul className="divide-y divide-line/60">
                {recentScans.data.items.map((item) => (
                  <li key={item.id} className="flex flex-wrap items-center gap-2 px-4 py-2 text-xs">
                    <StatusBadge status={item.status} />
                    <span className="text-sub">{item.execution_mode.replace(/_/g, ' ')}</span>
                    {item.is_demo ? <DemoBadge /> : null}
                    <span className="text-[11px] text-muted">{relativeTime(item.created_at)}</span>
                    <Link
                      to={`/code/scans/${item.id}`}
                      className="ml-auto text-primary hover:underline"
                    >
                      open
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="px-4 pb-4 text-xs text-muted">No scans recorded for this target.</div>
            )}
          </Card>

          <Card>
            <CardHeader title="Final report" subtitle="Executive summary, findings by severity and layer, evidence, fixes, validation and residual risks" />
            <div className="space-y-2 px-4 pb-4 text-xs text-sub">
              <p className="text-[11px] leading-relaxed text-muted">
                The report is generated from persisted findings and patch records. Unsupported
                checks and blocked validation are listed explicitly rather than omitted.
              </p>
              {repositoryId ? (
                <Link
                  to={`/code/reports/audit?repository=${repositoryId}`}
                  className="btn-primary !px-3 !py-1.5 text-xs"
                >
                  <FileCode2 className="h-3.5 w-3.5" />
                  Open final report
                </Link>
              ) : (
                <p className="text-[11px] text-muted">Select a target to generate its report.</p>
              )}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
