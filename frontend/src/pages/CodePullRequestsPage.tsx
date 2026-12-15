import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, ExternalLink, GitPullRequest } from 'lucide-react';
import { api } from '@/lib/api';
import type { PullRequestRecord } from '@/lib/codeTypes';
import { formatDateTime, humanize, relativeTime } from '@/lib/format';
import {
  Card,
  EmptyState,
  ErrorNote,
  KeyValue,
  Modal,
  PageHeader,
  Pagination,
  Select,
  Spinner,
  StatusBadge,
  Tag,
} from '@/components/ui';

/**
 * Pull request records (`/code/pull-requests`).
 *
 * A record without a URL is an attempt that GitHub (or the missing App
 * configuration) rejected. Showing it as a row keeps the failure auditable
 * instead of hiding it.
 */
export function CodePullRequestsPage() {
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const [openId, setOpenId] = useState<string | null>(null);

  const pullRequests = useQuery({
    queryKey: ['code-pull-requests', status, page],
    queryFn: () =>
      api.code.pullRequests.list({ status: status || undefined, page, page_size: 20 }),
  });

  const detail = useQuery({
    queryKey: ['code-pull-request', openId],
    queryFn: () => api.code.pullRequests.get(openId as string),
    enabled: Boolean(openId),
  });

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Code intelligence"
        title="Pull requests"
        description="Every attempt to open a pull request, including blocked ones. AgentOps never merges, force-pushes or deploys."
        actions={
          <Link to="/code/approvals" className="btn-ghost">
            <GitPullRequest className="h-4 w-4" />
            Approval queue
          </Link>
        }
      />

      <Card className="mb-4">
        <div className="grid gap-2 px-4 py-3 sm:grid-cols-[1fr_auto]">
          <Select
            value={status}
            aria-label="Status"
            onChange={(event) => {
              setStatus(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All statuses</option>
            {['blocked', 'open', 'closed', 'merged', 'failed'].map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </Select>
          <button
            type="button"
            className="btn-subtle"
            disabled={!status}
            onClick={() => {
              setStatus('');
              setPage(1);
            }}
          >
            Reset
          </button>
        </div>
      </Card>

      <ErrorNote error={pullRequests.error} />

      {pullRequests.isLoading ? (
        <div className="py-16">
          <Spinner label="Loading pull requests" />
        </div>
      ) : pullRequests.data && pullRequests.data.items.length > 0 ? (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-sm">
              <thead>
                <tr className="border-b border-line text-left text-[10px] uppercase tracking-[0.1em] text-muted">
                  <th className="px-4 py-2 font-medium">Pull request</th>
                  <th className="px-4 py-2 font-medium">Branches</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">Created</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60">
                {pullRequests.data.items.map((record: PullRequestRecord) => (
                  <tr key={record.id} className="hover:bg-elevated/40">
                    <td className="px-4 py-2.5">
                      <p className="flex items-center gap-1.5 font-medium text-ink">
                        {record.url ? (
                          <a
                            href={record.url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-primary hover:underline"
                          >
                            #{record.number} {record.title}
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-sub">
                            <AlertTriangle className="h-3.5 w-3.5 text-warning" />
                            {record.title || 'Attempt without a URL'}
                          </span>
                        )}
                      </p>
                      {record.blocked_reason ? (
                        <p className="text-[11px] text-warning">
                          blocked: {record.blocked_reason.replace(/_/g, ' ')}
                        </p>
                      ) : null}
                      {record.error ? <p className="text-[11px] text-critical">{record.error}</p> : null}
                    </td>
                    <td className="px-4 py-2.5 text-[11px]">
                      <span className="mono text-sub">{record.head_branch}</span>
                      <span className="text-muted"> → </span>
                      <span className="mono text-sub">{record.base_branch}</span>
                    </td>
                    <td className="px-4 py-2.5">
                      <StatusBadge status={record.status} />
                    </td>
                    <td className="px-4 py-2.5 text-[11px] text-sub">
                      {relativeTime(record.created_at)}
                      <p className="text-muted">
                        synced {record.last_synced_at ? relativeTime(record.last_synced_at) : 'never'}
                      </p>
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <button
                        type="button"
                        className="btn-ghost !px-2 !py-1 text-xs"
                        onClick={() => setOpenId(record.id)}
                      >
                        Detail
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={pullRequests.data.page}
            pages={pullRequests.data.pages}
            total={pullRequests.data.total}
            onChange={setPage}
          />
        </Card>
      ) : (
        <Card>
          <EmptyState
            icon={<GitPullRequest className="h-8 w-8" />}
            title="No pull request attempts"
            description="A pull request is requested from an approved proposal. Without GitHub App credentials each attempt is stored as blocked with the missing configuration named."
            action={
              <Link to="/code/fixes" className="btn-ghost">
                Browse fix proposals
              </Link>
            }
          />
        </Card>
      )}

      <Modal
        open={openId !== null}
        onClose={() => setOpenId(null)}
        title="Pull request record"
        width="max-w-2xl"
      >
        <ErrorNote error={detail.error} />
        {detail.isLoading ? (
          <Spinner label="Loading record" />
        ) : detail.data ? (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={detail.data.status} />
              {detail.data.number ? <Tag>#{detail.data.number}</Tag> : <Tag>no number</Tag>}
              {detail.data.url ? (
                <a
                  href={detail.data.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
                >
                  {detail.data.url}
                  <ExternalLink className="h-3 w-3" />
                </a>
              ) : (
                <span className="text-[11px] text-warning">No URL was produced.</span>
              )}
            </div>
            <dl className="grid gap-3 sm:grid-cols-2">
              <KeyValue label="Head branch">
                <span className="mono text-xs">{detail.data.head_branch}</span>
              </KeyValue>
              <KeyValue label="Base branch">
                <span className="mono text-xs">{detail.data.base_branch}</span>
              </KeyValue>
              <KeyValue label="Created">{formatDateTime(detail.data.created_at)}</KeyValue>
              <KeyValue label="Last synced">{formatDateTime(detail.data.last_synced_at)}</KeyValue>
              <KeyValue label="Proposal">
                <Link to={`/code/patches/${detail.data.patch_id}`} className="text-primary hover:underline">
                  open proposal
                </Link>
              </KeyValue>
              <KeyValue label="Finding">
                <Link to={`/code/findings/${detail.data.finding_id}`} className="text-primary hover:underline">
                  open finding
                </Link>
              </KeyValue>
            </dl>
            {detail.data.body ? (
              <div>
                <p className="text-[11px] uppercase tracking-[0.08em] text-muted">Body</p>
                <pre className="mt-1 whitespace-pre-wrap rounded-lg border border-line bg-bg/60 p-3 text-[11.5px] text-sub">
                  {detail.data.body}
                </pre>
              </div>
            ) : null}
            {detail.data.blocked_reason ? (
              <p className="rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-[11px] text-warning">
                Blocked reason: {detail.data.blocked_reason.replace(/_/g, ' ')}
              </p>
            ) : null}
            {detail.data.error ? (
              <p className="rounded-lg border border-critical/30 bg-critical/10 px-3 py-2 text-[11px] text-critical">
                {detail.data.error}
              </p>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
