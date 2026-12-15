import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { BadgeCheck, FileCheck2, ShieldCheck } from 'lucide-react';
import { api } from '@/lib/api';
import type { PatchSummary } from '@/lib/codeTypes';
import { humanize, relativeTime } from '@/lib/format';
import { useAuth } from '@/app/AuthProvider';
import { RepoLink } from '@/components/code';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  PageHeader,
  Pagination,
  Spinner,
  Stat,
  StatusBadge,
  Tag,
} from '@/components/ui';

/**
 * Approval queue (`/code/approvals`) and validation queue (`/code/validation`).
 *
 * Approving happens on the patch page, where the reviewer sees the diff, the
 * validation checks and whether tests actually ran. This page only routes them
 * there — it never offers a one-click approve.
 */
export function CodeApprovalsPage({ variant = 'approvals' }: { variant?: 'approvals' | 'validation' }) {
  const { can } = useAuth();
  const [page, setPage] = useState(1);

  const statuses = variant === 'approvals' ? ['awaiting_approval'] : ['pending_validation', 'validation_failed'];

  const patches = useQuery({
    queryKey: ['code-patches', 'queue', variant, page],
    queryFn: () => api.code.patches.list({ status: statuses, page, page_size: 20 }),
  });

  const summary = useQuery({ queryKey: ['code-summary'], queryFn: api.code.summary });

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Review workflow"
        title={variant === 'approvals' ? 'Approval queue' : 'Validation queue'}
        description={
          variant === 'approvals'
            ? 'Proposals that passed validation and wait for a human decision. The author of a proposal cannot approve it.'
            : 'Proposals whose static validation has not passed. A proposal cannot reach the approval queue while validation is pending or failed.'
        }
        actions={
          <Link to="/code/fixes" className="btn-ghost">
            <ShieldCheck className="h-4 w-4" />
            All fix proposals
          </Link>
        }
      />

      <div className="mb-4 grid gap-3 sm:grid-cols-3">
        <Stat
          label="Awaiting approval"
          value={summary.data?.patches_pending_approval ?? '—'}
          hint="proposals with a human decision pending"
          tone={
            (summary.data?.patches_pending_approval ?? 0) > 0 ? 'text-warning' : 'text-ink'
          }
        />
        <Stat label="Open pull requests" value={summary.data?.pull_requests_open ?? '—'} hint="opened via the GitHub App" />
        <Stat label="Proposals total" value={summary.data?.patches_total ?? '—'} hint="including rejected and superseded" />
      </div>

      <ErrorNote error={patches.error} />

      {patches.isLoading ? (
        <div className="py-16">
          <Spinner label="Loading queue" />
        </div>
      ) : patches.data && patches.data.items.length > 0 ? (
        <Card>
          <CardHeader
            title={variant === 'approvals' ? 'Waiting on a reviewer' : 'Waiting on validation'}
            subtitle={
              variant === 'approvals'
                ? 'Open a proposal to read the diff before deciding.'
                : 'Re-run validation from the proposal page; without a sandbox, tests are recorded as not run.'
            }
          />
          <ul className="divide-y divide-line/60">
            {patches.data.items.map((patch: PatchSummary) => (
              <li key={patch.id} className="flex flex-wrap items-start gap-2 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <Link
                    to={`/code/patches/${patch.id}`}
                    className="text-sm font-medium text-ink hover:text-primary"
                  >
                    {patch.title}
                  </Link>
                  <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
                    <span>{patch.finding_title || 'finding'}</span>
                    <span>·</span>
                    <RepoLink repositoryId={patch.repository_id} fullName={patch.repository_full_name} />
                    <span>·</span>
                    <span>{patch.files_changed} file(s)</span>
                    <span>·</span>
                    <span className="text-success">+{patch.additions}</span>
                    <span className="text-critical">-{patch.deletions}</span>
                  </p>
                  <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                    <StatusBadge status={patch.status} />
                    {patch.validation_status ? (
                      <Tag>validation {patch.validation_status.replace(/_/g, ' ')}</Tag>
                    ) : (
                      <Tag>not validated</Tag>
                    )}
                    <Tag>risk {patch.risk_level}</Tag>
                    <span className="text-muted">created {relativeTime(patch.created_at)}</span>
                  </p>
                </div>
                <div className="flex items-center gap-1">
                  {can('engineer') ? (
                    <Link to={`/code/patches/${patch.id}`} className="btn-primary !px-2 !py-1 text-xs">
                      <BadgeCheck className="h-3.5 w-3.5" />
                      Review
                    </Link>
                  ) : (
                    <Link to={`/code/patches/${patch.id}`} className="btn-ghost !px-2 !py-1 text-xs">
                      Open
                    </Link>
                  )}
                </div>
              </li>
            ))}
          </ul>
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
            icon={<FileCheck2 className="h-8 w-8" />}
            title={variant === 'approvals' ? 'Nothing waiting for approval' : 'Nothing waiting for validation'}
            description={
              variant === 'approvals'
                ? 'Proposals appear here after their static validation passes. A deterministic scan on a demo repository never produces a proposal by itself.'
                : humanize('pending_validation') +
                  ' and validation_failed proposals appear here. Every new proposal starts as pending validation.'
            }
            action={
              <Link to="/code/fixes" className="btn-ghost">
                Browse fix proposals
              </Link>
            }
          />
        </Card>
      )}
    </div>
  );
}
