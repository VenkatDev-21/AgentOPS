import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Bot, FileDiff, FlaskConical, Sparkles } from 'lucide-react';
import { api } from '@/lib/api';
import type { CodeInvestigationSummary, PatchSummary } from '@/lib/codeTypes';
import { humanize, relativeTime } from '@/lib/format';
import { CapabilityStrip, DemoBadge, RepoLink } from '@/components/code';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  PageHeader,
  Pagination,
  Select,
  Spinner,
  StatusBadge,
  Tag,
} from '@/components/ui';

/**
 * Investigation runs (`/code/investigations`) and fix proposals (`/code/fixes`).
 *
 * A run records which provider produced it. When no LLM is configured the
 * provider is `deterministic` and the UI says so instead of implying an agent
 * reasoned about the code.
 */
export function CodeInvestigationsPage({ variant = 'investigations' }: { variant?: 'investigations' | 'fixes' }) {
  const [params] = useSearchParams();
  const [repositoryId, setRepositoryId] = useState(params.get('repository') ?? '');
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);

  const capabilities = useQuery({ queryKey: ['code-capabilities'], queryFn: api.code.capabilities });
  const repositories = useQuery({
    queryKey: ['code-repositories', 'picker'],
    queryFn: () => api.code.repositories.list({ page_size: 200 }),
  });

  const investigations = useQuery({
    queryKey: ['code-investigations', repositoryId, status, page],
    queryFn: () =>
      api.code.investigations.list({
        repository_id: repositoryId || undefined,
        status: status || undefined,
        page,
        page_size: 20,
      }),
    enabled: variant === 'investigations',
  });

  const patches = useQuery({
    queryKey: ['code-patches', 'fixes', repositoryId, status, page],
    queryFn: () =>
      api.code.patches.list({
        repository_id: repositoryId || undefined,
        status: status || undefined,
        page,
        page_size: 20,
      }),
    enabled: variant === 'fixes',
  });

  const statuses =
    variant === 'investigations'
      ? ['pending', 'running', 'completed', 'failed']
      : [
          'draft',
          'pending_validation',
          'validation_failed',
          'awaiting_approval',
          'approved',
          'rejected',
          'superseded',
        ];

  const loading = variant === 'investigations' ? investigations.isLoading : patches.isLoading;
  const error = variant === 'investigations' ? investigations.error : patches.error;
  const data = variant === 'investigations' ? investigations.data : patches.data;

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Code intelligence"
        title={variant === 'investigations' ? 'Investigation runs' : 'Fix proposals'}
        description={
          variant === 'investigations'
            ? 'Evidence-backed analyses launched from a finding. Each run records its provider, model and confidence; deterministic runs are labelled as such.'
            : 'Patch proposals with their validation verdict and approval state. A proposal is never described as a fix until an approver approves it and the pull request exists.'
        }
        actions={
          variant === 'investigations' ? (
            <Link to="/code/findings?kind=ai_hypothesis" className="btn-ghost">
              <Sparkles className="h-4 w-4" />
              Findings with hypotheses
            </Link>
          ) : (
            <Link to="/code/approvals" className="btn-ghost">
              <FileDiff className="h-4 w-4" />
              Approval queue
            </Link>
          )
        }
      />

      {variant === 'investigations' ? (
        <>
          <ErrorNote error={capabilities.error} />
          <CapabilityStrip capabilities={capabilities.data} />
        </>
      ) : null}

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
            value={status}
            aria-label="Status"
            onChange={(event) => {
              setStatus(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All statuses</option>
            {statuses.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </Select>
          <button
            type="button"
            className="btn-subtle"
            disabled={!repositoryId && !status}
            onClick={() => {
              setRepositoryId('');
              setStatus('');
              setPage(1);
            }}
          >
            Reset
          </button>
        </div>
      </Card>

      <ErrorNote error={error} />

      {loading ? (
        <div className="py-16">
          <Spinner label="Loading" />
        </div>
      ) : variant === 'investigations' && investigations.data ? (
        investigations.data.items.length > 0 ? (
          <div className="space-y-2">
            {investigations.data.items.map((run: CodeInvestigationSummary) => (
              <Card key={run.id} className="p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <Bot className="h-4 w-4 text-muted" />
                  <Link
                    to={`/code/findings/${run.finding_id}`}
                    className="text-sm font-medium text-ink hover:text-primary"
                  >
                    {run.finding_title || 'Finding'}
                  </Link>
                  <StatusBadge status={run.status} />
                  {run.ai_generated ? (
                    <Tag>AI generated · {run.provider}</Tag>
                  ) : (
                    <Tag>deterministic · {run.provider}</Tag>
                  )}
                  {run.model ? <span className="text-[11px] text-muted">{run.model}</span> : null}
                  {run.requires_manual_investigation ? <Tag>manual investigation required</Tag> : null}
                  {run.auto_remediation_safe ? <Tag>auto-remediation safe</Tag> : null}
                  {run.evidence.length > 0 ? (
                    <span className="text-[11px] text-muted">{run.evidence.length} evidence item(s)</span>
                  ) : null}
                  <span className="ml-auto text-[11px] text-muted">{relativeTime(run.created_at)}</span>
                </div>
                {run.repository_full_name && run.repository_id ? (
                  <p className="mt-1 text-[11px] text-muted">
                    <RepoLink repositoryId={run.repository_id} fullName={run.repository_full_name} />
                  </p>
                ) : null}
                <p className="mt-2 text-xs leading-relaxed text-sub">{run.summary || 'No summary recorded.'}</p>
                {run.root_cause ? (
                  <p className="mt-1 text-[11px] leading-relaxed text-muted">
                    <span className="font-medium text-sub">Root cause:</span> {run.root_cause}
                  </p>
                ) : null}
                <p className="mt-1 text-[11px] text-muted">
                  confidence {Math.round(run.confidence * 100)}%
                  {run.error ? <span className="ml-2 text-critical">{run.error}</span> : null}
                </p>
              </Card>
            ))}
          </div>
        ) : (
          <Card>
            <EmptyState
              icon={<FlaskConical className="h-8 w-8" />}
              title="No investigations recorded"
              description="Open a finding and choose Investigate. Without an LLM provider the run is a deterministic summary of the scanner evidence, labelled as such."
              action={
                <Link to="/code/findings" className="btn-primary">
                  Open findings
                </Link>
              }
            />
          </Card>
        )
      ) : variant === 'fixes' && patches.data ? (
        patches.data.items.length > 0 ? (
          <Card>
            <CardHeader
              title="Proposals"
              subtitle="Validation and approval state are independent of the scanner finding"
            />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[920px] text-sm">
                <thead>
                  <tr className="border-b border-line text-left text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2 font-medium">Proposal</th>
                    <th className="px-4 py-2 font-medium">Finding</th>
                    <th className="px-4 py-2 font-medium">Change</th>
                    <th className="px-4 py-2 font-medium">Validation</th>
                    <th className="px-4 py-2 font-medium">Status</th>
                    <th className="px-4 py-2 font-medium">Risk</th>
                    <th className="px-4 py-2" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {patches.data.items.map((patch: PatchSummary) => (
                    <tr key={patch.id} className="hover:bg-elevated/40">
                      <td className="px-4 py-2.5">
                        <Link to={`/code/patches/${patch.id}`} className="font-medium text-ink hover:text-primary">
                          {patch.title}
                        </Link>
                        <p className="text-[11px] text-muted">
                          {patch.branch_name} · {patch.generated_by} ·{' '}
                          {relativeTime(patch.created_at)}
                        </p>
                      </td>
                      <td className="px-4 py-2.5 text-xs">
                        <Link
                          to={`/code/findings/${patch.finding_id}`}
                          className="text-sub hover:text-primary"
                        >
                          {patch.finding_title || patch.finding_id.slice(0, 8)}
                        </Link>
                        <p className="text-[11px] text-muted">
                          {patch.repository_full_name ? (
                            <RepoLink repositoryId={patch.repository_id} fullName={patch.repository_full_name} />
                          ) : null}
                        </p>
                      </td>
                      <td className="px-4 py-2.5 text-[11px] text-sub">
                        {patch.files_changed} file(s)
                        <p className="text-muted">
                          +{patch.additions} / -{patch.deletions}
                        </p>
                      </td>
                      <td className="px-4 py-2.5 text-xs">
                        {patch.validation_status ? (
                          <>
                            <StatusBadge status={patch.validation_status} />
                            {patch.validation_blocked ? (
                              <p className="mt-0.5">
                                <Tag>tests blocked</Tag>
                              </p>
                            ) : null}
                          </>
                        ) : (
                          <span className="text-muted">not validated</span>
                        )}
                      </td>
                      <td className="px-4 py-2.5">
                        <StatusBadge status={patch.status} />
                      </td>
                      <td className="px-4 py-2.5">
                        <Tag>{patch.risk_level}</Tag>
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <Link to={`/code/patches/${patch.id}`} className="btn-ghost !px-2 !py-1 text-xs">
                          Review
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={patches.data.page}
              pages={patches.data.pages}
              total={patches.data.total}
              onChange={setPage}
            />
          </Card>
        ) : (
          <Card>
            <EmptyState
              icon={<FileDiff className="h-8 w-8" />}
              title="No fix proposals"
              description="Patch proposals come from a finding: either a human-authored unified diff or the remediation workflow's Fix Agent using file content supplied by an engineer. Demo fixtures produce findings but never a fix."
              action={
                <Link to="/code/findings" className="btn-primary">
                  Open findings
                </Link>
              }
            />
          </Card>
        )
      ) : null}

      {data && variant === 'investigations' && investigations.data ? (
        <Pagination
          page={investigations.data.page}
          pages={investigations.data.pages}
          total={investigations.data.total}
          onChange={setPage}
        />
      ) : null}

      {variant === 'investigations' ? (
        <p className="mt-3 flex items-center gap-1 text-[11px] text-muted">
          <DemoBadge /> marks findings that came from replayed fixtures — their investigations are
          analyses of synthetic evidence.
        </p>
      ) : null}
    </div>
  );
}
