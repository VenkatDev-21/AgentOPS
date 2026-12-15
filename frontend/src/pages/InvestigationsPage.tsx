import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Cpu, Sparkles, Workflow } from 'lucide-react';
import { api } from '@/lib/api';
import { formatMs, formatNumber, humanize, relativeTime } from '@/lib/format';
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

const STATUS_OPTIONS = ['pending', 'running', 'waiting_approval', 'completed', 'failed', 'cancelled'];

export function InvestigationsPage() {
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);

  const catalog = useQuery({ queryKey: ['agent-catalog'], queryFn: api.investigations.catalog });
  const runs = useQuery({
    queryKey: ['investigations', status, page],
    queryFn: () =>
      api.investigations.list({ status: status || undefined, page, page_size: 20 }),
    refetchInterval: 15_000,
  });

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Seven-agent workflow"
        title="AI investigation"
        description="A LangGraph workflow, not a chat: each agent has a typed contract, records evidence and persists its checkpoint."
        actions={
          catalog.data ? (
            <span className="chip border-info/30 bg-info/10 text-info">
              <Cpu className="h-3 w-3" />
              {catalog.data.provider.provider} · {catalog.data.provider.live ? 'live model' : 'deterministic mock'}
            </span>
          ) : null
        }
      />

      <div className="mb-4 grid gap-4 xl:grid-cols-[1fr_1.4fr]">
        <Card>
          <CardHeader title="Agent pipeline" subtitle="Seven specialised agents in order" />
          <ol className="space-y-2 px-5 py-4">
            {(catalog.data?.agents ?? []).map((agent) => (
              <li key={agent.name} className="flex items-start gap-3">
                <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-elevated text-[11px] font-semibold text-primary">
                  {agent.order}
                </span>
                <div className="min-w-0">
                  <p className="text-sm font-medium text-ink">{agent.title}</p>
                  <p className="text-xs leading-relaxed text-muted">{agent.description}</p>
                </div>
              </li>
            ))}
            {catalog.isLoading ? <Spinner /> : null}
          </ol>
        </Card>

        <Card>
          <CardHeader
            title="Recent runs"
            subtitle="Newest first · refreshes every 15 seconds"
            action={
              <Select
                className="!w-auto !py-1.5 text-xs"
                value={status}
                onChange={(event) => {
                  setStatus(event.target.value);
                  setPage(1);
                }}
                aria-label="Filter runs by status"
              >
                <option value="">All statuses</option>
                {STATUS_OPTIONS.map((value) => (
                  <option key={value} value={value}>
                    {value.replace(/_/g, ' ')}
                  </option>
                ))}
              </Select>
            }
          />
          <ErrorNote error={runs.error} />
          {runs.isLoading ? (
            <div className="py-14">
              <Spinner />
            </div>
          ) : runs.data && runs.data.items.length > 0 ? (
            <>
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Run</th>
                      <th>Status</th>
                      <th>Current agent</th>
                      <th>Started</th>
                      <th className="text-right">Duration</th>
                      <th className="text-right">Tokens</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs.data.items.map((run) => (
                      <tr key={run.id}>
                        <td>
                          <Link to={`/investigations/${run.id}`} className="mono text-primary hover:text-cyan">
                            {run.id.slice(0, 8)}
                          </Link>
                          <span className="ml-2 text-[11px] text-muted">
                            incident {run.incident_id.slice(0, 8)}
                          </span>
                        </td>
                        <td>
                          <StatusBadge status={run.status} />
                        </td>
                        <td className="text-xs">{humanize(run.current_agent)}</td>
                        <td className="text-xs text-muted">{relativeTime(run.started_at ?? run.created_at)}</td>
                        <td className="text-right text-xs">{formatMs(run.duration_ms)}</td>
                        <td className="text-right text-xs">{formatNumber(run.total_tokens)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pagination
                page={runs.data.page}
                pages={runs.data.pages}
                total={runs.data.total}
                onChange={setPage}
              />
            </>
          ) : (
            <EmptyState
              icon={<Workflow className="h-8 w-8" />}
              title="No investigation runs"
              description="Open an incident and start an AI investigation to populate this list."
              action={
                <Link to="/incidents" className="btn-ghost">
                  <Sparkles className="h-4 w-4" />
                  Go to incidents
                </Link>
              }
            />
          )}
        </Card>
      </div>

      <Card>
        <CardHeader title="Why a workflow and not a chat" />
        <div className="grid gap-4 px-5 py-4 text-sm leading-relaxed text-sub sm:grid-cols-3">
          <p>
            A chat answer cannot be audited. Here every step stores its inputs, outputs, tools and the
            evidence it produced, so a reviewer can replay the reasoning.
          </p>
          <p>
            The graph pauses at a human approval gate. Nothing that changes a system is executed
            without a named engineer deciding on it.
          </p>
          <p>
            Checkpoints live in the database, so a run can resume after approval even if the API
            process restarted in between.
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5 border-t border-line px-5 py-3">
          <Tag>intake</Tag>
          <Tag>investigation</Tag>
          <Tag>root_cause</Tag>
          <Tag>remediation_planner</Tag>
          <Tag>action</Tag>
          <Tag>verification</Tag>
          <Tag>reporting</Tag>
        </div>
      </Card>
    </div>
  );
}
