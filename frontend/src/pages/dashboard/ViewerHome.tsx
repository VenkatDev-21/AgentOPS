import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ArrowUpRight, BookLock, FileText, Gauge, Server, Timer } from 'lucide-react';
import { api } from '@/lib/api';
import { formatDuration, formatNumber, relativeTime } from '@/lib/format';
import { Card, CardHeader, ErrorNote, ProgressBar, Spinner, StatusBadge } from '@/components/ui';
import { DonutChart, TrendChart } from '@/components/charts';
import { GlowChip, HeroFrame, Metric, Reveal } from '@/components/premium';
import { WindowSwitch } from './WindowSwitch';
import type { HomeBundle } from './types';

export function ViewerHome({ bundle }: { bundle: HomeBundle }) {
  const { summary, trend, breakdowns, windowDays, setWindowDays } = bundle;
  const healthTotal = Object.values(summary.service_health).reduce((sum, value) => sum + value, 0);

  const reports = useQuery({
    queryKey: ['reports', 'recent'],
    queryFn: () => api.reports.list({ page_size: 5 }),
  });

  return (
    <div className="space-y-4">
      <HeroFrame
        eyebrow="Security overview · Viewer"
        title="Service health, without the controls."
        description="A calm, read-only briefing on how the estate is behaving: what broke, how fast it was resolved, and what the agents concluded. Nothing on this screen can change production."
        actions={
          <>
            <WindowSwitch value={windowDays} onChange={setWindowDays} />
            <Link to="/reports" className="btn-primary">
              <FileText className="h-4 w-4" />
              Read the reports
            </Link>
            <Link to="/incidents" className="btn-ghost">
              Browse incidents
            </Link>
          </>
        }
        meta={
          <>
            <GlowChip>
              <BookLock className="h-3 w-3" />
              Read-only access
            </GlowChip>
            <span>{formatNumber(summary.services_total)} services monitored</span>
            <span>Updated {relativeTime(summary.generated_at)}</span>
          </>
        }
      />

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="Mean time to resolve"
          value={formatDuration(summary.mttr_minutes)}
          hint={`Acknowledged in ${formatDuration(summary.mtta_minutes)}`}
          icon={<Timer className="h-4 w-4" />}
        />
        <Metric
          label="Resolved"
          value={summary.incidents_resolved}
          hint={`of ${formatNumber(summary.incidents_created)} opened`}
          icon={<Gauge className="h-4 w-4" />}
          delay={60}
        />
        <Metric
          label="Services impacted"
          value={summary.services_impacted}
          hint={`${formatNumber(summary.services_total)} in the registry`}
          tone={summary.services_impacted > 0 ? 'text-warning' : 'text-ink'}
          icon={<Server className="h-4 w-4" />}
          delay={120}
        />
        <Metric
          label="Published reports"
          value={reports.isLoading ? '—' : (reports.data?.total ?? 0)}
          hint="Post-incident write-ups"
          icon={<FileText className="h-4 w-4" />}
          delay={180}
        />
      </div>

      <div className="grid gap-4 xl:grid-cols-[1.6fr_1fr]">
        <Reveal delay={40}>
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

        <Reveal delay={100}>
          <Card className="h-full">
            <CardHeader
              title="Service health"
              subtitle="Registry status"
              action={
                <Link to="/service-map" className="text-xs text-primary hover:text-cyan">
                  Map
                </Link>
              }
            />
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
            </div>
          </Card>
        </Reveal>
      </div>

      <div className="grid gap-4 xl:grid-cols-[1fr_1.6fr]">
        <Reveal delay={60}>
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

        <Reveal delay={120}>
          <Card className="h-full">
            <CardHeader
              title="Latest reports"
              subtitle="Written by the reporting agent"
              action={
                <Link
                  to="/reports"
                  className="inline-flex items-center gap-1 text-xs text-primary hover:text-cyan"
                >
                  All reports
                  <ArrowUpRight className="h-3 w-3" />
                </Link>
              }
            />
            {reports.data ? (
              reports.data.items.length === 0 ? (
                <p className="px-5 py-10 text-xs text-muted">
                  No reports published yet. They appear after an investigation completes.
                </p>
              ) : (
                <ul className="divide-y divide-line/60">
                  {reports.data.items.map((report) => (
                    <li key={report.id}>
                      <Link
                        to={`/reports?report=${report.id}`}
                        className="group flex items-center gap-3 px-5 py-3 transition-colors hover:bg-elevated/50"
                      >
                        <span className="rounded-lg border border-line/60 bg-bg/40 p-1.5 text-muted">
                          <FileText className="h-3.5 w-3.5" />
                        </span>
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-sm font-medium text-ink">{report.title}</p>
                          <p className="mono mt-0.5 text-[11px] text-muted">
                            {report.report_type.replace(/_/g, ' ')} · v{report.version} ·{' '}
                            {relativeTime(report.created_at)}
                          </p>
                        </div>
                        <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-muted opacity-0 transition-opacity group-hover:opacity-100" />
                      </Link>
                    </li>
                  ))}
                </ul>
              )
            ) : (
              <div className="py-10">
                <Spinner />
              </div>
            )}
          </Card>
        </Reveal>
      </div>

      <Reveal delay={80}>
        <div
          className="premium-border flex flex-col items-start gap-3 rounded-2xl border border-line/70 px-5 py-4 sm:flex-row sm:items-center"
          style={{ background: 'var(--accent-soft)' }}
        >
          <span
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border"
            style={{ borderColor: 'var(--accent-glow)', color: 'var(--accent)' }}
          >
            <BookLock className="h-4 w-4" />
          </span>
          <div className="min-w-0">
            <p className="text-sm font-medium text-ink">You are in the read-only signal room.</p>
            <p className="mt-0.5 text-xs text-sub">
              Declaring incidents, running investigations and approving remediation are reserved
              for engineers and administrators. If something needs action, hand the reference to
              the on-call engineer.
            </p>
          </div>
        </div>
      </Reveal>

      <ErrorNote error={reports.error} />
    </div>
  );
}
