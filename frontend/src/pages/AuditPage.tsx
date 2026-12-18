import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Activity, Coins, Filter, ScrollText, Search, ShieldCheck } from 'lucide-react';
import { api } from '@/lib/api';
import { formatCost, formatDateTime, formatMs, formatNumber, humanize, relativeTime } from '@/lib/format';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Input,
  PageHeader,
  Pagination,
  Select,
  Spinner,
  Stat,
  Tabs,
  Tag,
} from '@/components/ui';

type View = 'events' | 'usage';

export function AuditPage() {
  const [view, setView] = useState<View>('events');
  const [q, setQ] = useState('');
  const [action, setAction] = useState('');
  const [entityType, setEntityType] = useState('');
  const [page, setPage] = useState(1);
  const [usagePage, setUsagePage] = useState(1);

  const summary = useQuery({ queryKey: ['audit-summary'], queryFn: api.audit.summary });
  const usageSummary = useQuery({ queryKey: ['audit-usage-summary'], queryFn: api.audit.usageSummary });

  const events = useQuery({
    queryKey: ['audit-events', q, action, entityType, page],
    queryFn: () =>
      api.audit.events({
        q: q.trim() || undefined,
        action: action || undefined,
        entity_type: entityType.trim() || undefined,
        page,
        page_size: 30,
      }),
    enabled: view === 'events',
  });

  const usage = useQuery({
    queryKey: ['audit-usage', usagePage],
    queryFn: () => api.audit.usage({ page: usagePage, page_size: 30 }),
    enabled: view === 'usage',
  });

  const successRate =
    usageSummary.data && usageSummary.data.calls > 0
      ? ((usageSummary.data.calls - usageSummary.data.failures) / usageSummary.data.calls) * 100
      : null;
  const unpricedCalls = usageSummary.data?.unpriced_calls ?? 0;
  const usageUnknownCalls = usageSummary.data?.usage_unknown_calls ?? 0;
  const costIncomplete =
    usageSummary.data?.cost_complete === false || unpricedCalls > 0 || usageUnknownCalls > 0;

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Audit center"
        title="Audit trail"
        description="Append-only by construction: there is no update or delete path in the codebase. Every privileged action and every model call is recorded with its actor, request id and outcome."
        actions={
          <span className="chip border-success/30 bg-success/10 text-success">
            <ShieldCheck className="h-3 w-3" />
            administrators only
          </span>
        }
      />

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          label="Audit events"
          value={formatNumber(summary.data?.total_events ?? 0)}
          icon={<ScrollText className="h-4 w-4" />}
        />
        <Stat
          label="Model calls"
          value={formatNumber(usageSummary.data?.calls ?? 0)}
          hint={
            usageUnknownCalls > 0
              ? `${formatNumber(usageSummary.data?.total_tokens ?? 0)} known tokens · ${formatNumber(usageUnknownCalls)} unknown-usage calls excluded`
              : `${formatNumber(usageSummary.data?.total_tokens ?? 0)} tokens`
          }
          icon={<Activity className="h-4 w-4" />}
        />
        <Stat
          label="Model spend"
          value={formatCost(usageSummary.data?.estimated_cost_usd ?? 0)}
          hint={
            costIncomplete
              ? `cost incomplete · ${formatNumber(unpricedCalls)} unpriced, ${formatNumber(usageUnknownCalls)} unknown-usage calls excluded`
              : 'estimated, provider-agnostic'
          }
          icon={<Coins className="h-4 w-4" />}
        />
        <Stat
          label="Call success"
          value={successRate === null ? '—' : `${successRate.toFixed(1)}%`}
          tone={
            successRate === null ? 'text-ink' : successRate >= 99 ? 'text-success' : 'text-warning'
          }
          hint={`${usageSummary.data?.failures ?? 0} failures · avg ${formatMs(usageSummary.data?.average_latency_ms)}`}
        />
      </div>

      <div className="mb-4">
        <Tabs<View>
          tabs={[
            { id: 'events', label: 'Event log', count: summary.data?.total_events },
            { id: 'usage', label: 'Model usage', count: usageSummary.data?.calls },
          ]}
          value={view}
          onChange={(next) => {
            setView(next);
            setPage(1);
            setUsagePage(1);
          }}
        />
      </div>

      <div className="grid gap-4 xl:grid-cols-[1fr_2.6fr]">
        <div className="space-y-4">
          <Card>
            <CardHeader title="Top actions" subtitle="Most frequent privileged operations" />
            {summary.isLoading ? (
              <div className="px-5 py-6">
                <Spinner />
              </div>
            ) : (
              <ul className="divide-y divide-line/60">
                {(summary.data?.top_actions ?? []).map((row) => (
                  <li key={row.action} className="flex items-center justify-between gap-2 px-5 py-2">
                    <span className="mono truncate text-[11px] text-sub">{row.action}</span>
                    <span className="text-xs text-muted">{formatNumber(row.count)}</span>
                  </li>
                ))}
                {(summary.data?.top_actions ?? []).length === 0 ? (
                  <li className="px-5 py-4 text-xs text-muted">Nothing recorded yet.</li>
                ) : null}
              </ul>
            )}
          </Card>

          <Card>
            <CardHeader title="Spend by agent" subtitle="Where the tokens go" />
            {(usageSummary.data?.by_agent ?? []).length === 0 ? (
              <p className="px-5 py-4 text-xs text-muted">No model calls recorded.</p>
            ) : (
              <ul className="divide-y divide-line/60">
                {usageSummary.data?.by_agent.map((row) => (
                  <li key={row.agent_name} className="px-5 py-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs text-ink">{humanize(row.agent_name)}</p>
                      <span className="text-[11px] text-muted">
                        {formatCost(row.estimated_cost_usd)}
                        {row.cost_complete === false ? (
                          <span className="text-warning"> · incomplete</span>
                        ) : null}
                      </span>
                    </div>
                    <p className="text-[10px] text-muted">
                      {formatNumber(row.calls)} calls · {formatNumber(row.total_tokens)}{' '}
                      {(row.usage_unknown_calls ?? 0) > 0 ? 'known tokens' : 'tokens'}
                      {(row.unpriced_calls ?? 0) > 0
                        ? ` · ${formatNumber(row.unpriced_calls)} unpriced`
                        : ''}
                      {(row.usage_unknown_calls ?? 0) > 0
                        ? ` · ${formatNumber(row.usage_unknown_calls)} unknown usage`
                        : ''}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        {view === 'events' ? (
          <Card>
            <CardHeader
              title="Event log"
              subtitle="Newest first · nothing here can be edited or removed"
            />
            <div className="grid gap-2 border-b border-line px-5 py-3 sm:grid-cols-[1.4fr_0.9fr_0.7fr_auto]">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
                <Input
                  className="!pl-8"
                  placeholder="Search descriptions and actors…"
                  value={q}
                  onChange={(event) => {
                    setQ(event.target.value);
                    setPage(1);
                  }}
                />
              </div>
              <Select
                value={action}
                onChange={(event) => {
                  setAction(event.target.value);
                  setPage(1);
                }}
                aria-label="Filter by action"
              >
                <option value="">All actions</option>
                {(summary.data?.available_actions ?? []).map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </Select>
              <Input
                placeholder="entity type"
                value={entityType}
                onChange={(event) => {
                  setEntityType(event.target.value);
                  setPage(1);
                }}
                aria-label="Filter by entity type"
              />
              <button
                type="button"
                className="btn-subtle"
                onClick={() => {
                  setQ('');
                  setAction('');
                  setEntityType('');
                  setPage(1);
                }}
                disabled={!q && !action && !entityType}
              >
                <Filter className="h-3.5 w-3.5" />
                Reset
              </button>
            </div>

            <ErrorNote error={events.error} />
            {events.isLoading ? (
              <div className="py-14">
                <Spinner label="Loading audit events" />
              </div>
            ) : events.data && events.data.items.length > 0 ? (
              <>
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>When</th>
                        <th>Actor</th>
                        <th>Action</th>
                        <th>Entity</th>
                        <th>Description</th>
                        <th>Request</th>
                      </tr>
                    </thead>
                    <tbody>
                      {events.data.items.map((event) => (
                        <tr key={event.id}>
                          <td className="whitespace-nowrap text-[11px] text-muted">
                            {formatDateTime(event.created_at)}
                          </td>
                          <td>
                            <p className="text-xs text-ink">{event.actor_label}</p>
                            <p className="text-[10px] text-muted">{humanize(event.actor_type)}</p>
                          </td>
                          <td>
                            <span className="mono text-[11px] text-primary">{event.action}</span>
                          </td>
                          <td>
                            <p className="text-[11px] text-sub">{humanize(event.entity_type)}</p>
                            {event.entity_id ? (
                              <p className="mono text-[10px] text-muted">{event.entity_id.slice(0, 8)}</p>
                            ) : null}
                          </td>
                          <td className="max-w-[280px]">
                            <p className="truncate text-xs text-sub" title={event.description}>
                              {event.description}
                            </p>
                            {event.ip_address ? (
                              <p className="mono text-[10px] text-muted">{event.ip_address}</p>
                            ) : null}
                          </td>
                          <td className="mono text-[10px] text-muted">
                            {event.request_id ? event.request_id.slice(0, 8) : '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Pagination
                  page={events.data.page}
                  pages={events.data.pages}
                  total={events.data.total}
                  onChange={setPage}
                />
              </>
            ) : (
              <EmptyState
                icon={<ScrollText className="h-8 w-8" />}
                title="No audit events match"
                description="Adjust the filters, or perform an action in another tab to generate entries."
              />
            )}
          </Card>
        ) : (
          <Card>
            <CardHeader
              title="Model usage ledger"
              subtitle="One row per provider call, including failures"
              action={<Tag>provider agnostic</Tag>}
            />
            <ErrorNote error={usage.error} />
            {usage.isLoading ? (
              <div className="py-14">
                <Spinner label="Loading usage" />
              </div>
            ) : usage.data && usage.data.items.length > 0 ? (
              <>
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>When</th>
                        <th>Agent</th>
                        <th>Provider / model</th>
                        <th>Operation</th>
                        <th className="text-right">Tokens</th>
                        <th className="text-right">Latency</th>
                        <th className="text-right">Cost</th>
                        <th>Outcome</th>
                      </tr>
                    </thead>
                    <tbody>
                      {usage.data.items.map((row) => (
                        <tr key={row.id}>
                          <td className="whitespace-nowrap text-[11px] text-muted">
                            {relativeTime(row.created_at)}
                          </td>
                          <td className="text-xs">{humanize(row.agent_name)}</td>
                          <td className="text-[11px] text-sub">
                            {row.provider}
                            <span className="text-muted"> / {row.model}</span>
                          </td>
                          <td className="text-[11px] text-muted">{humanize(row.operation)}</td>
                          <td className="text-right text-xs">
                            {row.pricing_status === 'usage_unknown' ? (
                              <span
                                className="text-warning"
                                title="Provider did not return token usage metadata"
                              >
                                Unknown
                              </span>
                            ) : (
                              formatNumber(row.total_tokens)
                            )}
                          </td>
                          <td className="text-right text-xs">{formatMs(row.latency_ms)}</td>
                          <td className="text-right text-xs">
                            {row.pricing_status === 'unpriced' ? (
                              <span
                                className="text-warning"
                                title="No verified price for this model; cost is unknown"
                              >
                                Unpriced
                              </span>
                            ) : row.pricing_status === 'usage_unknown' ? (
                              <span
                                className="text-warning"
                                title="Provider did not return usage metadata; cost cannot be determined"
                              >
                                Unknown
                              </span>
                            ) : (
                              <span
                                title={
                                  row.pricing_status === 'zero_usage'
                                    ? 'Provider explicitly reported zero token usage'
                                    : undefined
                                }
                              >
                                {formatCost(row.estimated_cost_usd)}
                              </span>
                            )}
                          </td>
                          <td>
                            {row.success ? (
                              <span className="chip border-success/30 bg-success/10 text-success">ok</span>
                            ) : (
                              <span
                                className="chip border-critical/30 bg-critical/10 text-critical"
                                title={row.error_message ?? 'Provider error'}
                              >
                                failed
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Pagination
                  page={usage.data.page}
                  pages={usage.data.pages}
                  total={usage.data.total}
                  onChange={setUsagePage}
                />
              </>
            ) : (
              <EmptyState
                icon={<Activity className="h-8 w-8" />}
                title="No model calls recorded"
                description="Run an investigation to populate the usage ledger."
              />
            )}
          </Card>
        )}
      </div>
    </div>
  );
}
