import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Github,
  Globe,
  ScanLine,
  Settings2,
  ShieldAlert,
  Unplug,
} from 'lucide-react';
import { api } from '@/lib/api';
import { humanize, relativeTime } from '@/lib/format';
import { useAuth } from '@/app/AuthProvider';
import {
  CapabilityStrip,
  DemoBadge,
  KindTag,
  Location,
  SeverityBars,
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
  Modal,
  PageHeader,
  Select,
  Spinner,
  Stat,
  StatusBadge,
  Tag,
  Tabs,
  Textarea,
} from '@/components/ui';

type Tab = 'overview' | 'scans' | 'findings' | 'config';

export function CodeRepositoryDetailPage() {
  const { repositoryId = '' } = useParams();
  const navigate = useNavigate();
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<Tab>('overview');
  const [disconnectOpen, setDisconnectOpen] = useState(false);
  const [config, setConfig] = useState<{
    description: string;
    default_branch: string;
    scan_enabled: boolean;
    status: 'active' | 'paused';
    scanners: string;
    website_url: string;
    website_authorized: boolean;
  } | null>(null);

  const repository = useQuery({
    queryKey: ['code-repository', repositoryId],
    queryFn: () => api.code.repositories.get(repositoryId),
    enabled: Boolean(repositoryId),
  });

  const scans = useQuery({
    queryKey: ['code-repository-scans', repositoryId],
    queryFn: () => api.code.scans.forRepository(repositoryId, { page_size: 10 }),
    enabled: Boolean(repositoryId),
  });

  const findings = useQuery({
    queryKey: ['code-repository-findings', repositoryId],
    queryFn: () =>
      api.code.findings.list({ repository_id: repositoryId, open_only: true, page_size: 8 }),
    enabled: Boolean(repositoryId),
  });

  const scanners = useQuery({
    queryKey: ['code-scanners'],
    queryFn: api.code.scanners,
    staleTime: 5 * 60_000,
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['code-repository', repositoryId] });
    void queryClient.invalidateQueries({ queryKey: ['code-repositories'] });
    void queryClient.invalidateQueries({ queryKey: ['code-summary'] });
  };

  const save = useMutation({
    mutationFn: () =>
      api.code.repositories.update(repositoryId, {
        description: config?.description.trim(),
        default_branch: config?.default_branch.trim(),
        scan_enabled: config?.scan_enabled,
        status: config?.status,
        scanners: (config?.scanners ?? '')
          .split(',')
          .map((key) => key.trim())
          .filter(Boolean),
        website_url: config?.website_url.trim() || null,
        website_authorized: config?.website_authorized,
      }),
    onSuccess: () => {
      setConfig(null);
      invalidate();
    },
  });

  const auditWebsite = useMutation({
    mutationFn: () =>
      api.code.scans.trigger(repositoryId, {
        mode: 'website_health',
        reason: 'authorized website audit',
      }),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: ['code-scans'] });
      void queryClient.invalidateQueries({ queryKey: ['code-repository-scans', repositoryId] });
      navigate(`/code/scans/${result.job.id}`);
    },
  });

  const disconnect = useMutation({
    mutationFn: () => api.code.repositories.disconnect(repositoryId),
    onSuccess: () => {
      setDisconnectOpen(false);
      invalidate();
    },
  });

  const data = repository.data;

  if (repository.isLoading) {
    return (
      <div className="py-16">
        <Spinner label="Loading repository" />
      </div>
    );
  }

  if (!data) {
    return (
      <Card>
        <EmptyState
          icon={<ShieldAlert className="h-8 w-8" />}
          title="Repository unavailable"
          description="It may have been removed, or it belongs to another organization."
          action={
            <Link to="/code/repositories" className="btn-ghost">
              Back to repositories
            </Link>
          }
        />
      </Card>
    );
  }

  const openConfig = () =>
    setConfig({
      description: data.description,
      default_branch: data.default_branch,
      scan_enabled: data.scan_enabled,
      status: data.status === 'paused' ? 'paused' : 'active',
      scanners: data.scanners.join(', '),
      website_url: data.website_url ?? '',
      website_authorized: Boolean(data.website_authorized),
    });

  const applicableScanners = (scanners.data ?? []).filter(
    (spec) => data.language === 'unknown' || spec.languages.includes(data.language),
  );

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow={data.is_demo ? 'Demo repository' : 'Repository'}
        title={data.full_name}
        description={data.description || 'No description recorded for this repository.'}
        actions={
          <>
            {can('engineer') &&
            data.status === 'active' &&
            data.scan_enabled &&
            data.website_url &&
            data.website_authorized ? (
              <Button
                variant="subtle"
                loading={auditWebsite.isPending}
                onClick={() => auditWebsite.mutate()}
              >
                <Globe className="h-4 w-4" />
                Audit website
              </Button>
            ) : null}
            {can('engineer') && data.status === 'active' && data.scan_enabled ? (
              <Link to={`/code/scans/new?repository=${data.id}`} className="btn-primary">
                <ScanLine className="h-4 w-4" />
                Queue scan
              </Link>
            ) : null}
            {can('admin') && data.status !== 'disconnected' ? (
              <>
                <Button variant="subtle" onClick={openConfig}>
                  <Settings2 className="h-4 w-4" />
                  Scan policy
                </Button>
                <Button variant="danger" onClick={() => setDisconnectOpen(true)}>
                  <Unplug className="h-4 w-4" />
                  Disconnect
                </Button>
              </>
            ) : null}
          </>
        }
      />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <StatusBadge status={data.status} />
        <Tag>{humanize(data.language)}</Tag>
        <Tag>{data.default_branch}</Tag>
        {data.is_demo ? <DemoBadge /> : null}
        {data.website_url ? (
          <a
            href={data.website_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-[11px] text-primary hover:underline"
          >
            <Globe className="h-3.5 w-3.5" />
            {data.website_url}
          </a>
        ) : (
          <span className="text-[11px] text-muted">no website registered</span>
        )}
        {data.website_url ? (
          data.website_authorized ? (
            <Tag>website authorized</Tag>
          ) : (
            <Tag>website not authorized</Tag>
          )
        ) : null}
        {data.scan_enabled ? <Tag>scanning enabled</Tag> : <Tag>scanning disabled</Tag>}
        {data.github_linked ? (
          <span className="inline-flex items-center gap-1 text-[11px] text-sub">
            <Github className="h-3.5 w-3.5" /> linked via installation
          </span>
        ) : (
          <span className="text-[11px] text-muted">not linked to a GitHub installation</span>
        )}
      </div>

      <ErrorNote error={auditWebsite.error} />
      <CapabilityStrip capabilities={data.capabilities} />

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Open findings" value={data.open_findings} hint={`${data.findings_total} total`} />
        <Stat
          label="Critical"
          value={data.critical_findings}
          tone={data.critical_findings > 0 ? 'text-critical' : 'text-ink'}
          hint="open findings"
        />
        <Stat label="Scans (7d)" value={data.scans_7d} hint={relativeTime(data.last_scan_at)} />
        <Stat
          label="Awaiting approval"
          value={data.patches_awaiting_approval}
          tone={data.patches_awaiting_approval > 0 ? 'text-warning' : 'text-ink'}
          hint="patch proposals"
        />
      </div>

      <div className="mb-3">
        <Tabs<Tab>
          value={tab}
          onChange={setTab}
          tabs={[
            { id: 'overview', label: 'Overview' },
            { id: 'scans', label: 'Scans', count: scans.data?.total },
            { id: 'findings', label: 'Findings', count: findings.data?.total },
            { id: 'config', label: 'Configuration' },
          ]}
        />
      </div>

      {tab === 'overview' ? (
        <div className="grid gap-3 lg:grid-cols-2">
          <Card>
            <CardHeader title="Severity mix" subtitle="Open findings for this repository" />
            <div className="px-4 pb-4">
              <SeverityBars
                counts={(findings.data?.items ?? []).reduce<Record<string, number>>((acc, item) => {
                  acc[item.severity] = (acc[item.severity] ?? 0) + 1;
                  return acc;
                }, {})}
              />
              <p className="mt-2 text-[11px] text-muted">
                Computed from the {findings.data?.items.length ?? 0} open findings returned by the
                explorer query, not from a separate estimate.
              </p>
            </div>
          </Card>
          <Card>
            <CardHeader title="Latest scans" action={<Link to="/code/scans" className="btn-ghost !px-2 !py-1 text-xs">History</Link>} />
            <ErrorNote error={scans.error} />
            {scans.data && scans.data.items.length > 0 ? (
              <ul className="divide-y divide-line/60">
                {scans.data.items.slice(0, 5).map((job) => (
                  <li key={job.id} className="flex items-center gap-2 px-4 py-2 text-xs">
                    <StatusBadge status={job.status} />
                    <span className="text-sub">{job.execution_mode.replace(/_/g, ' ')}</span>
                    {job.is_demo ? <DemoBadge /> : null}
                    <span className="ml-auto text-muted">{relativeTime(job.created_at)}</span>
                    <Link to={`/code/scans/${job.id}`} className="text-primary hover:underline">
                      open
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="px-4 pb-4 text-xs text-muted">No scans recorded.</div>
            )}
          </Card>
          <Card className="lg:col-span-2">
            <CardHeader
              title="Website reliability"
              subtitle="Authorized website probes against the registered URL"
            />
            <div className="grid gap-4 px-4 pb-4 sm:grid-cols-2">
              <dl className="grid gap-2.5 sm:grid-cols-2">
                <KeyValue label="Website URL">{data.website_url ?? 'not registered'}</KeyValue>
                <KeyValue label="Testing authorization">
                  {data.website_url
                    ? data.website_authorized
                      ? 'recorded'
                      : 'not confirmed'
                    : 'n/a'}
                </KeyValue>
                <KeyValue label="Last website audit">
                  {relativeTime(data.last_website_scan_at)}
                </KeyValue>
                <KeyValue label="Website scan status">
                  {data.website_scan_status ? humanize(data.website_scan_status) : 'no audit yet'}
                </KeyValue>
              </dl>
              <div className="space-y-1.5 text-[11px] leading-relaxed text-muted">
                <p>
                  {data.capabilities?.website_scanning_note ||
                    'Website audits run bounded HTTP probes from the worker against the authorized URL and same-host links only.'}
                </p>
                {data.website_url && data.website_authorized ? (
                  <p>
                    <Link
                      to={`/code/scans/new?repository=${data.id}`}
                      className="text-primary hover:underline"
                    >
                      Queue a website audit in the scan center
                    </Link>
                  </p>
                ) : (
                  <p className="text-warning">
                    An administrator must add a website URL and confirm testing authorization
                    before a website audit can run.
                  </p>
                )}
              </div>
            </div>
          </Card>
        </div>
      ) : null}

      {tab === 'scans' ? (
        <Card>
          <CardHeader title="Scan history" subtitle="Every attempt, including blocked ones" />
          <ErrorNote error={scans.error} />
          {scans.data && scans.data.items.length > 0 ? (
            <ul className="divide-y divide-line/60">
              {scans.data.items.map((job) => (
                <li key={job.id} className="flex flex-wrap items-center gap-2 px-4 py-2 text-xs">
                  <StatusBadge status={job.status} />
                  <span className="mono text-[11px] text-muted">{job.id.slice(0, 8)}</span>
                  <span className="text-sub">
                    {job.execution_mode.replace(/_/g, ' ')} · {job.branch}
                  </span>
                  {job.is_demo ? <DemoBadge /> : null}
                  {job.blocked_reason ? (
                    <span className="text-warning">{job.blocked_reason.replace(/_/g, ' ')}</span>
                  ) : null}
                  <span className="ml-auto text-muted">{relativeTime(job.created_at)}</span>
                  <Link to={`/code/scans/${job.id}`} className="text-primary hover:underline">
                    detail
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <div className="px-4 pb-4 text-xs text-muted">No scans queued for this repository.</div>
          )}
        </Card>
      ) : null}

      {tab === 'findings' ? (
        <Card>
          <CardHeader
            title="Open findings"
            action={
              <Link
                to={`/code/findings?repository=${data.id}`}
                className="btn-ghost !px-2 !py-1 text-xs"
              >
                Open explorer
              </Link>
            }
          />
          <ErrorNote error={findings.error} />
          {findings.data && findings.data.items.length > 0 ? (
            <ul className="divide-y divide-line/60">
              {findings.data.items.map((finding) => (
                <li key={finding.id} className="px-4 py-2 text-xs">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Link
                      to={`/code/findings/${finding.id}`}
                      className="font-medium text-ink hover:underline"
                    >
                      {finding.title}
                    </Link>
                    <KindTag kind={finding.kind} />
                    <span className="ml-auto text-muted">{finding.scanner}</span>
                  </div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-2">
                    <Location path={finding.file_path} line={finding.start_line} />
                    <StatusBadge status={finding.severity} />
                    <StatusBadge status={finding.status} />
                    <span className="text-muted">
                      {finding.occurrence_count} occurrence(s) · first seen{' '}
                      {relativeTime(finding.first_seen_at)}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="px-4 pb-4 text-xs text-muted">
              No open findings. Either the repository is clean or no scan has produced results yet.
            </div>
          )}
        </Card>
      ) : null}

      {tab === 'config' ? (
        <div className="grid gap-3 lg:grid-cols-2">
          <Card>
            <CardHeader title="Scan policy" subtitle="Read-only unless you are an administrator" />
            <dl className="grid gap-3 px-4 pb-4 sm:grid-cols-2">
              <KeyValue label="Default branch">{data.default_branch}</KeyValue>
              <KeyValue label="Language">{humanize(data.language)}</KeyValue>
              <KeyValue label="Scanning">{data.scan_enabled ? 'enabled' : 'disabled'}</KeyValue>
              <KeyValue label="Scanners">
                {data.scanners.length ? data.scanners.join(', ') : 'language defaults'}
              </KeyValue>
              <KeyValue label="GitHub installation">
                {data.installation_id ? 'linked' : 'none'}
              </KeyValue>
              <KeyValue label="Visibility">{data.is_private ? 'private' : 'public'}</KeyValue>
              <KeyValue label="Website URL">{data.website_url ?? 'not registered'}</KeyValue>
              <KeyValue label="Website authorization">
                {data.website_url
                  ? data.website_authorized
                    ? 'recorded'
                    : 'not confirmed'
                  : 'n/a'}
              </KeyValue>
            </dl>
            <div className="px-4 pb-4">
              <p className="text-[11px] text-muted">
                Scan configuration: {Object.keys(data.scan_config).length} key(s) recorded.
              </p>
            </div>
          </Card>
          <Card>
            <CardHeader
              title="Scanner catalog"
              subtitle="Scanners registered for this language. Availability depends on the sandbox image."
            />
            <div className="px-4 pb-4">
              <ErrorNote error={scanners.error} />
              <ul className="space-y-1.5 text-xs">
                {applicableScanners.map((spec) => (
                  <li key={spec.key} className="flex items-start gap-2">
                    <span className="mono w-24 shrink-0 text-[11px] text-sub">{spec.key}</span>
                    <span className="text-muted">
                      {spec.name} · {spec.category}
                      {spec.requires_network ? ' · needs network' : ''}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </Card>
        </div>
      ) : null}

      <Modal
        open={config !== null}
        onClose={() => setConfig(null)}
        title="Scan policy"
        description="Changes are audited. Disabled scanning stops webhook-triggered scans for this repository."
        width="max-w-2xl"
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfig(null)}>
              Cancel
            </Button>
            <Button onClick={() => save.mutate()} loading={save.isPending}>
              Save policy
            </Button>
          </>
        }
      >
        {config ? (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Status">
              <Select
                value={config.status}
                onChange={(event) =>
                  setConfig({ ...config, status: event.target.value as 'active' | 'paused' })
                }
              >
                <option value="active">Active</option>
                <option value="paused">Paused</option>
              </Select>
            </Field>
            <Field label="Default branch">
              <Input
                value={config.default_branch}
                onChange={(event) => setConfig({ ...config, default_branch: event.target.value })}
              />
            </Field>
            <Field label="Scanners" hint="Comma separated keys. Empty means language defaults." className="sm:col-span-2">
              <Input
                value={config.scanners}
                onChange={(event) => setConfig({ ...config, scanners: event.target.value })}
                placeholder="ruff, bandit, pytest"
              />
            </Field>
            <Field label="Description" className="sm:col-span-2">
              <Textarea
                value={config.description}
                onChange={(event) => setConfig({ ...config, description: event.target.value })}
              />
            </Field>
            <Field
              label="Website URL"
              hint="Public HTTP(S) URL to audit. Leave empty to clear it."
              className="sm:col-span-2"
            >
              <Input
                value={config.website_url}
                onChange={(event) => setConfig({ ...config, website_url: event.target.value })}
                placeholder="https://app.example.com"
                maxLength={500}
              />
            </Field>
            <label className="flex items-start gap-2 text-xs sm:col-span-2">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={config.website_authorized}
                onChange={(event) =>
                  setConfig({ ...config, website_authorized: event.target.checked })
                }
              />
              <span className="text-sub">
                I am authorized to test this website. Website audits only run against URLs with
                recorded authorization.
              </span>
            </label>
            <label className="flex items-center gap-2 text-xs sm:col-span-2">
              <input
                type="checkbox"
                checked={config.scan_enabled}
                onChange={(event) => setConfig({ ...config, scan_enabled: event.target.checked })}
              />
              <span className="text-sub">Scanning enabled</span>
            </label>
            <div className="sm:col-span-2">
              <ErrorNote error={save.error} />
            </div>
          </div>
        ) : null}
      </Modal>

      <Modal
        open={disconnectOpen}
        onClose={() => setDisconnectOpen(false)}
        title="Disconnect repository"
        description="Findings and patch history are preserved. The repository stops receiving scans until it is connected again."
        footer={
          <>
            <Button variant="ghost" onClick={() => setDisconnectOpen(false)}>
              Cancel
            </Button>
            <Button variant="danger" loading={disconnect.isPending} onClick={() => disconnect.mutate()}>
              Disconnect
            </Button>
          </>
        }
      >
        <p className="text-sm text-sub">{data.full_name}</p>
        <ErrorNote error={disconnect.error} />
      </Modal>
    </div>
  );
}
