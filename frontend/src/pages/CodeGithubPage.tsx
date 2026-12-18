import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Github,
  RefreshCw,
  Search,
  Unplug,
} from 'lucide-react';
import { api } from '@/lib/api';
import type { GithubRepoSelection } from '@/lib/codeTypes';
import { formatDateTime, relativeTime } from '@/lib/format';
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
  Spinner,
  StatusBadge,
  Tag,
} from '@/components/ui';

/**
 * GitHub App connections.
 *
 * Nothing here invents a connection: the status endpoint reports which settings
 * are missing, and an installation only appears after GitHub's callback or an
 * explicit connect-by-id. Discover talks to the GitHub API with the
 * installation token — when the App is not configured the request fails and the
 * error is shown verbatim.
 */
export function CodeGithubPage() {
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [banner, setBanner] = useState<{ tone: 'ok' | 'bad'; text: string } | null>(null);
  const [connectId, setConnectId] = useState('');
  const [discoverFor, setDiscoverFor] = useState<number | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [disconnectFor, setDisconnectFor] = useState<number | null>(null);

  // The backend redirects here after the GitHub install flow with a result.
  useEffect(() => {
    const result = params.get('github');
    if (!result) return;
    if (result === 'connected') {
      setBanner({
        tone: 'ok',
        text: `Installation ${params.get('installation_id') ?? ''} recorded. Discover its repositories to register them.`,
      });
    } else {
      const reason = (params.get('reason') ?? 'unknown').replace(/-/g, ' ');
      setBanner({ tone: 'bad', text: `GitHub installation did not complete: ${reason}.` });
    }
    params.delete('github');
    params.delete('reason');
    params.delete('installation_id');
    setParams(params, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const status = useQuery({
    queryKey: ['code-github-status'],
    queryFn: api.code.github.status,
    refetchInterval: 60_000,
  });

  const installations = useQuery({
    queryKey: ['code-github-installations'],
    queryFn: api.code.github.installations,
  });

  const discovery = useQuery({
    queryKey: ['code-github-discovery', discoverFor],
    queryFn: () => api.code.github.discover(discoverFor as number),
    enabled: discoverFor !== null,
    retry: false,
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['code-github-status'] });
    void queryClient.invalidateQueries({ queryKey: ['code-github-installations'] });
    void queryClient.invalidateQueries({ queryKey: ['code-repositories'] });
    void queryClient.invalidateQueries({ queryKey: ['code-summary'] });
  };

  const connect = useMutation({
    mutationFn: (id: number) => api.code.github.connect(id),
    onSuccess: () => {
      setConnectId('');
      invalidate();
    },
  });

  const sync = useMutation({
    mutationFn: (input: { installationId: number; ids?: number[] }) =>
      api.code.github.sync(input.installationId, input.ids),
    onSuccess: (result) => {
      setDiscoverFor(null);
      setSelected(new Set());
      invalidate();
      setBanner({
        tone: 'ok',
        text: `Sync complete: ${result.added} added, ${result.updated} updated, ${result.total} repositories visible to the installation.`,
      });
    },
  });

  const disconnect = useMutation({
    mutationFn: (id: number) => api.code.github.disconnect(id),
    onSuccess: () => {
      setDisconnectFor(null);
      invalidate();
    },
  });

  const openDiscover = (installationId: number) => {
    if (!sync.isPending) sync.reset();
    setSelected(new Set());
    setDiscoverFor(installationId);
  };

  const closeDiscover = () => {
    if (!sync.isPending) sync.reset();
    setSelected(new Set());
    setDiscoverFor(null);
  };

  const openDisconnect = (installationId: number) => {
    if (!disconnect.isPending) disconnect.reset();
    setDisconnectFor(installationId);
  };

  const closeDisconnect = () => {
    if (!disconnect.isPending) disconnect.reset();
    setDisconnectFor(null);
  };

  const repos = useMemo(() => discovery.data?.repositories ?? [], [discovery.data]);
  const toggle = (id: number) =>
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const data = status.data;

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Code intelligence"
        title="GitHub connections"
        description="Install the GitHub App, then discover and synchronise repositories. Installation tokens are minted server-side and never reach the browser."
        actions={
          <>
            <Button variant="subtle" onClick={() => void status.refetch()} loading={status.isFetching}>
              <RefreshCw className="h-4 w-4" />
              Refresh status
            </Button>
            {data?.install_url ? (
              <a href={data.install_url} className="btn-primary">
                <Github className="h-4 w-4" />
                Install GitHub App
              </a>
            ) : (
              <Button disabled title="GITHUB_APP_SLUG is not configured">
                <Github className="h-4 w-4" />
                Install GitHub App
              </Button>
            )}
          </>
        }
      />

      {banner ? (
        <div
          className={
            banner.tone === 'ok'
              ? 'mb-4 flex items-start gap-2 rounded-lg border border-success/30 bg-success/10 px-3 py-2 text-sm text-success'
              : 'mb-4 flex items-start gap-2 rounded-lg border border-critical/30 bg-critical/10 px-3 py-2 text-sm text-critical'
          }
        >
          {banner.tone === 'ok' ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
          ) : (
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          )}
          <span className="flex-1">{banner.text}</span>
          <button type="button" className="text-xs opacity-70 hover:opacity-100" onClick={() => setBanner(null)}>
            dismiss
          </button>
        </div>
      ) : null}

      <ErrorNote error={status.error} />
      {discoverFor === null && sync.error ? (
        <div className="mb-4">
          <ErrorNote error={sync.error} />
        </div>
      ) : null}

      {status.isLoading ? (
        <div className="py-16">
          <Spinner label="Checking GitHub App configuration" />
        </div>
      ) : data ? (
        <>
          <div className="mb-4 grid gap-3 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader
                title="App configuration"
                subtitle={
                  data.configured
                    ? 'All required GitHub App settings are present on the server.'
                    : 'The App is not usable until these environment values are set.'
                }
                action={<StatusBadge status={data.configured ? 'configured' : 'not_configured'} />}
              />
              <div className="grid gap-4 px-4 pb-4 sm:grid-cols-2">
                <dl className="space-y-3">
                  <KeyValue label="App slug">{data.app_slug ?? '—'}</KeyValue>
                  <KeyValue label="Webhook path">
                    <span className="mono text-xs">{data.webhook_path}</span>
                  </KeyValue>
                  <KeyValue label="Docs">{data.docs}</KeyValue>
                </dl>
                <div>
                  <p className="mb-1 text-[11px] uppercase tracking-[0.08em] text-muted">
                    Missing settings
                  </p>
                  {data.missing_settings.length === 0 ? (
                    <p className="text-xs text-success">None — the App is configured.</p>
                  ) : (
                    <ul className="space-y-1">
                      {data.missing_settings.map((setting) => (
                        <li key={setting} className="mono text-[11px] text-warning">
                          {setting}
                        </li>
                      ))}
                    </ul>
                  )}
                  <p className="mt-3 text-[11px] leading-relaxed text-muted">{data.note}</p>
                </div>
              </div>
            </Card>

            <Card>
              <CardHeader title="Register an installation" subtitle="Use this when the browser flow cannot complete" />
              <div className="space-y-3 px-4 pb-4">
                <Field
                  label="Installation ID"
                  hint="Shown in the URL after installing, or under the App's settings on GitHub."
                >
                  <Input
                    inputMode="numeric"
                    placeholder="12345678"
                    value={connectId}
                    onChange={(event) => setConnectId(event.target.value.replace(/\D/g, ''))}
                  />
                </Field>
                <Button
                  className="w-full"
                  loading={connect.isPending}
                  disabled={!connectId}
                  onClick={() => connect.mutate(Number(connectId))}
                >
                  <Github className="h-4 w-4" />
                  Verify and register
                </Button>
                <p className="text-[11px] leading-relaxed text-muted">
                  The server asks GitHub for the installation's account before storing it. An ID that
                  GitHub does not confirm on this App is rejected — nothing is recorded on trust.
                </p>
                <ErrorNote error={connect.error} />
              </div>
            </Card>
          </div>

          <Card>
            <CardHeader
              title="Installations"
              subtitle={`${data.installations} installation(s) · ${data.repositories} linked repositories`}
              action={
                <Button
                  variant="subtle"
                  onClick={() => void installations.refetch()}
                  loading={installations.isFetching}
                >
                  <RefreshCw className="h-4 w-4" />
                  Refresh
                </Button>
              }
            />
            <ErrorNote error={installations.error} />
            {installations.isLoading ? (
              <div className="px-4 pb-4">
                <Spinner label="Loading installations" />
              </div>
            ) : installations.data && installations.data.length > 0 ? (
              <ul className="divide-y divide-line/60">
                {installations.data.map((installation) => (
                  <li key={installation.id} className="px-4 py-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <Github className="h-4 w-4 text-sub" />
                      <span className="text-sm font-medium text-ink">{installation.account_login}</span>
                      <Tag>{installation.account_type}</Tag>
                      <StatusBadge status={installation.status} />
                      {installation.suspended_at ? <Tag>suspended</Tag> : null}
                      <span className="text-[11px] text-muted">#{installation.installation_id}</span>
                      <div className="ml-auto flex items-center gap-1">
                        <Button
                          variant="ghost"
                          className="!px-2 !py-1 text-xs"
                          onClick={() => openDiscover(installation.installation_id)}
                        >
                          <Search className="h-3.5 w-3.5" />
                          Discover
                        </Button>
                        <Button
                          variant="ghost"
                          className="!px-2 !py-1 text-xs"
                          loading={sync.isPending && sync.variables?.installationId === installation.installation_id && !sync.variables?.ids}
                          onClick={() => sync.mutate({ installationId: installation.installation_id })}
                        >
                          <RefreshCw className="h-3.5 w-3.5" />
                          Sync all
                        </Button>
                        <Button
                          variant="danger"
                          className="!px-2 !py-1 text-xs"
                          onClick={() => openDisconnect(installation.installation_id)}
                        >
                          <Unplug className="h-3.5 w-3.5" />
                          Disconnect
                        </Button>
                      </div>
                    </div>
                    <p className="mt-1 text-[11px] text-muted">
                      {installation.repository_selection} repositories · last synced{' '}
                      {installation.last_synced_at ? relativeTime(installation.last_synced_at) : 'never'} ·
                      registered {formatDateTime(installation.created_at)}
                    </p>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState
                icon={<Github className="h-7 w-7" />}
                title="No installations registered"
                description={
                  data.configured
                    ? 'Install the GitHub App, or register an installation id you already have.'
                    : 'Configure the GitHub App environment values first — until then GitHub will not issue installation tokens.'
                }
                action={
                  <Link to="/code/settings" className="btn-ghost">
                    Review settings
                  </Link>
                }
              />
            )}
          </Card>

          <p className="mt-3 text-[11px] text-muted">
            Operator guide: <span className="mono text-sub">{data.docs}</span> in this repository. It
            covers creating the App, the required permissions, the webhook secret and the callback URL.
          </p>
        </>
      ) : null}

      {/* Discover modal */}
      <Modal
        open={discoverFor !== null}
        onClose={closeDiscover}
        title="Discover repositories"
        description="Repositories the installation can see on GitHub. Select the ones to register locally."
        width="max-w-3xl"
        footer={
          <>
            <Button variant="ghost" onClick={closeDiscover}>
              Cancel
            </Button>
            <Button
              loading={sync.isPending}
              disabled={!discovery.data || discovery.data.total === 0}
              onClick={() =>
                discoverFor !== null &&
                sync.mutate({
                  installationId: discoverFor,
                  ids: selected.size > 0 ? Array.from(selected) : undefined,
                })
              }
            >
              {selected.size > 0 ? `Sync ${selected.size} selected` : 'Sync all discovered'}
            </Button>
          </>
        }
      >
        <ErrorNote error={discovery.error} />
        <ErrorNote error={sync.error} />
        {discovery.isLoading ? (
          <Spinner label="Asking GitHub for repositories" />
        ) : discovery.data ? (
          <>
            <p className="mb-3 text-xs text-muted">
              {discovery.data.account_login} · {discovery.data.total} repositories ·{' '}
              {discovery.data.note}
            </p>
            {repos.length === 0 ? (
              <p className="py-6 text-center text-xs text-muted">
                The installation returned no repositories.
              </p>
            ) : (
              <div className="max-h-[420px] divide-y divide-line/60 overflow-y-auto rounded-lg border border-line">
                {repos.map((repo: GithubRepoSelection) => (
                  <label
                    key={repo.github_repo_id}
                    className="flex cursor-pointer items-start gap-2.5 px-3 py-2 hover:bg-elevated/40"
                  >
                    <input
                      type="checkbox"
                      className="mt-1 h-3.5 w-3.5 accent-[var(--accent)]"
                      checked={selected.has(repo.github_repo_id)}
                      onChange={() => toggle(repo.github_repo_id)}
                    />
                    <div className="min-w-0 flex-1">
                      <p className="flex items-center gap-1.5 text-xs font-medium text-ink">
                        {repo.full_name}
                        {repo.private ? <Tag>private</Tag> : null}
                        {repo.archived ? <Tag>archived</Tag> : null}
                        {repo.html_url ? (
                          <a
                            href={repo.html_url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-primary hover:underline"
                          >
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        ) : null}
                      </p>
                      <p className="truncate text-[11px] text-muted">
                        {repo.language ?? 'unknown language'} · {repo.default_branch} ·{' '}
                        {repo.description || 'no description'}
                      </p>
                    </div>
                  </label>
                ))}
              </div>
            )}
          </>
        ) : null}
      </Modal>

      {/* Disconnect modal */}
      <Modal
        open={disconnectFor !== null}
        onClose={closeDisconnect}
        title="Disconnect installation"
        description="Repositories linked to this installation are paused, not deleted. Findings and audit history stay."
        footer={
          <>
            <Button variant="ghost" onClick={closeDisconnect}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={disconnect.isPending}
              onClick={() => disconnectFor !== null && disconnect.mutate(disconnectFor)}
            >
              Disconnect
            </Button>
          </>
        }
      >
        <ErrorNote error={disconnect.error} />
        <p className="text-xs text-muted">
          Installation #{disconnectFor}. No new scans or pull requests will be attempted for its
          repositories until it is reconnected.
        </p>
      </Modal>
    </div>
  );
}
