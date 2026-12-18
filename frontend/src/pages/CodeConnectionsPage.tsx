import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  Github,
  Globe,
  Link2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { api } from '@/lib/api';
import type { GithubConnectionTestResponse, WebsiteTestResponse } from '@/lib/codeTypes';
import { formatDateTime, humanize, relativeTime } from '@/lib/format';
import { useAuth } from '@/app/AuthProvider';
import { RepoLink } from '@/components/code';
import {
  Button,
  Card,
  CardHeader,
  ErrorNote,
  Field,
  Input,
  KeyValue,
  PageHeader,
  Select,
  Spinner,
  StatusBadge,
  Tag,
} from '@/components/ui';

const NEW_TARGET = '__new__';

function slugify(value: string): string {
  return (
    value
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '') || 'website'
  );
}

/**
 * Guided application connections (`/code/connections`).
 *
 * The website connection test validates URL shape and records authorization
 * without probing the network. GitHub connections reuse the existing GitHub
 * App installation flow — AgentOps never asks for GitHub passwords or personal
 * access tokens in form fields.
 */
export function CodeConnectionsPage() {
  const { user, can } = useAuth();
  const isAdmin = can('admin');
  const queryClient = useQueryClient();

  const [websiteName, setWebsiteName] = useState('');
  const [websiteUrl, setWebsiteUrl] = useState('');
  const [websiteAuthorized, setWebsiteAuthorized] = useState(false);
  const [targetRepositoryId, setTargetRepositoryId] = useState('');
  const [testResult, setTestResult] = useState<WebsiteTestResponse | null>(null);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);

  const [installationIdInput, setInstallationIdInput] = useState('');
  const [connectionTests, setConnectionTests] = useState<
    Record<number, GithubConnectionTestResponse>
  >({});
  const [branchDrafts, setBranchDrafts] = useState<Record<string, string>>({});
  const [githubMessage, setGithubMessage] = useState<string | null>(null);

  const repositories = useQuery({
    queryKey: ['code-repositories', 'connections'],
    queryFn: () => api.code.repositories.list({ page_size: 200 }),
  });

  const githubStatus = useQuery({
    queryKey: ['code-github-status'],
    queryFn: api.code.github.status,
    enabled: isAdmin,
    refetchInterval: 60_000,
  });

  const installations = useQuery({
    queryKey: ['code-github-installations'],
    queryFn: api.code.github.installations,
    enabled: isAdmin,
  });

  const invalidateRepositories = () => {
    void queryClient.invalidateQueries({ queryKey: ['code-repositories'] });
    void queryClient.invalidateQueries({ queryKey: ['code-repository'] });
    void queryClient.invalidateQueries({ queryKey: ['code-summary'] });
  };

  const invalidateGithub = () => {
    void queryClient.invalidateQueries({ queryKey: ['code-github-status'] });
    void queryClient.invalidateQueries({ queryKey: ['code-github-installations'] });
    invalidateRepositories();
  };

  const websiteTest = useMutation({
    mutationFn: () => api.code.websiteTest({ url: websiteUrl.trim(), authorized: websiteAuthorized }),
    onSuccess: (result) => {
      setTestResult(result);
      setSavedMessage(null);
    },
  });

  const saveWebsite = useMutation({
    mutationFn: async () => {
      const url = (testResult?.normalized_url ?? websiteUrl).trim();
      if (!url) throw new Error('Enter a website URL first.');
      if (targetRepositoryId === NEW_TARGET) {
        const label = websiteName.trim() || url;
        return api.code.repositories.create({
          full_name: `website/${slugify(label)}`,
          description: `Website connection: ${label} (${url})`,
          default_branch: 'main',
          language: 'unknown',
          is_demo: false,
          is_private: true,
          scanners: [],
          website_url: url,
          website_authorized: websiteAuthorized,
        });
      }
      if (!targetRepositoryId) throw new Error('Select a target repository for this website.');
      return api.code.repositories.update(targetRepositoryId, {
        website_url: url,
        website_authorized: websiteAuthorized,
      });
    },
    onSuccess: (repository) => {
      invalidateRepositories();
      setSavedMessage(`Website connection saved on ${repository.full_name}.`);
    },
  });

  const connectInstallation = useMutation({
    mutationFn: (id: number) => api.code.github.connect(id),
    onSuccess: (installation) => {
      setInstallationIdInput('');
      setGithubMessage(
        `Installation ${installation.installation_id} (${installation.account_login}) recorded. Discover its repositories to register them.`,
      );
      invalidateGithub();
    },
  });

  const testInstallation = useMutation({
    mutationFn: (id: number) => api.code.github.test(id),
    onSuccess: (result) => {
      setConnectionTests((current) => ({ ...current, [result.installation_id]: result }));
    },
  });

  const syncInstallation = useMutation({
    mutationFn: (id: number) => api.code.github.sync(id),
    onSuccess: (result) => {
      setGithubMessage(
        `Sync complete: ${result.added} added, ${result.updated} updated, ${result.total} repositories visible to the installation.`,
      );
      invalidateGithub();
    },
  });

  const saveBranch = useMutation({
    mutationFn: (input: { repositoryId: string; default_branch: string }) =>
      api.code.repositories.update(input.repositoryId, { default_branch: input.default_branch }),
    onSuccess: (repository) => {
      setBranchDrafts((current) => {
        const next = { ...current };
        delete next[repository.id];
        return next;
      });
      invalidateRepositories();
    },
  });

  const repoItems = repositories.data?.items ?? [];
  const selectedRepository = useMemo(
    () => repoItems.find((item) => item.id === targetRepositoryId),
    [repoItems, targetRepositoryId],
  );

  const matchingRepository = useMemo(() => {
    const trimmed = websiteUrl.trim();
    if (!trimmed) return null;
    return (
      repoItems.find(
        (item) =>
          item.website_url &&
          (item.website_url === trimmed ||
            item.website_url === testResult?.normalized_url ||
            item.website_url.replace(/\/$/, '') === trimmed.replace(/\/$/, '')),
      ) ?? null
    );
  }, [repoItems, websiteUrl, testResult?.normalized_url]);

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Guided audit · Step 1"
        title="Application connections"
        description="Connect the website and the GitHub repository before selecting audit scope. Connection tests report exactly what was and was not verified — validation never probes the network."
        actions={
          <>
            <Link to="/code/audit" className="btn-ghost">
              Guided audit
            </Link>
            <Link to="/code/audit" className="btn-primary">
              Continue to audit scope
            </Link>
          </>
        }
      />

      <div className="grid gap-3 xl:grid-cols-2">
        {/* Website connection */}
        <Card>
          <CardHeader
            title="Website connection"
            subtitle="Register the public URL and confirm you are authorized to test it"
            action={<Tag><Globe className="mr-1 h-3 w-3" />website</Tag>}
          />
          <div className="space-y-3 px-4 pb-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Organization" hint="Derived from your signed-in session; enforced server-side.">
                <Select value={user?.organization_id ?? ''} disabled aria-label="Organization">
                  <option value={user?.organization_id ?? ''}>
                    {user?.organization_id ? `Organization ${user.organization_id.slice(0, 8)}…` : 'No organization'}
                  </option>
                </Select>
              </Field>
              <Field label="Website name" hint="A readable label for this target.">
                <Input
                  value={websiteName}
                  onChange={(event) => setWebsiteName(event.target.value)}
                  placeholder="Marketing website"
                  maxLength={120}
                />
              </Field>
            </div>
            <Field
              label="Website URL"
              hint="Public HTTP(S) URL. Private addresses are refused by the server's SSRF protection."
            >
              <Input
                value={websiteUrl}
                onChange={(event) => {
                  setWebsiteUrl(event.target.value);
                  setTestResult(null);
                  setSavedMessage(null);
                }}
                placeholder="https://app.example.com/"
                maxLength={2048}
              />
            </Field>
            <label className="flex items-start gap-2 rounded-lg border border-line bg-bg/40 px-3 py-2 text-xs">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={websiteAuthorized}
                onChange={(event) => {
                  setWebsiteAuthorized(event.target.checked);
                  setTestResult(null);
                  setSavedMessage(null);
                }}
              />
              <span>
                <span className="font-medium text-ink">I am authorized to test this website</span>
                <span className="mt-0.5 block text-muted">
                  Website audits only run against a URL you own or have explicit written permission
                  to test. Without this confirmation the URL can be saved but cannot be scanned.
                </span>
              </span>
            </label>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="subtle"
                loading={websiteTest.isPending}
                disabled={!websiteUrl.trim()}
                onClick={() => websiteTest.mutate()}
              >
                <ShieldCheck className="h-4 w-4" />
                Test connection
              </Button>
              {isAdmin ? (
                <Button
                  loading={saveWebsite.isPending}
                  disabled={!websiteUrl.trim() || !targetRepositoryId}
                  onClick={() => saveWebsite.mutate()}
                >
                  <Link2 className="h-4 w-4" />
                  Save website connection
                </Button>
              ) : (
                <span className="text-[11px] text-muted">
                  Saving website settings requires the administrator role.
                </span>
              )}
            </div>
            <ErrorNote error={websiteTest.error} />
            <ErrorNote error={saveWebsite.error} />

            {matchingRepository && targetRepositoryId !== matchingRepository.id ? (
              <div className="rounded-lg border border-info/30 bg-info/5 px-3 py-2 text-[11px] text-info">
                This URL is already registered on {matchingRepository.full_name}.{' '}
                <button
                  type="button"
                  className="underline"
                  onClick={() => {
                    setTargetRepositoryId(matchingRepository.id);
                    setWebsiteName(websiteName || matchingRepository.name);
                  }}
                >
                  Select it
                </button>{' '}
                to update it instead of creating a duplicate.
              </div>
            ) : null}

            {testResult ? (
              <div
                className={`rounded-lg border px-3 py-2.5 text-[11.5px] leading-relaxed ${
                  testResult.valid
                    ? 'border-success/30 bg-success/5'
                    : 'border-critical/30 bg-critical/5'
                }`}
              >
                <p className="flex items-center gap-1.5 font-medium text-ink">
                  {testResult.valid ? (
                    <CheckCircle2 className="h-4 w-4 text-success" />
                  ) : (
                    <ShieldAlert className="h-4 w-4 text-critical" />
                  )}
                  Connection test: {humanize(testResult.connection_test)}
                </p>
                {testResult.valid ? (
                  <dl className="mt-2 grid gap-2 sm:grid-cols-2">
                    <KeyValue label="Normalized URL">
                      <span className="mono break-all text-[11px]">{testResult.normalized_url}</span>
                    </KeyValue>
                    <KeyValue label="Host">
                      <span className="mono text-[11px]">{testResult.host}</span>
                    </KeyValue>
                    <KeyValue label="Authorization">
                      {testResult.authorization_confirmed ? 'confirmed' : 'not confirmed'}
                    </KeyValue>
                    <KeyValue label="Reachability">
                      {humanize(testResult.reachability)} — no live request was made by this test
                    </KeyValue>
                    <KeyValue label="Eligible for website audit">
                      {testResult.eligible_for_website_audit ? 'yes' : 'no'}
                    </KeyValue>
                  </dl>
                ) : (
                  <p className="mt-1 text-critical">{testResult.error}</p>
                )}
                <p className="mt-2 text-muted">{testResult.note}</p>
                {testResult.limitations.length > 0 ? (
                  <div className="mt-2">
                    <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Limitations</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-muted">
                      {testResult.limitations.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            ) : null}

            {savedMessage ? (
              <div className="rounded-lg border border-success/30 bg-success/5 px-3 py-2 text-[11px] text-success">
                {savedMessage}{' '}
                <Link to="/code/audit" className="underline">
                  Continue to scope selection
                </Link>
              </div>
            ) : null}

            <div className="border-t border-line pt-3">
              <Field
                label="Target repository"
                hint="Website findings attach to a repository record so they stay scoped, deduplicated and reportable."
              >
                <Select
                  value={targetRepositoryId}
                  onChange={(event) => setTargetRepositoryId(event.target.value)}
                  disabled={repositories.isLoading}
                >
                  <option value="">Select a repository…</option>
                  {repoItems.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.full_name}
                      {item.website_url ? ` — ${item.website_url}` : ''}
                    </option>
                  ))}
                  <option value={NEW_TARGET}>+ Register a new website-only record</option>
                </Select>
              </Field>
              {selectedRepository ? (
                <p className="mt-2 text-[11px] text-muted">
                  Current website:{' '}
                  <span className="mono">{selectedRepository.website_url ?? 'not registered'}</span>
                </p>
              ) : null}
              {targetRepositoryId === NEW_TARGET ? (
                <p className="mt-2 text-[11px] text-warning">
                  A website-only record is registered as <span className="mono">website/{slugify(websiteName || websiteUrl || 'website')}</span>.
                  Select an existing GitHub-synced repository instead whenever one exists, so code
                  and website findings share one target.
                </p>
              ) : null}
              <ErrorNote error={repositories.error} />
            </div>
          </div>
        </Card>

        {/* GitHub connection */}
        <Card>
          <CardHeader
            title="GitHub connection"
            subtitle="Secure GitHub App installation — no passwords or personal access tokens in form fields"
            action={<Tag><Github className="mr-1 h-3 w-3" />GitHub App</Tag>}
          />
          <div className="space-y-3 px-4 pb-4">
            {!isAdmin ? (
              <div className="rounded-lg border border-line bg-elevated/40 px-3 py-2 text-[11.5px] leading-relaxed text-muted">
                GitHub App status, installations and repository synchronisation are visible to
                administrators only. Ask an administrator to connect the repository, then return to
                the guided audit to run checks.
              </div>
            ) : githubStatus.isLoading ? (
              <Spinner label="Loading GitHub status" />
            ) : githubStatus.data ? (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] ${
                      githubStatus.data.configured
                        ? 'border-success/30 bg-success/5 text-success'
                        : 'border-warning/30 bg-warning/5 text-warning'
                    }`}
                  >
                    {githubStatus.data.configured ? (
                      <CheckCircle2 className="h-3.5 w-3.5" />
                    ) : (
                      <ShieldAlert className="h-3.5 w-3.5" />
                    )}
                    {githubStatus.data.configured ? 'GitHub App configured' : 'GitHub App not configured'}
                  </span>
                  {githubStatus.data.app_slug ? <Tag>{githubStatus.data.app_slug}</Tag> : null}
                  {githubStatus.data.install_url ? (
                    <a href={githubStatus.data.install_url} className="btn-primary !px-2 !py-1 text-xs">
                      <Github className="h-3.5 w-3.5" />
                      Install GitHub App
                    </a>
                  ) : (
                    <Button
                      className="!px-2 !py-1 text-xs"
                      disabled
                      title="GITHUB_APP_SLUG is not configured"
                    >
                      <Github className="h-3.5 w-3.5" />
                      Install GitHub App
                    </Button>
                  )}
                  <Button
                    variant="subtle"
                    className="!px-2 !py-1 text-xs"
                    loading={githubStatus.isFetching}
                    onClick={() => void githubStatus.refetch()}
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    Refresh
                  </Button>
                </div>
                {!githubStatus.data.configured ? (
                  <p className="text-[11px] leading-relaxed text-warning">
                    Missing settings: {githubStatus.data.missing_settings.join(', ') || 'credentials'}.
                    Repository synchronisation and pull requests stay unavailable until the App is
                    configured on the server.
                  </p>
                ) : null}
                <p className="text-[11px] leading-relaxed text-muted">{githubStatus.data.note}</p>

                <div className="flex flex-wrap items-end gap-2 border-t border-line pt-3">
                  <Field
                    label="Installation ID"
                    hint="Issued by GitHub after installing the App."
                    className="min-w-[180px] flex-1"
                  >
                    <Input
                      value={installationIdInput}
                      onChange={(event) =>
                        setInstallationIdInput(event.target.value.replace(/[^0-9]/g, ''))
                      }
                      placeholder="12345678"
                      inputMode="numeric"
                      maxLength={12}
                    />
                  </Field>
                  <Button
                    variant="subtle"
                    loading={connectInstallation.isPending}
                    disabled={!installationIdInput}
                    onClick={() => connectInstallation.mutate(Number(installationIdInput))}
                  >
                    Verify and register
                  </Button>
                </div>
                <p className="text-[11px] text-muted">
                  AgentOps never requests GitHub passwords or personal access tokens. Installation
                  tokens are minted server-side and never reach the browser. Full discovery and
                  synchronisation live on the{' '}
                  <Link to="/code/github" className="text-primary hover:underline">
                    GitHub App page
                  </Link>
                  .
                </p>
                <ErrorNote error={connectInstallation.error} />
                <ErrorNote error={syncInstallation.error} />
                {githubMessage ? (
                  <div className="rounded-lg border border-success/30 bg-success/5 px-3 py-2 text-[11px] text-success">
                    {githubMessage}
                  </div>
                ) : null}

                <div className="border-t border-line pt-3">
                  <p className="mb-1.5 text-[11px] font-medium uppercase tracking-[0.08em] text-muted">
                    Installations
                  </p>
                  {installations.isLoading ? (
                    <Spinner label="Loading installations" />
                  ) : (installations.data ?? []).length === 0 ? (
                    <p className="text-xs text-muted">
                      No installation registered. Install the GitHub App, then register the
                      installation ID above or complete the GitHub callback flow.
                    </p>
                  ) : (
                    <ul className="space-y-2">
                      {(installations.data ?? []).map((installation) => {
                        const test = connectionTests[installation.installation_id];
                        return (
                          <li
                            key={installation.id}
                            className="rounded-lg border border-line bg-bg/40 px-3 py-2"
                          >
                            <div className="flex flex-wrap items-center gap-2 text-xs">
                              <Github className="h-3.5 w-3.5 text-muted" />
                              <span className="font-medium text-ink">{installation.account_login}</span>
                              <Tag>{installation.account_type}</Tag>
                              <StatusBadge status={installation.status} />
                              <Tag>{installation.repository_selection} repos</Tag>
                              <span className="ml-auto text-[11px] text-muted">
                                last sync {relativeTime(installation.last_synced_at)}
                              </span>
                            </div>
                            <p className="mt-1 text-[11px] text-muted">
                              Installation #{installation.installation_id} · permissions:{' '}
                              {Object.keys(installation.permissions).length > 0
                                ? Object.keys(installation.permissions).join(', ')
                                : 'none reported'}
                            </p>
                            <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                              <Button
                                variant="subtle"
                                className="!px-2 !py-1 text-xs"
                                loading={
                                  testInstallation.isPending &&
                                  testInstallation.variables === installation.installation_id
                                }
                                onClick={() => testInstallation.mutate(installation.installation_id)}
                              >
                                <ShieldCheck className="h-3.5 w-3.5" />
                                Test connection
                              </Button>
                              <Button
                                variant="subtle"
                                className="!px-2 !py-1 text-xs"
                                loading={
                                  syncInstallation.isPending &&
                                  syncInstallation.variables === installation.installation_id
                                }
                                onClick={() => syncInstallation.mutate(installation.installation_id)}
                              >
                                <RefreshCw className="h-3.5 w-3.5" />
                                Sync repositories
                              </Button>
                              <Link to="/code/github" className="btn-ghost !px-2 !py-1 text-xs">
                                Discover / manage
                              </Link>
                            </div>
                            {test ? (
                              <div
                                className={`mt-2 rounded border px-2.5 py-2 text-[11px] ${
                                  test.verified
                                    ? 'border-success/30 bg-success/5 text-success'
                                    : 'border-warning/30 bg-warning/5 text-warning'
                                }`}
                              >
                                <p className="font-medium">
                                  {test.verified ? 'Verified by GitHub' : 'Not verified'} ·{' '}
                                  {humanize(test.status)}
                                </p>
                                <p className="mt-0.5 text-sub">{test.message}</p>
                                {test.repository_selection ? (
                                  <p className="mt-0.5 text-muted">
                                    Repository selection: {test.repository_selection} · account{' '}
                                    {test.account_login ?? 'unknown'} ({test.account_type ?? 'unknown'})
                                  </p>
                                ) : null}
                                {Object.keys(test.permissions).length > 0 ? (
                                  <p className="mt-0.5 text-muted">
                                    Permissions:{' '}
                                    {Object.entries(test.permissions)
                                      .map(([key, value]) => `${key}: ${String(value)}`)
                                      .join(', ')}
                                  </p>
                                ) : null}
                              </div>
                            ) : null}
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </div>
              </>
            ) : (
              <ErrorNote error={githubStatus.error} />
            )}
          </div>
        </Card>
      </div>

      {/* Registered repositories with branch selection */}
      <Card className="mt-3">
        <CardHeader
          title="Connected repositories"
          subtitle="Repository selection and default branch for audit runs"
          action={
            <Link to="/code/repositories" className="btn-ghost !px-2 !py-1 text-xs">
              Manage repositories
            </Link>
          }
        />
        <ErrorNote error={repositories.error} />
        {repositories.isLoading ? (
          <div className="px-4 pb-4">
            <Spinner label="Loading repositories" />
          </div>
        ) : repoItems.length === 0 ? (
          <div className="px-4 pb-4 text-xs text-muted">
            No repositories registered in this organization yet. Connect GitHub above, or register a
            repository record from the Repositories page.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-sm">
              <thead>
                <tr className="border-y border-line text-left text-[10px] uppercase tracking-[0.1em] text-muted">
                  <th className="px-4 py-2 font-medium">Repository</th>
                  <th className="px-4 py-2 font-medium">Website</th>
                  <th className="px-4 py-2 font-medium">Audit branch</th>
                  <th className="px-4 py-2 font-medium">Last scan</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60">
                {repoItems.map((repository) => {
                  const draft = branchDrafts[repository.id] ?? repository.default_branch;
                  const dirty = draft.trim() !== repository.default_branch;
                  return (
                    <tr key={repository.id}>
                      <td className="px-4 py-2.5">
                        <RepoLink repositoryId={repository.id} fullName={repository.full_name} />
                        <p className="mt-0.5 text-[11px] text-muted">
                          {humanize(repository.language)} · {repository.open_findings} open findings
                        </p>
                      </td>
                      <td className="px-4 py-2.5 text-[11px] text-sub">
                        {repository.website_url ? (
                          <>
                            <span className="mono block max-w-[240px] truncate">
                              {repository.website_url}
                            </span>
                            <span className="text-muted">
                              audited {relativeTime(repository.last_website_scan_at)}
                            </span>
                          </>
                        ) : (
                          <span className="text-muted">not registered</span>
                        )}
                      </td>
                      <td className="px-4 py-2.5">
                        {isAdmin ? (
                          <div className="flex items-center gap-1.5">
                            <Input
                              className="!w-[150px] !py-1 text-xs"
                              value={draft}
                              aria-label={`Default branch for ${repository.full_name}`}
                              onChange={(event) =>
                                setBranchDrafts((current) => ({
                                  ...current,
                                  [repository.id]: event.target.value,
                                }))
                              }
                              maxLength={160}
                            />
                            <Button
                              variant="subtle"
                              className="!px-2 !py-1 text-xs"
                              disabled={!dirty || !draft.trim() || saveBranch.isPending}
                              onClick={() =>
                                saveBranch.mutate({
                                  repositoryId: repository.id,
                                  default_branch: draft.trim(),
                                })
                              }
                            >
                              Save
                            </Button>
                          </div>
                        ) : (
                          <Tag>{repository.default_branch}</Tag>
                        )}
                      </td>
                      <td className="px-4 py-2.5 text-[11px] text-sub">
                        {repository.last_scan_at ? (
                          <>
                            {relativeTime(repository.last_scan_at)}
                            <span className="block text-muted">
                              {repository.last_scan_status
                                ? humanize(repository.last_scan_status)
                                : formatDateTime(repository.last_scan_at)}
                            </span>
                          </>
                        ) : (
                          <span className="text-muted">never scanned</span>
                        )}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <Link
                          to={`/code/audit?repository=${repository.id}`}
                          className="btn-ghost !px-2 !py-1 text-xs"
                        >
                          Select for audit
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <ErrorNote error={saveBranch.error} />
      </Card>
    </div>
  );
}
