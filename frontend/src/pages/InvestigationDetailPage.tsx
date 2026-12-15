import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowLeft,
  Ban,
  CheckCircle2,
  Circle,
  FileText,
  Loader2,
  Play,
  ShieldCheck,
} from 'lucide-react';
import { api } from '@/lib/api';
import { useAuth } from '@/app/AuthProvider';
import { formatCost, formatDateTime, formatMs, formatNumber, humanize, relativeTime } from '@/lib/format';
import {
  Button,
  Card,
  CardHeader,
  ErrorNote,
  KeyValue,
  PageHeader,
  Spinner,
  StatusBadge,
  Tag,
} from '@/components/ui';

const PIPELINE = [
  'intake',
  'investigation',
  'root_cause',
  'remediation_planner',
  'action',
  'verification',
  'reporting',
];

export function InvestigationDetailPage() {
  const { runId = '' } = useParams();
  const queryClient = useQueryClient();
  const { can } = useAuth();

  const run = useQuery({
    queryKey: ['investigation', runId],
    queryFn: () => api.investigations.get(runId),
    enabled: Boolean(runId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === 'running' || status === 'pending' ? 4_000 : false;
    },
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['investigation', runId] });
    void queryClient.invalidateQueries({ queryKey: ['investigations'] });
    void queryClient.invalidateQueries({ queryKey: ['approval-queue'] });
  };

  const resume = useMutation({
    mutationFn: () => api.investigations.resume(runId),
    onSuccess: invalidate,
  });
  const cancel = useMutation({
    mutationFn: () => api.investigations.cancel(runId),
    onSuccess: invalidate,
  });

  if (run.isLoading) {
    return (
      <div className="py-20">
        <Spinner label="Loading run" />
      </div>
    );
  }

  if (!run.data) {
    return (
      <div className="space-y-4">
        <Link to="/investigations" className="btn-ghost w-fit">
          <ArrowLeft className="h-4 w-4" />
          All runs
        </Link>
        <ErrorNote error={run.error ?? 'Investigation run not found.'} />
      </div>
    );
  }

  const data = run.data;
  const completed = new Set(data.steps.filter((step) => step.status === 'completed').map((step) => step.agent_name));
  const failed = new Set(data.steps.filter((step) => step.status === 'failed').map((step) => step.agent_name));
  const active = data.current_agent;

  return (
    <div className="animate-fade-up">
      <Link
        to="/investigations"
        className="mb-4 inline-flex items-center gap-1.5 text-xs text-muted transition-colors hover:text-ink"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        All runs
      </Link>

      <PageHeader
        eyebrow={`Run ${data.id.slice(0, 8)}`}
        title={`Investigation · ${data.workflow_version}`}
        description={`Started ${relativeTime(data.started_at ?? data.created_at)} · ${data.resume_count} resume${data.resume_count === 1 ? '' : 's'} · ${data.llm_provider ?? 'no provider'}`}
        actions={
          <>
            <StatusBadge status={data.status} />
            {data.status === 'waiting_approval' ? (
              <Link to={`/approvals?incident=${data.incident_id}`} className="btn-primary">
                <ShieldCheck className="h-4 w-4" />
                Review approvals
              </Link>
            ) : null}
            {data.status === 'waiting_approval' && can('engineer') ? (
              <Button variant="ghost" onClick={() => resume.mutate()} loading={resume.isPending}>
                <Play className="h-4 w-4" />
                Resume
              </Button>
            ) : null}
            {['pending', 'running', 'waiting_approval'].includes(data.status) && can('engineer') ? (
              <Button variant="danger" onClick={() => cancel.mutate()} loading={cancel.isPending}>
                <Ban className="h-4 w-4" />
                Cancel
              </Button>
            ) : null}
            <Link to={`/incidents/${data.incident_id}`} className="btn-ghost">
              Incident
            </Link>
          </>
        }
      />

      <ErrorNote error={resume.error ?? cancel.error ?? data.error_message} />

      <Card className="mb-4">
        <CardHeader title="Pipeline" subtitle="Completed steps are checkpointed and never re-run" />
        <div className="flex flex-wrap items-stretch gap-2 px-5 py-4">
          {PIPELINE.map((agent) => {
            const isDone = completed.has(agent);
            const isFailed = failed.has(agent);
            const isActive = active === agent && !isDone;
            return (
              <div
                key={agent}
                className={
                  'flex min-w-[124px] flex-1 items-center gap-2 rounded-lg border px-3 py-2 text-xs ' +
                  (isFailed
                    ? 'border-critical/40 bg-critical/10 text-critical'
                    : isDone
                      ? 'border-success/30 bg-success/10 text-success'
                      : isActive
                        ? 'border-primary/40 bg-primary/10 text-primary'
                        : 'border-line bg-elevated/40 text-muted')
                }
              >
                {isFailed ? (
                  <Ban className="h-3.5 w-3.5" />
                ) : isDone ? (
                  <CheckCircle2 className="h-3.5 w-3.5" />
                ) : isActive ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Circle className="h-3.5 w-3.5" />
                )}
                <span className="truncate">{humanize(agent)}</span>
              </div>
            );
          })}
        </div>
      </Card>

      <div className="grid gap-4 xl:grid-cols-[1.7fr_1fr]">
        <div className="space-y-4">
          <Card>
            <CardHeader title="Steps" subtitle={`${data.steps.length} agent steps recorded`} />
            <div className="divide-y divide-line/60">
              {data.steps.map((step) => (
                <details key={step.id} className="group px-5 py-3" open={step.status === 'failed'}>
                  <summary className="flex cursor-pointer list-none items-center gap-3">
                    <span className="flex h-6 w-6 items-center justify-center rounded-md bg-elevated text-[11px] font-semibold text-primary">
                      {step.sequence}
                    </span>
                    <span className="text-sm font-medium text-ink">{humanize(step.agent_name)}</span>
                    <StatusBadge status={step.status} />
                    <span className="ml-auto text-[11px] text-muted">
                      {formatMs(step.duration_ms)} · {formatNumber(step.tokens_used)} tokens
                    </span>
                  </summary>
                  <div className="mt-3 space-y-3 pl-9">
                    <p className="text-xs leading-relaxed text-sub">{step.input_summary}</p>
                    {step.tools_used.length > 0 ? (
                      <div className="flex flex-wrap gap-1.5">
                        {step.tools_used.map((tool) => (
                          <Tag key={tool}>{tool}</Tag>
                        ))}
                      </div>
                    ) : null}
                    {step.error_message ? (
                      <p className="rounded-md border border-critical/30 bg-critical/10 px-3 py-2 text-xs text-critical">
                        {step.error_message}
                      </p>
                    ) : null}
                    <div>
                      <p className="mb-1 text-[11px] uppercase tracking-[0.08em] text-muted">Output</p>
                      <pre className="mono max-h-72 overflow-auto rounded-lg border border-line bg-bg/70 p-3 text-[11px] leading-relaxed text-sub">
                        {JSON.stringify(step.output, null, 2)}
                      </pre>
                    </div>
                  </div>
                </details>
              ))}
              {data.steps.length === 0 ? (
                <p className="px-5 py-8 text-xs text-muted">No steps have executed yet.</p>
              ) : null}
            </div>
          </Card>

          <Card>
            <CardHeader title="Evidence trail" subtitle="Everything the agents cited, with provenance" />
            <ul className="divide-y divide-line/60">
              {data.evidence.map((item) => (
                <li key={item.id} className="flex items-start gap-3 px-5 py-3">
                  <span className="mono mt-0.5 text-[11px] text-muted">{item.sequence}</span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-sm font-medium text-ink">{item.title}</p>
                      <Tag>{item.kind}</Tag>
                      <Tag>{item.source_type}</Tag>
                    </div>
                    <p className="mt-1 text-xs leading-relaxed text-sub">{item.description}</p>
                  </div>
                  <span className="text-[11px] text-muted">
                    {Math.round(item.relevance * 100)}%
                  </span>
                </li>
              ))}
              {data.evidence.length === 0 ? (
                <li className="px-5 py-8 text-xs text-muted">No evidence recorded for this run.</li>
              ) : null}
            </ul>
          </Card>
        </div>

        <div className="space-y-4">
          <Card>
            <CardHeader title="Run summary" />
            <dl className="grid grid-cols-2 gap-4 px-5 py-4">
              <KeyValue label="Status">
                <StatusBadge status={data.status} />
              </KeyValue>
              <KeyValue label="Verification">{humanize(data.verification_outcome)}</KeyValue>
              <KeyValue label="Started">{formatDateTime(data.started_at)}</KeyValue>
              <KeyValue label="Completed">{formatDateTime(data.completed_at)}</KeyValue>
              <KeyValue label="Duration">{formatMs(data.duration_ms)}</KeyValue>
              <KeyValue label="Resumes">{data.resume_count}</KeyValue>
              <KeyValue label="Prompt tokens">{formatNumber(data.total_prompt_tokens)}</KeyValue>
              <KeyValue label="Completion tokens">{formatNumber(data.total_completion_tokens)}</KeyValue>
              <KeyValue label="Estimated cost">{formatCost(data.estimated_cost_usd)}</KeyValue>
              <KeyValue label="Provider">{data.llm_provider ?? '—'}</KeyValue>
            </dl>
          </Card>

          <Card>
            <CardHeader title="Outputs" subtitle="Artefacts produced by this run" />
            <div className="space-y-2 px-5 py-4">
              {data.plan_id ? (
                <Link
                  to={`/approvals?plan=${data.plan_id}`}
                  className="flex items-center justify-between rounded-lg border border-line px-3 py-2 text-sm text-sub transition-colors hover:border-primary/40 hover:text-ink"
                >
                  <span className="inline-flex items-center gap-2">
                    <ShieldCheck className="h-4 w-4 text-primary" />
                    Remediation plan
                  </span>
                  <span className="mono text-[11px] text-muted">{data.plan_id.slice(0, 8)}</span>
                </Link>
              ) : (
                <p className="text-xs text-muted">No remediation plan was produced.</p>
              )}
              {data.report_id ? (
                <Link
                  to={`/reports?report=${data.report_id}`}
                  className="flex items-center justify-between rounded-lg border border-line px-3 py-2 text-sm text-sub transition-colors hover:border-primary/40 hover:text-ink"
                >
                  <span className="inline-flex items-center gap-2">
                    <FileText className="h-4 w-4 text-primary" />
                    Post-incident report
                  </span>
                  <span className="mono text-[11px] text-muted">{data.report_id.slice(0, 8)}</span>
                </Link>
              ) : (
                <p className="text-xs text-muted">No report has been generated yet.</p>
              )}
            </div>
          </Card>

          <Card>
            <CardHeader title="Scope" subtitle="What the agents were asked to consider" />
            <pre className="mono max-h-64 overflow-auto px-5 py-4 text-[11px] leading-relaxed text-sub">
              {JSON.stringify(data.scope, null, 2)}
            </pre>
          </Card>
        </div>
      </div>
    </div>
  );
}
