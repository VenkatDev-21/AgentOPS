import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Ban, Clock, ScanLine, ShieldAlert, TerminalSquare } from 'lucide-react';
import { api } from '@/lib/api';
import { formatDateTime, formatMs, humanize, relativeTime } from '@/lib/format';
import { useAuth } from '@/app/AuthProvider';
import { DemoBadge, RepoLink } from '@/components/code';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  KeyValue,
  PageHeader,
  ProgressBar,
  Spinner,
  Stat,
  StatusBadge,
  Tag,
} from '@/components/ui';

export function CodeScanDetailPage() {
  const { scanId = '' } = useParams();
  const { can } = useAuth();
  const queryClient = useQueryClient();

  const scan = useQuery({
    queryKey: ['code-scan', scanId],
    queryFn: () => api.code.scans.get(scanId),
    enabled: Boolean(scanId),
    // Only poll while the job can still change.
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === 'queued' || status === 'running' ? 4_000 : false;
    },
  });

  const cancel = useMutation({
    mutationFn: () => api.code.scans.cancel(scanId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['code-scan', scanId] });
      void queryClient.invalidateQueries({ queryKey: ['code-scans'] });
    },
  });

  const job = scan.data;

  if (scan.isLoading) {
    return (
      <div className="py-16">
        <Spinner label="Loading scan" />
      </div>
    );
  }

  if (!job) {
    return (
      <Card>
        <EmptyState
          icon={<ShieldAlert className="h-8 w-8" />}
          title="Scan unavailable"
          description="It may have been removed, or it belongs to another organization."
          action={
            <Link to="/code/scans" className="btn-ghost">
              Back to scan history
            </Link>
          }
        />
      </Card>
    );
  }

  const active = job.status === 'queued' || job.status === 'running';
  const duration =
    job.started_at && job.finished_at
      ? formatMs(new Date(job.finished_at).getTime() - new Date(job.started_at).getTime())
      : null;

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Scan detail"
        title={`Scan ${job.id.slice(0, 8)}`}
        description={`${job.execution_mode.replace(/_/g, ' ')} on ${job.branch} — ${
          job.is_demo ? 'synthetic output replayed from fixtures.' : 'real scanner execution.'
        }`}
        actions={
          <>
            <Link to="/code/scans" className="btn-ghost">
              Scan history
            </Link>
            {active && can('engineer') ? (
              <Button variant="danger" loading={cancel.isPending} onClick={() => cancel.mutate()}>
                <Ban className="h-4 w-4" />
                Cancel scan
              </Button>
            ) : null}
          </>
        }
      />

      <ErrorNote error={scan.error} />
      <ErrorNote error={cancel.error} />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <StatusBadge status={job.status} />
        {job.is_demo ? <DemoBadge /> : null}
        <Tag>{humanize(job.execution_mode)}</Tag>
        <Tag>{job.trigger}</Tag>
        {job.requested_by ? <Tag>requested by {job.requested_by.full_name}</Tag> : null}
      </div>

      {job.blocked_reason ? (
        <div className="mb-4 rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-sm text-warning">
          Blocked: {job.blocked_reason.replace(/_/g, ' ')}. The job never ran; nothing was recorded
          as a scan result.
        </div>
      ) : null}

      {job.error ? (
        <div className="mb-4 rounded-lg border border-critical/30 bg-critical/10 px-3 py-2 text-sm text-critical">
          {job.error}
        </div>
      ) : null}

      {job.status === 'queued' ? (
        <div className="mb-4 flex items-start gap-2 rounded-lg border border-info/30 bg-info/5 px-3 py-2 text-[11.5px] text-info">
          <Clock className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            This job is waiting for a worker. Start{' '}
            <span className="mono">python -m app.worker.scan_worker</span> (or the compose{' '}
            <span className="mono">worker</span> service). The page refreshes every few seconds
            while the job is active.
          </span>
        </div>
      ) : null}

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          label="Findings created"
          value={job.findings_created}
          hint="new fingerprints from this scan"
        />
        <Stat
          label="Findings updated"
          value={job.findings_updated}
          hint="existing fingerprints re-confirmed"
        />
        <Stat label="Scanners run" value={job.executions.length} hint={`${job.attempts} attempt(s)`} />
        <Stat label="Duration" value={duration ?? '—'} hint={job.finished_at ? relativeTime(job.finished_at) : 'not finished'} />
      </div>

      {active ? (
        <div className="mb-4">
          <ProgressBar value={job.progress} />
          <p className="mt-1 text-[11px] text-muted">{job.progress}% reported by the worker</p>
        </div>
      ) : null}

      <div className="grid gap-3 lg:grid-cols-[1.3fr_1fr]">
        <Card>
          <CardHeader
            title="Scanner executions"
            subtitle="One row per scanner the worker actually invoked"
          />
          {job.executions.length === 0 ? (
            <div className="px-4 pb-4">
              <EmptyState
                icon={<TerminalSquare className="h-7 w-7" />}
                title="No executions recorded"
                description={
                  job.blocked_reason
                    ? 'The job was blocked before any scanner started.'
                    : 'The worker has not recorded an execution for this job yet.'
                }
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[520px] text-sm">
                <thead>
                  <tr className="border-y border-line text-left text-[10px] uppercase tracking-[0.1em] text-muted">
                    <th className="px-4 py-2 font-medium">Scanner</th>
                    <th className="px-4 py-2 font-medium">Status</th>
                    <th className="px-4 py-2 font-medium">Exit</th>
                    <th className="px-4 py-2 font-medium">Duration</th>
                    <th className="px-4 py-2 font-medium">Results</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {job.executions.map((execution) => (
                    <tr key={execution.id}>
                      <td className="px-4 py-2.5 text-xs font-medium text-ink">{execution.scanner}</td>
                      <td className="px-4 py-2.5">
                        <StatusBadge status={execution.status} />
                        {execution.error ? (
                          <p className="mt-0.5 text-[11px] text-critical">{execution.error}</p>
                        ) : null}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-sub">
                        {execution.exit_code ?? '—'}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-sub">
                        {execution.duration_ms !== null ? formatMs(execution.duration_ms) : '—'}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-sub">{execution.result_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        <Card>
          <CardHeader title="Job record" />
          <dl className="grid gap-3 px-4 pb-4 sm:grid-cols-2">
            <KeyValue label="Repository">
              <RepoLink repositoryId={job.repository_id} fullName={job.repository_full_name} />
            </KeyValue>
            <KeyValue label="Branch">{job.branch}</KeyValue>
            <KeyValue label="Commit">
              <span className="mono text-xs">{job.commit_sha ?? '—'}</span>
            </KeyValue>
            <KeyValue label="Trigger">{job.trigger}</KeyValue>
            <KeyValue label="Queued">{formatDateTime(job.queued_at)}</KeyValue>
            <KeyValue label="Started">{formatDateTime(job.started_at)}</KeyValue>
            <KeyValue label="Finished">{formatDateTime(job.finished_at)}</KeyValue>
            <KeyValue label="Attempts">{job.attempts}</KeyValue>
            <KeyValue label="Requested by">
              {job.requested_by ? job.requested_by.full_name : '—'}
            </KeyValue>
            <KeyValue label="Scanners requested">
              <span className="text-xs">
                {job.requested_scanners.length > 0 ? job.requested_scanners.join(', ') : 'repository defaults'}
              </span>
            </KeyValue>
          </dl>
          <div className="border-t border-line px-4 py-3">
            <Link
              to={`/code/findings?repository=${job.repository_id}`}
              className="btn-ghost !px-2 !py-1 text-xs"
            >
              <ScanLine className="h-3.5 w-3.5" />
              Findings from this repository
            </Link>
          </div>
        </Card>
      </div>
    </div>
  );
}
