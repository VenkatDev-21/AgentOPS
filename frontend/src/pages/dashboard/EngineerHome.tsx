import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowRight,
  Clock3,
  ShieldCheck,
  Sparkles,
  Siren,
  TerminalSquare,
} from 'lucide-react';
import { api } from '@/lib/api';
import {
  formatCost,
  formatDuration,
  formatNumber,
  relativeTime,
  severityTone,
} from '@/lib/format';
import { Card, CardHeader, ErrorNote, ProgressBar, SeverityBadge, Spinner, StatusBadge } from '@/components/ui';
import { DonutChart, TrendChart } from '@/components/charts';
import { GlowChip, HeroFrame, Metric, Pipeline, Reveal, TiltCard } from '@/components/premium';
import { WindowSwitch } from './WindowSwitch';
import type { HomeBundle } from './types';

const PIPELINE = [
  { label: 'Intake', hint: 'Classify and normalise' },
  { label: 'Investigation', hint: 'Correlate log evidence' },
  { label: 'Root cause', hint: 'Rank hypotheses' },
  { label: 'Plan', hint: 'Order remediation steps' },
  { label: 'Approval', hint: 'Human gate' },
  { label: 'Verification', hint: 'Confirm recovery' },
  { label: 'Report', hint: 'Write the postmortem' },
];

export function EngineerHome({ bundle }: { bundle: HomeBundle }) {
  const { summary, trend, breakdowns, agents, active, queue, windowDays, setWindowDays } = bundle;
  const focus = active[0] ?? null;
  const pending = queue?.pending ?? summary.pending_approvals;

  const logs = useQuery({ queryKey: ['dashboard', 'logs'], queryFn: () => api.dashboard.logs(24) });
  const topErrors = logs.data?.top_error_services.slice(0, 5) ?? [];
  const errorMax = Math.max(1, ...topErrors.map((entry) => entry.count));

  return (
    <div className="space-y-4">
      <HeroFrame
        eyebrow="Security overview · Engineer"
        title={
          focus ? (
            <>
              {focus.reference} is your live line —{' '}
              <span style={{ color: 'var(--accent)' }}>{focus.service?.name ?? 'unassigned service'}</span>
            </>
          ) : (
            <>The pager is quiet. Keep it that way.</>
          )
        }
        description={
          focus
            ? focus.title
            : 'No incident is open right now. Declare one the moment a customer signal appears — the pipeline picks it up from intake onward.'
        }
        actions={
          <>
            <WindowSwitch value={windowDays} onChange={setWindowDays} />
            {focus ? (
              <Link to={`/incidents/${focus.id}`} className="btn-primary">
                <Siren className="h-4 w-4" />
                Open {focus.reference}
              </Link>
            ) : (
              <Link to="/incidents" className="btn-primary">
                <Siren className="h-4 w-4" />
                Declare incident
              </Link>
            )}
            <Link to="/approvals" className="btn-ghost">
              <ShieldCheck className="h-4 w-4" />
              Approvals{pending > 0 ? ` · ${pending}` : ''}
            </Link>
          </>
        }
        meta={
          <>
            {focus ? <GlowChip>{focus.severity} severity</GlowChip> : null}
            <span className="inline-flex items-center gap-1.5">
              <Clock3 className="h-3.5 w-3.5" />
              {focus ? `Detected ${relativeTime(focus.detected_at)}` : 'Nothing detected'}
            </span>
            <span>{formatNumber(summary.error_events_window)} error events in window</span>
          </>
        }
      />

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="Active incidents"
          value={summary.active_incidents}
          hint={`${summary.critical_active_incidents} critical · ${summary.unassigned_active_incidents} unassigned`}
          tone={summary.critical_active_incidents > 0 ? 'text-critical' : 'text-ink'}
          icon={<Siren className="h-4 w-4" />}
        />
        <Metric
          label="Awaiting my approval"
          value={pending}
          hint={`${queue?.overdue ?? 0} past their expiry`}
          tone={pending > 0 ? 'text-warning' : 'text-ink'}
          icon={<ShieldCheck className="h-4 w-4" />}
          delay={60}
        />
        <Metric
          label="Time to acknowledge"
          value={formatDuration(summary.mtta_minutes)}
          hint="Median across the window"
          icon={<Clock3 className="h-4 w-4" />}
          delay={120}
        />
        <Metric
          label="Error events"
          value={summary.error_events_window}
          hint={`of ${formatNumber(summary.log_events_window)} ingested`}
          tone={summary.error_events_window > 0 ? 'text-warning' : 'text-ink'}
          icon={<TerminalSquare className="h-4 w-4" />}
          delay={180}
        />
      </div>

      <Reveal delay={40}>
        <TiltCard max={2.5} className="card premium-border overflow-hidden">
          <CardHeader
            title="Investigation pipeline"
            subtitle="Every run passes the same seven stages, with a human gate before action"
            action={
              <Link to="/investigations" className="inline-flex items-center gap-1 text-xs text-primary hover:text-cyan">
                Runs
                <ArrowRight className="h-3 w-3" />
              </Link>
            }
          />
          <div className="px-5 py-5">
            <Pipeline steps={PIPELINE} />
          </div>
        </TiltCard>
      </Reveal>

      <div className="grid gap-4 xl:grid-cols-[1.55fr_1fr]">
        <Reveal delay={60}>
          <Card className="h-full">
            <CardHeader
              title="Active queue"
              subtitle="Priority ordered — severity first, then age"
              action={
                <Link to="/incidents?active=1" className="text-xs text-primary hover:text-cyan">
                  All incidents
                </Link>
              }
            />
            {active.length === 0 ? (
              <div className="px-5 py-12 text-center">
                <p className="text-sm font-medium text-ink">No open incidents</p>
                <p className="mt-1 text-xs text-muted">
                  Declare one from the incident queue when a signal lands.
                </p>
              </div>
            ) : (
              <ul className="divide-y divide-line/60">
                {active.slice(0, 6).map((incident) => (
                  <li key={incident.id}>
                    <Link
                      to={`/incidents/${incident.id}`}
                      className="group flex items-center gap-3 px-5 py-3 transition-colors hover:bg-elevated/50"
                    >
                      <SeverityBadge severity={incident.severity} />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium text-ink">{incident.title}</p>
                        <p className="mono mt-0.5 text-[11px] text-muted">
                          {incident.reference} · {incident.service?.name ?? 'no service'} ·{' '}
                          {relativeTime(incident.detected_at)}
                        </p>
                      </div>
                      <StatusBadge status={incident.status} />
                      <ArrowRight className="h-3.5 w-3.5 shrink-0 text-muted opacity-0 transition-opacity group-hover:opacity-100" />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </Reveal>

        <Reveal delay={120}>
          <Card className="h-full">
            <CardHeader title="Human gate" subtitle="Nothing executes without a decision" />
            <div className="px-5 py-5">
              <div className="flex items-end gap-2">
                <p className="text-[40px] font-semibold leading-none tracking-tight text-warning">
                  {pending}
                </p>
                <p className="pb-1 text-xs text-muted">pending</p>
              </div>
              <p className="mt-2 text-[11px] text-muted">
                {queue?.overdue ?? 0} request(s) have passed their expiry window.
              </p>
              <div className="mt-4">
                <ProgressBar
                  value={pending === 0 ? 100 : ((pending - (queue?.overdue ?? 0)) / pending) * 100}
                  tone={(queue?.overdue ?? 0) > 0 ? 'bg-warning' : 'bg-success'}
                />
              </div>
              <div className="mt-5 space-y-2 text-xs text-sub">
                <div className="flex items-center justify-between">
                  <span>Runs completed</span>
                  <span className="text-ink">{formatNumber(agents?.completed_runs ?? 0)}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span>Runs failed</span>
                  <span className={(agents?.failed_runs ?? 0) > 0 ? 'text-critical' : 'text-ink'}>
                    {formatNumber(agents?.failed_runs ?? 0)}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span>Token spend</span>
                  <span className="text-ink">{formatCost(agents?.estimated_cost_usd ?? 0)}</span>
                </div>
              </div>
              <Link to="/approvals" className="btn-primary mt-5 w-full">
                <ShieldCheck className="h-4 w-4" />
                Open approval queue
              </Link>
            </div>
          </Card>
        </Reveal>
      </div>

      <div className="grid gap-4 xl:grid-cols-[1.6fr_1fr]">
        <Reveal delay={60}>
          <Card className="h-full">
            <CardHeader
              title="Incident flow"
              subtitle="Opened versus resolved, last 14 days"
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

      <div className="grid gap-4 xl:grid-cols-[1.4fr_1fr]">
        <Reveal delay={60}>
          <Card className="h-full">
            <CardHeader
              title="Error hotspots"
              subtitle="Last 24 hours, derived from ingested logs"
              action={
                <Link to="/logs" className="text-xs text-primary hover:text-cyan">
                  Inspect
                </Link>
              }
            />
            <div className="px-5 py-4">
              {logs.isLoading ? (
                <Spinner />
              ) : topErrors.length === 0 ? (
                <p className="py-6 text-xs text-muted">No error-level events in the last 24 hours.</p>
              ) : (
                <div className="space-y-2.5">
                  {topErrors.map((item) => (
                    <div key={item.key} className="flex items-center gap-3">
                      <span className="w-32 shrink-0 truncate text-xs text-sub">{item.label}</span>
                      <div className="flex-1">
                        <ProgressBar value={(item.count / errorMax) * 100} tone="bg-critical" />
                      </div>
                      <span className="w-8 text-right text-xs text-muted">{item.count}</span>
                    </div>
                  ))}
                </div>
              )}
              {logs.data ? (
                <div className="mt-4 flex flex-wrap gap-1.5 border-t border-line/60 pt-3">
                  {logs.data.by_level.slice(0, 6).map((level) => (
                    <span
                      key={level.key}
                      className={`chip ${severityTone(level.key === 'error' ? 'high' : 'low')}`}
                    >
                      {level.label} {level.count}
                    </span>
                  ))}
                </div>
              ) : null}
            </div>
          </Card>
        </Reveal>

        <Reveal delay={120}>
          <Card className="h-full">
            <CardHeader title="Agent throughput" subtitle={`${windowDays}-day window`} />
            <div className="space-y-3 px-5 py-4 text-xs text-sub">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5">
                  <Sparkles className="h-3.5 w-3.5 text-muted" />
                  Runs started
                </span>
                <span className="text-ink">{formatNumber(agents?.runs ?? 0)}</span>
              </div>
              <div className="flex items-center justify-between">
                <span>Average run</span>
                <span className="text-ink">
                  {agents?.avg_run_seconds == null ? '—' : `${agents.avg_run_seconds.toFixed(1)}s`}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5">
                  <AlertTriangle className="h-3.5 w-3.5 text-muted" />
                  Failed steps
                </span>
                <span className="text-ink">
                  {formatNumber(agents?.rows.reduce((sum, row) => sum + row.failed_steps, 0) ?? 0)}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span>Tokens</span>
                <span className="text-ink">{formatNumber(agents?.total_tokens ?? 0)}</span>
              </div>
              <Link to="/investigations" className="btn-ghost mt-2 w-full">
                Open investigation center
              </Link>
            </div>
          </Card>
        </Reveal>
      </div>

      <ErrorNote error={logs.error} />
    </div>
  );
}
