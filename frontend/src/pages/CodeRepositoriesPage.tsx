import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, Radar, ScanLine, Search, ShieldAlert } from 'lucide-react';
import { api } from '@/lib/api';
import { formatDateTime, humanize, relativeTime } from '@/lib/format';
import type { RepositoryLanguage } from '@/lib/codeTypes';
import { useAuth } from '@/app/AuthProvider';
import { DemoBadge, RepoLink } from '@/components/code';
import {
  Button,
  Card,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  Modal,
  PageHeader,
  Pagination,
  Select,
  Spinner,
  StatusBadge,
  Tag,
  Textarea,
} from '@/components/ui';

const LANGUAGES: RepositoryLanguage[] = [
  'python',
  'typescript',
  'javascript',
  'java',
  'unknown',
];

interface Draft {
  full_name: string;
  description: string;
  default_branch: string;
  language: RepositoryLanguage;
  is_demo: boolean;
  scanners: string[];
  website_url: string;
  website_authorized: boolean;
}

const EMPTY: Draft = {
  full_name: '',
  description: '',
  default_branch: 'main',
  language: 'python',
  is_demo: true,
  scanners: [],
  website_url: '',
  website_authorized: false,
};

export function CodeRepositoriesPage() {
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const [q, setQ] = useState('');
  const [language, setLanguage] = useState('');
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<Draft>(EMPTY);

  const repositories = useQuery({
    queryKey: ['code-repositories', q, language, status, page],
    queryFn: () =>
      api.code.repositories.list({
        q: q.trim() || undefined,
        language: language || undefined,
        status: status || undefined,
        page,
        page_size: 20,
      }),
  });

  const scanners = useQuery({
    queryKey: ['code-scanners'],
    queryFn: api.code.scanners,
    staleTime: 5 * 60_000,
  });

  const applicable = useMemo(
    () =>
      (scanners.data ?? []).filter(
        (spec) => draft.language === 'unknown' || spec.languages.includes(draft.language),
      ),
    [scanners.data, draft.language],
  );

  const create = useMutation({
    mutationFn: () =>
      api.code.repositories.create({
        full_name: draft.full_name.trim(),
        description: draft.description.trim(),
        default_branch: draft.default_branch.trim() || 'main',
        language: draft.language,
        is_demo: draft.is_demo,
        is_private: true,
        scanners: draft.scanners,
        website_url: draft.website_url.trim() || null,
        website_authorized: draft.website_authorized,
      }),
    onSuccess: () => {
      setOpen(false);
      setDraft(EMPTY);
      void queryClient.invalidateQueries({ queryKey: ['code-repositories'] });
      void queryClient.invalidateQueries({ queryKey: ['code-summary'] });
    },
  });

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Code intelligence"
        title="Repository management"
        description="Repositories are the unit of tenancy for scans, findings and patches. GitHub-synchronised repositories are registered automatically; demo repositories replay recorded scanner output."
        actions={
          can('admin') ? (
            <Button onClick={() => setOpen(true)}>
              <Plus className="h-4 w-4" />
              Register repository
            </Button>
          ) : (
            <Link to="/code/github" className="btn-ghost">
              GitHub connections
            </Link>
          )
        }
      />

      <Card className="mb-4">
        <div className="grid gap-2 px-4 py-3 sm:grid-cols-[1.8fr_0.9fr_0.9fr_auto]">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
            <Input
              className="!pl-8"
              placeholder="Search owner/name or description…"
              value={q}
              onChange={(event) => {
                setQ(event.target.value);
                setPage(1);
              }}
            />
          </div>
          <Select
            value={language}
            aria-label="Filter by language"
            onChange={(event) => {
              setLanguage(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All languages</option>
            {LANGUAGES.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </Select>
          <Select
            value={status}
            aria-label="Filter by status"
            onChange={(event) => {
              setStatus(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All statuses</option>
            {['active', 'paused', 'disconnected'].map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </Select>
          <Button
            variant="subtle"
            onClick={() => {
              setQ('');
              setLanguage('');
              setStatus('');
              setPage(1);
            }}
            disabled={!q && !language && !status}
          >
            Reset
          </Button>
        </div>
      </Card>

      <ErrorNote error={repositories.error} />

      {repositories.isLoading ? (
        <div className="py-16">
          <Spinner label="Loading repositories" />
        </div>
      ) : repositories.data && repositories.data.items.length > 0 ? (
        <>
          <Card>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-sm">
                <thead>
                  <tr className="border-b border-line text-left text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2 font-medium">Repository</th>
                    <th className="px-4 py-2 font-medium">Language</th>
                    <th className="px-4 py-2 font-medium">Open findings</th>
                    <th className="px-4 py-2 font-medium">Last scan</th>
                    <th className="px-4 py-2 font-medium">Status</th>
                    <th className="px-4 py-2" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {repositories.data.items.map((repository) => (
                    <tr key={repository.id} className="hover:bg-elevated/40">
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-1.5">
                          <RepoLink
                            repositoryId={repository.id}
                            fullName={repository.full_name}
                          />
                          {repository.is_demo ? <DemoBadge /> : null}
                          {repository.is_private ? <Tag>private</Tag> : null}
                        </div>
                        <p className="mt-0.5 text-[11px] text-muted">
                          {repository.description || 'No description'} ·{' '}
                          {repository.scans_7d} scan(s) in 7d
                        </p>
                        {repository.website_url ? (
                          <p className="mt-0.5 flex flex-wrap items-center gap-1 text-[11px] text-muted">
                            <Tag>website</Tag>
                            <span className="truncate">{repository.website_url}</span>
                            {repository.last_website_scan_at ? (
                              <span>
                                · audited {relativeTime(repository.last_website_scan_at)}
                              </span>
                            ) : null}
                          </p>
                        ) : null}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-sub">
                        {humanize(repository.language)}
                      </td>
                      <td className="px-4 py-2.5 text-xs">
                        <span className={repository.open_findings ? 'text-ink' : 'text-muted'}>
                          {repository.open_findings}
                        </span>
                        {repository.critical_findings > 0 ? (
                          <span className="ml-1 text-critical">
                            ({repository.critical_findings} critical)
                          </span>
                        ) : null}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-sub">
                        {repository.last_scan_at ? (
                          <>
                            {relativeTime(repository.last_scan_at)}
                            {repository.last_scan_status ? (
                              <span className="ml-1 text-muted">
                                ({repository.last_scan_status.replace(/_/g, ' ')})
                              </span>
                            ) : null}
                          </>
                        ) : (
                          <span className="text-muted">never scanned</span>
                        )}
                      </td>
                      <td className="px-4 py-2.5">
                        <div className="flex flex-wrap items-center gap-1">
                          <StatusBadge status={repository.status} />
                          {!repository.scan_enabled ? <Tag>scan off</Tag> : null}
                        </div>
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <div className="flex items-center justify-end gap-1">
                          {can('engineer') ? (
                            <Link
                              to={`/code/scans/new?repository=${repository.id}`}
                              className="btn-ghost !px-2 !py-1 text-xs"
                              title="Queue a scan"
                            >
                              <ScanLine className="h-3.5 w-3.5" />
                              Scan
                            </Link>
                          ) : null}
                          <Link
                            to={`/code/repositories/${repository.id}`}
                            className="btn-ghost !px-2 !py-1 text-xs"
                          >
                            Open
                          </Link>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={repositories.data.page}
              pages={repositories.data.pages}
              total={repositories.data.total}
              onChange={setPage}
            />
          </Card>
          <p className="mt-2 text-[11px] text-muted">
            Registered {formatDateTime(repositories.data.items[0]?.created_at)} for the first
            repository in this view.
          </p>
        </>
      ) : (
        <Card>
          <EmptyState
            icon={<Radar className="h-8 w-8" />}
            title="No repositories match this filter"
            description="Connect a GitHub App installation to import repositories, or register one manually to start scanning."
            action={
              can('admin') ? (
                <Button onClick={() => setOpen(true)}>
                  <Plus className="h-4 w-4" />
                  Register repository
                </Button>
              ) : (
                <Link to="/code/github" className="btn-ghost">
                  GitHub connections
                </Link>
              )
            }
          />
        </Card>
      )}

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title="Register a repository"
        description="Manual registration is for repositories AgentOps cannot import through a GitHub App installation."
        width="max-w-2xl"
        footer={
          <>
            <Button variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button
              onClick={() => create.mutate()}
              loading={create.isPending}
              disabled={!/^[\w.-]+\/[\w.-]+$/.test(draft.full_name.trim())}
            >
              Register
            </Button>
          </>
        }
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label="Full name"
            hint="owner/name, exactly as it appears on GitHub."
            className="sm:col-span-2"
          >
            <Input
              value={draft.full_name}
              onChange={(event) => setDraft({ ...draft, full_name: event.target.value })}
              placeholder="acme/payments-api"
              maxLength={255}
            />
          </Field>
          <Field label="Default branch">
            <Input
              value={draft.default_branch}
              onChange={(event) => setDraft({ ...draft, default_branch: event.target.value })}
              maxLength={160}
            />
          </Field>
          <Field label="Primary language">
            <Select
              value={draft.language}
              onChange={(event) =>
                setDraft({
                  ...draft,
                  language: event.target.value as RepositoryLanguage,
                  scanners: [],
                })
              }
            >
              {LANGUAGES.map((value) => (
                <option key={value} value={value}>
                  {humanize(value)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Description" className="sm:col-span-2">
            <Textarea
              value={draft.description}
              onChange={(event) => setDraft({ ...draft, description: event.target.value })}
              placeholder="What this repository owns and who is on call for it."
              maxLength={2000}
            />
          </Field>
          <Field
            label="Website URL"
            hint="Optional public HTTP(S) URL to audit. SSRF protections block private addresses; only same-host links and assets are probed."
            className="sm:col-span-2"
          >
            <Input
              value={draft.website_url}
              onChange={(event) => setDraft({ ...draft, website_url: event.target.value })}
              placeholder="https://app.example.com"
              maxLength={500}
            />
          </Field>
        </div>

        <label className="mt-3 flex items-start gap-2 rounded-lg border border-line bg-bg/40 px-3 py-2 text-xs">
          <input
            type="checkbox"
            checked={draft.website_authorized}
            onChange={(event) => setDraft({ ...draft, website_authorized: event.target.checked })}
            className="mt-0.5"
          />
          <span>
            <span className="font-medium text-ink">I am authorized to test this website</span>
            <span className="mt-0.5 block text-muted">
              Website audits only run against a URL you own or have explicit written permission to
              test. Unauthorized targets are refused by the server.
            </span>
          </span>
        </label>

        <label className="mt-3 flex items-start gap-2 rounded-lg border border-line bg-bg/40 px-3 py-2 text-xs">
          <input
            type="checkbox"
            checked={draft.is_demo}
            onChange={(event) => setDraft({ ...draft, is_demo: event.target.checked })}
            className="mt-0.5"
          />
          <span>
            <span className="font-medium text-ink">Demo repository</span>
            <span className="mt-0.5 block text-muted">
              Records that this repository is synthetic. Demo scans replay recorded scanner output
              and every finding is labelled. Real scans need an isolated sandbox runner.
            </span>
          </span>
        </label>

        <div className="mt-4">
          <p className="label">Scanners</p>
          <p className="mb-2 text-[11px] text-muted">
            Leave empty to use every scanner registered for this language.
          </p>
          <div className="grid gap-1.5 sm:grid-cols-2">
            {applicable.map((spec) => (
              <label
                key={spec.key}
                className="flex items-start gap-2 rounded border border-line bg-bg/40 px-2 py-1.5 text-xs"
              >
                <input
                  type="checkbox"
                  checked={draft.scanners.includes(spec.key)}
                  onChange={(event) =>
                    setDraft({
                      ...draft,
                      scanners: event.target.checked
                        ? [...draft.scanners, spec.key]
                        : draft.scanners.filter((key) => key !== spec.key),
                    })
                  }
                  className="mt-0.5"
                />
                <span>
                  <span className="text-ink">{spec.name}</span>
                  <span className="ml-1 text-muted">· {spec.category}</span>
                  {spec.requires_network ? (
                    <span className="ml-1 text-warning">network</span>
                  ) : null}
                </span>
              </label>
            ))}
          </div>
          <ErrorNote error={scanners.error} />
        </div>

        <div className="mt-3">
          <ErrorNote error={create.error} />
          {create.error ? (
            <p className="mt-1 flex items-center gap-1 text-[11px] text-muted">
              <ShieldAlert className="h-3 w-3" />
              Registration is restricted to administrators.
            </p>
          ) : null}
        </div>
      </Modal>
    </div>
  );
}
