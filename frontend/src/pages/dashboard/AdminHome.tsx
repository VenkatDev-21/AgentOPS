import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Activity,
  ArrowUpRight,
  ScrollText,
  ShieldCheck,
  Sparkles,
  Timer,
  Users,
} from 'lucide-react';
import { api } from '@/lib/api';
import {
  formatCost,
  formatDuration,
  formatMs,
  formatNumber,
  humanize,
  relativeTime,
} from '@/lib/format';
import { Card, CardHeader, ErrorNote, ProgressBar, SeverityBadge, Spinner, StatusBadge } from '@/components/ui';
import { DonutChart, TrendChart } from '@/components/charts';
import { GlowChip, HeroFrame, Metric, Reveal } from '@/components/premium';
import { WindowSwitch } from './WindowSwitch';
import type { HomeBundle } from './types';

export function AdminHome({ bundle }: { bundle: HomeBundle }) {
  const { summary, trend, breakdowns, agents, queue, active, windowDays, setWindowDays } = bundle;

  const team = useQuery({
    queryKey: ['users', 'all'],
    queryFn: () => api.users.list({ page_size: 100 }),
  });
  const audit = useQuery({ queryKey: ['audit', 'summary'], queryFn: api.audit.summary });
  const auditFeed = useQuery({
    queryKey: ['audit', 'feed'],
    queryFn: () => api.audit.events({ page_size: 6 }),
  });

  const accounts = team.data?.items ?? [];
  const activeAccounts = accounts.filter((account) => account.is_active).length;
  const admins = accounts.filter((account) => account.roles.includes('admin')).length;
  const engineers = accounts.filter((account) => account.roles.includes('engineer')).length;
  const viewers = accounts.filter((account) => account.roles.includes('viewer')).length;
  const healthTotal = Object.values(summary.service_health).reduce((sum, value) => sum + value, 0);

  return (
    <div className="space-y-4">
      <HeroFrame
        eyebrow="Security overview · Admin"
        title="The whole operation, from access to uptime."
        description="You own the guardrails: who is in the building, what the agents are allowed to touch, and which incidents slipped past their service window. Every number below is live from the database."
        actions={
          <>
            <WindowSwitch value={windowDays} onChange={setWindowDays} />
            <Link to="/approvals" className="btn-primary">
              <ShieldCheck className="h-4 w-4" />
              Review approvals
              {summary.pending_approvals > 0 ? (
                <span className="rounded-full bg-bg/25 px-1.5 text-[10px] font-semibold">
                  {summary.pending_approvals}
                </span>
              ) : null}
            </Link>
            <Link to="/audit" className="btn-ghost">
              <ScrollText className="h-4 w-4" />
              Audit center
            </Link>
          </>
        }
        meta={
          <>
            <GlowChip>
              <Users className="h-3 w-3" />
              {activeAccounts} active accounts
            </GlowChip>
            <span>{formatNumber(audit.data?.total_events ?? 0)} audit events recorded</span>
            <span>Agent success {summary.agent_success_rate === null ? '—' : `${Math.round(summary.agent_success_rate * 100)}%`}</span>
          </>
        }
      />

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="Active incidents"
          value={summary.active_incidents}
          hint={`${summary.critical_active_incidents} critical · ${summary.unassigned_active_incidents} unassigned`}
          tone={summary.critical_active_incidents > 0 ? 'text-critical' : 'text-ink'}
          icon={<Activity className="h-4 w-4" />}
          delay={0}
        />
        <Metric
          label="Pending approvals"
          value={queue?.pending ?? summary.pending_approvals}
          hint={`${queue?.overdue ?? 0} past their expiry`}
          tone={(queue?.pending ?? summary.pending_approvals) > 0 ? 'text-warning' : 'text-ink'}
          icon={<ShieldCheck className="h-4 w-4" />}
          delay={60}
        />
        <Metric
          label="People on the platform"
          value={team.isLoading ? '—' : accounts.length}
          hint={
            team.isLoading
              ? 'Loading team roster'
              : `${admins} admin · ${engineers} engineer · ${viewers} viewer`
          }
          icon={<Users className="h-4 w-4" />}
          delay={120}
        />
        <Metric
          label="Model spend"
          value={formatCost(summary.estimated_cost_window)}
          hint={`${formatNumber(summary.agent_runs_window)} runs · ${formatNumber(summary.tokens_used_window)} tokens`}
          icon={<Sparkles className="h-4 w-4" />}
          delay={180}
        />
      </div>

      <div className="grid gap-4 xl:grid-cols-[1.6fr_1fr]">
        <Reveal delay={40}>
          <Card className="h-full">
            <CardHeader
              title="Incident flow"
              subtitle={`Opened versus resolved · ${windowDays} days`}
              action={
                <Link to="/reports" className="text-xs text-primary hover:text-cyan">
                  Reports
                </Link>
              }
            />
            <div className="px-3 py-4">
              {trend ? (
                <TrendChart points={trend.points} />
              ) : (
                <div className="py-14">
                  <Spinner />
                </div>
              )}
            </div>
          </Card>
        </Reveal>

        <Reveal delay={100}>
          <Card className="h-full">
            <CardHeader
              title="Governance posture"
              subtitle="Access, audit and the human gate"
              action={
                <Link to="/users" className="inline-flex items-center gap-1 text-xs text-primary hover:text-cyan">
                  People
                  <ArrowUpRight className="h-3 w-3" />
                </Link>
              }
            />
            <div className="space-y-4 px-5 py-4">
              <PostureRow
                label="Active accounts"
                value={`${activeAccounts} / ${accounts.length}`}
                bar={accounts.length === 0 ? 0 : (activeAccounts / accounts.length) * 100}
                tone="bg-success"
              />
              <PostureRow
                label="Administrators"
                value={`${admins}`}
                bar={accounts.length === 0 ? 0 : (admins / accounts.length) * 100}
                tone="bg-primary"
              />
              <PostureRow
                label="Approvals awaiting a human"
                value={`${queue?.pending ?? summary.pending_approvals} pending`}
                bar={
                  (queue?.pending ?? summary.pending_approvals) === 0
                    ? 100
                    : Math.max(
                        8,
                        ((queue?.pending ?? 0) - (queue?.overdue ?? 0)) /
                          Math.max(1, queue?.pending ?? 1) *
                          100,
                      )
                }
                tone={(queue?.overdue ?? 0) > 0 ? 'bg-warning' : 'bg-info'}
              />
              <div className="flex items-center justify-between border-t border-line/60 pt-3 text-[11px] text-muted">
                <span>Audit events</span>
                <span className="font-medium text-sub">{formatNumber(audit.data?.total_events ?? 0)}</span>
              </div>
            </div>
          </Card>
        </Reveal>
      </div>

      <div className="grid gap-4 xl:grid-cols-[1.6fr_1fr]">
        <Reveal delay={60}>
          <Card className="h-full">
            <CardHeader
              title="Agent performance"
              subtitle={`Seven-agent pipeline · ${windowDays}-day window`}
              action={
                <Link to="/investigations" className="text-xs text-primary hover:text-cyan">
                  View runs
                </Link>
              }
            />
            {agents ? (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Agent</th>
                      <th className="text-right">Steps</th>
                      <th className="text-right">Avg</th>
                      <th className="text-right">Tokens</th>
                      <th className="text-right">Failures</th>
                    </tr>
                  </thead>
                  <tbody>
                    {agents.rows.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="py-10 text-center text-xs text-muted">
                          No agent activity yet.
                        </td>
                      </tr>
                    ) : (
                      agents.rows.map((row) => (
                        <tr key={row.agent_name}>
                          <td className="font-medium text-ink">{humanize(row.agent_name)}</td>
                          <td className="text-right">{formatNumber(row.steps)}</td>
                          <td className="text-right">{formatMs(row.avg_duration_ms)}</td>
                          <td className="text-right">{formatNumber(row.total_tokens)}</td>
                          <td
                            className={
                              row.failed_steps > 0 ? 'text-right text-critical' : 'text-right'
                            }
                          >
                            {formatNumber(row.failed_steps)}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="py-10">
                <Spinner />
              </div>
            )}
          </Card>
        </Reveal>

        <Reveal delay={120}>
          <Card className="h-full">
            <CardHeader title="Severity mix" subtitle={`Opened in ${windowDays} days`} />
            <div className="px-3 pb-3 pt-2">
              {breakdowns ? (
                <DonutChart items={breakdowns.severity} />
              ) : (
                <div className="py-14">
                  <Spinner />
                </div>
              )}
            </div>
          </Card>
        </Reveal>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Reveal delay={40}>
          <Card className="h-full">
            <CardHeader title="Service posture" subtitle="Registry health" />
            <div className="space-y-3 px-5 py-4">
              {healthTotal === 0 ? (
                <p className="text-xs text-muted">No services registered yet.</p>
              ) : (
                Object.entries(summary.service_health).map(([status, count]) => (
                  <div key={status}>
                    <div className="mb-1 flex items-center justify-between text-xs">
                      <StatusBadge status={status} />
                      <span className="text-muted">
                        {count} / {healthTotal}
                      </span>
                    </div>
                    <ProgressBar
                      value={(count / healthTotal) * 100}
                      tone={
                        status === 'operational'
                          ? 'bg-success'
                          : status === 'degraded'
                            ? 'bg-warning'
                            : status === 'down'
                              ? 'bg-critical'
                              : 'bg-muted'
                      }
                    />
                  </div>
                ))
              )}
              <div className="flex items-center justify-between border-t border-line/60 pt-3 text-[11px] text-muted">
                <span className="inline-flex items-center gap-1.5">
                  <Timer className="h-3.5 w-3.5" />
                  MTTR {formatDuration(summary.mttr_minutes)}
                </span>
                <Link to="/service-map" className="text-primary hover:text-cyan">
                  Open map
                </Link>
              </div>
            </div>
          </Card>
        </Reveal>

        <Reveal delay={100}>
          <Card className="h-full">
            <CardHeader title="Active incidents" subtitle="Highest priority first" />
            {active.length === 0 ? (
              <p className="px-5 py-8 text-xs text-muted">Nothing is on fire right now.</p>
            ) : (
              <ul className="divide-y divide-line/60">
                {active.slice(0, 5).map((incident) => (
                  <li key={incident.id}>
                    <Link
                      to={`/incidents/${incident.id}`}
                      className="flex items-center gap-2.5 px-5 py-2.5 transition-colors hover:bg-elevated/50"
                    >
                      <SeverityBadge severity={incident.severity} />
                      <span className="mono truncate text-[11px] text-sub">{incident.reference}</span>
                      <span className="ml-auto shrink-0 text-[10px] text-muted">
                        {relativeTime(incident.detected_at)}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </Reveal>

        <Reveal delay={160}>
          <Card className="h-full">
            <CardHeader
              title="Audit trail"
              subtitle="Latest recorded actions"
              action={
                <Link to="/audit" className="text-xs text-primary hover:text-cyan">
                  All
                </Link>
              }
            />
            {auditFeed.data ? (
              <ul className="divide-y divide-line/60">
                {auditFeed.data.items.length === 0 ? (
                  <li className="px-5 py-8 text-xs text-muted">No audit events yet.</li>
                ) : (
                  auditFeed.data.items.map((event) => (
                    <li key={event.id} className="px-5 py-2.5">
                      <p className="truncate text-xs text-sub">{event.description}</p>
                      <p className="mt-0.5 text-[10px] text-muted">
                        {event.actor_label} · {relativeTime(event.created_at)}
                      </p>
                    </li>
                  ))
                )}
              </ul>
            ) : (
              <div className="py-10">
                <Spinner />
              </div>
            )}
          </Card>
        </Reveal>
      </div>

      <ErrorNote error={team.error ?? audit.error} />
    </div>
  );
}

function PostureRow({
  label,
  value,
  bar,
  tone,
}: {
  label: string;
  value: string;
  bar: number;
  tone: string;
}) {
  return (
    <div>
      <div className="mb-1 flex items-center justify-between text-xs">
        <span className="text-sub">{label}</span>
        <span className="text-muted">{value}</span>
      </div>
      <ProgressBar value={Math.min(100, bar)} tone={tone} />
    </div>
  );
}
