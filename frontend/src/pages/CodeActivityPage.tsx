import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Activity, FileText } from 'lucide-react';
import { api } from '@/lib/api';
import type { CodeAuditEvent, RepositorySummary } from '@/lib/codeTypes';
import { relativeTime } from '@/lib/format';
import { RepoLink } from '@/components/code';
import {
  Card,
  EmptyState,
  ErrorNote,
  PageHeader,
  Pagination,
  Select,
  Spinner,
  Tag,
} from '@/components/ui';

/**
 * Activity trail (`/code/activity`).
 *
 * Reads the domain audit table (`repository_audit_events`), which is written
 * in the same transaction as each mutation.
 */
export function CodeActivityPage() {
  const [repositoryId, setRepositoryId] = useState('');
  const [action, setAction] = useState('');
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
  });

  const actions = useMemo(
    () => Array.from(new Set((audit.data?.items ?? []).map((event) => event.action))).sort(),
    [audit.data],
  );

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Activity"
        title="Activity trail"
        description="Domain audit events written alongside each mutation: repository registration, scans, finding transitions, patch decisions and pull request attempts."
        actions={
          <Link to="/code/reports/audit" className="btn-ghost">
            <FileText className="h-4 w-4" />
            Analysis report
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
            <option value="">All projects</option>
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
            description="Register a project, queue an analysis or triage a finding — each action writes an audit event."
          />
        </Card>
      )}
    </div>
  );
}

function repositoryName(items: RepositorySummary[] | undefined, id: string): string {
  return items?.find((item) => item.id === id)?.full_name ?? id.slice(0, 8);
}
