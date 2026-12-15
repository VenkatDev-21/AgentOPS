import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Check,
  CircleSlash,
  Clock,
  Play,
  ShieldCheck,
  ShieldX,
  TerminalSquare,
} from 'lucide-react';
import { api } from '@/lib/api';
import { formatDateTime, humanize, relativeTime } from '@/lib/format';
import type { ApprovalDecisionResult, ApprovalListItem, RemediationPlan } from '@/lib/types';
import { useAuth } from '@/app/AuthProvider';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  KeyValue,
  Modal,
  PageHeader,
  Pagination,
  Select,
  SeverityBadge,
  Spinner,
  StatusBadge,
  Tag,
  Textarea,
} from '@/components/ui';

const STATUS_OPTIONS = ['pending', 'approved', 'rejected', 'changes_requested', 'expired'];

type Decision = 'approved' | 'rejected' | 'changes_requested';

const DECISION_LABELS: Record<Decision, string> = {
  approved: 'Approve',
  rejected: 'Reject',
  changes_requested: 'Request changes',
};

function summarise(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return '—';
  }
}

export function ApprovalsPage() {
  const [params, setParams] = useSearchParams();
  const planId = params.get('plan');
  const incidentId = params.get('incident');
  const { can } = useAuth();
  const queryClient = useQueryClient();

  const [status, setStatus] = useState('pending');
  const [page, setPage] = useState(1);
  const [target, setTarget] = useState<{ approval: ApprovalListItem; decision: Decision } | null>(null);
  const [comment, setComment] = useState('');
  const [lastResult, setLastResult] = useState<ApprovalDecisionResult | null>(null);

  const queue = useQuery({
    queryKey: ['approval-queue'],
    queryFn: api.approvals.queue,
    refetchInterval: 20_000,
  });

  const approvals = useQuery({
    queryKey: ['approvals', status, incidentId, page],
    queryFn: () =>
      api.approvals.list({
        status: status || undefined,
        incident_id: incidentId ?? undefined,
        page,
        page_size: 20,
      }),
    refetchInterval: 20_000,
  });

  const plan = useQuery({
    queryKey: ['remediation-plan', planId],
    queryFn: () => api.remediation.plan(planId as string),
    enabled: Boolean(planId),
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['approvals'] });
    void queryClient.invalidateQueries({ queryKey: ['approval-queue'] });
    void queryClient.invalidateQueries({ queryKey: ['remediation-plan'] });
    void queryClient.invalidateQueries({ queryKey: ['investigations'] });
    void queryClient.invalidateQueries({ queryKey: ['investigation'] });
    void queryClient.invalidateQueries({ queryKey: ['incident'] });
    void queryClient.invalidateQueries({ queryKey: ['incidents'] });
    void queryClient.invalidateQueries({ queryKey: ['dashboard'] });
  };

  const decide = useMutation({
    mutationFn: ({ approval, decision }: { approval: ApprovalListItem; decision: Decision }) =>
      api.approvals.decide(approval.id, decision, comment.trim() || undefined),
    onSuccess: (result) => {
      setLastResult(result);
      setTarget(null);
      setComment('');
      invalidate();
    },
  });

  const execute = useMutation({
    mutationFn: (actionId: string) => api.remediation.execute(planId as string, actionId),
    onSuccess: invalidate,
  });

  const openDecision = (approval: ApprovalListItem, decision: Decision) => {
    setLastResult(null);
    setComment('');
    setTarget({ approval, decision });
  };

  const canDecide = can('engineer');

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Human decision gate"
        title="Remediation & approval"
        description="Sensitive remediation is never executed on an agent's word. Each action pauses the workflow until a named engineer approves, rejects or asks for a different plan."
        actions={
          <>
            <span className="chip border-warning/30 bg-warning/10 text-warning">
              <Clock className="h-3 w-3" />
              {queue.data?.pending ?? 0} pending
            </span>
            {queue.data && queue.data.overdue > 0 ? (
              <span className="chip border-critical/30 bg-critical/10 text-critical">
                <AlertTriangle className="h-3 w-3" />
                {queue.data.overdue} overdue
              </span>
            ) : null}
          </>
        }
      />

      {planId ? (
        <PlanPanel
          planId={planId}
          plan={plan.data}
          loading={plan.isLoading}
          error={plan.error}
          onExecute={(actionId) => execute.mutate(actionId)}
          executing={execute.isPending ? execute.variables ?? null : null}
          executeError={execute.error}
          lastExecution={execute.data ?? null}
          onClose={() => {
            const next = new URLSearchParams(params);
            next.delete('plan');
            setParams(next, { replace: true });
          }}
        />
      ) : null}

      {incidentId ? (
        <div className="mb-4 flex flex-wrap items-center gap-2 rounded-lg border border-info/25 bg-info/5 px-3 py-2 text-xs text-info">
          Showing approvals for incident <span className="mono">{incidentId.slice(0, 8)}</span>
          <button
            type="button"
            className="ml-auto underline-offset-2 hover:underline"
            onClick={() => {
              const next = new URLSearchParams(params);
              next.delete('incident');
              setParams(next, { replace: true });
            }}
          >
            Clear filter
          </button>
        </div>
      ) : null}

      <ErrorNote error={decide.error} />
      {lastResult ? <DecisionOutcome result={lastResult} /> : null}

      <Card>
        <CardHeader
          title="Approval requests"
          subtitle={
            canDecide
              ? 'Only pending requests can be decided, and every decision is audited'
              : 'Your role can review the queue but not decide on it'
          }
          action={
            <Select
              className="!w-auto !py-1.5 text-xs"
              value={status}
              onChange={(event) => {
                setStatus(event.target.value);
                setPage(1);
                setLastResult(null);
              }}
              aria-label="Filter approvals by status"
            >
              {STATUS_OPTIONS.map((value) => (
                <option key={value} value={value}>
                  {humanize(value)}
                </option>
              ))}
              <option value="">All statuses</option>
            </Select>
          }
        />

        {approvals.isLoading ? (
          <div className="py-14">
            <Spinner label="Loading approvals" />
          </div>
        ) : approvals.data && approvals.data.items.length > 0 ? (
          <>
            <ul className="divide-y divide-line/60">
              {approvals.data.items.map((approval) => (
                <li key={approval.id} className="px-5 py-4">
                  <div className="flex flex-wrap items-center gap-2">
                    {approval.incident_reference ? (
                      <Link
                        to={`/incidents/${approval.incident_id}`}
                        className="mono text-xs text-primary hover:text-cyan"
                      >
                        {approval.incident_reference}
                      </Link>
                    ) : (
                      <span className="mono text-xs text-muted">{approval.incident_id.slice(0, 8)}</span>
                    )}
                    {approval.incident_severity ? (
                      <SeverityBadge severity={approval.incident_severity} />
                    ) : null}
                    <StatusBadge status={approval.status} />
                    {approval.is_expired && approval.status === 'pending' ? (
                      <span className="chip border-critical/30 bg-critical/10 text-critical">expired</span>
                    ) : null}
                    <Tag>needs {approval.required_role}</Tag>
                    <span className="ml-auto flex items-center gap-1 text-[11px] text-muted">
                      <Clock className="h-3 w-3" />
                      {approval.status === 'pending'
                        ? `expires ${relativeTime(approval.expires_at)}`
                        : `decided ${relativeTime(approval.decided_at)}`}
                    </span>
                  </div>

                  <div className="mt-1.5 flex flex-wrap items-baseline gap-2">
                    <p className="text-sm font-medium text-ink">
                      {approval.action_title ?? approval.plan_title ?? 'Remediation request'}
                    </p>
                    <span className="text-[11px] text-muted">
                      from {humanize(approval.requested_by_agent)}
                      {approval.action_type ? ` · ${humanize(approval.action_type)}` : ''}
                    </span>
                  </div>
                  <p className="mt-1 whitespace-pre-line text-sm leading-relaxed text-sub">
                    {approval.reason}
                  </p>

                  <div className="mt-3 grid gap-3 text-xs sm:grid-cols-2">
                    <div className="rounded-lg border border-line bg-bg/40 px-3 py-2">
                      <p className="text-[10px] uppercase tracking-[0.1em] text-muted">Expected result</p>
                      <p className="mt-0.5 text-sub">{approval.expected_result || '—'}</p>
                    </div>
                    <div className="rounded-lg border border-line bg-bg/40 px-3 py-2">
                      <p className="text-[10px] uppercase tracking-[0.1em] text-muted">Rollback</p>
                      <p className="mt-0.5 text-sub">{approval.rollback_procedure || 'No rollback recorded.'}</p>
                    </div>
                  </div>

                  {approval.risks.length > 0 ? (
                    <ul className="mt-2 flex flex-wrap gap-1.5">
                      {approval.risks.map((risk) => (
                        <li
                          key={risk}
                          className="rounded border border-warning/25 bg-warning/5 px-1.5 py-0.5 text-[11px] text-warning"
                        >
                          {risk}
                        </li>
                      ))}
                    </ul>
                  ) : null}

                  {approval.evidence_summary.length > 0 ? (
                    <details className="mt-2">
                      <summary className="cursor-pointer text-[11px] text-muted hover:text-sub">
                        {approval.evidence_summary.length} evidence item
                        {approval.evidence_summary.length === 1 ? '' : 's'} cited
                      </summary>
                      <ul className="mt-1.5 space-y-1 border-l border-line pl-3">
                        {approval.evidence_summary.map((item, index) => (
                          <li key={index} className="text-[11px] leading-relaxed text-muted">
                            {summarise(item)}
                          </li>
                        ))}
                      </ul>
                    </details>
                  ) : null}

                  {approval.decision_comment ? (
                    <p className="mt-2 rounded-md border border-line bg-elevated/50 px-2.5 py-1.5 text-[11px] text-sub">
                      Reviewer note: {approval.decision_comment}
                    </p>
                  ) : null}

                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    {canDecide && approval.status === 'pending' && !approval.is_expired ? (
                      <>
                        <Button onClick={() => openDecision(approval, 'approved')}>
                          <Check className="h-4 w-4" />
                          Approve
                        </Button>
                        <Button variant="ghost" onClick={() => openDecision(approval, 'changes_requested')}>
                          <CircleSlash className="h-4 w-4" />
                          Request changes
                        </Button>
                        <Button variant="danger" onClick={() => openDecision(approval, 'rejected')}>
                          <ShieldX className="h-4 w-4" />
                          Reject
                        </Button>
                      </>
                    ) : null}
                    {/*
                     * An expired request is still listed as pending, but the server refuses a
                     * late decision. Say so instead of rendering an empty action row, which
                     * reads like a broken page.
                     */}
                    {canDecide && approval.status === 'pending' && approval.is_expired ? (
                      <p className="text-[11px] text-warning">
                        Expired — this request can no longer be decided. Raise a new approval from a
                        fresh investigation.
                      </p>
                    ) : null}
                    <Link to={`/approvals?plan=${approval.plan_id}`} className="btn-ghost">
                      <ShieldCheck className="h-4 w-4" />
                      View plan
                    </Link>
                    <Link to={`/incidents/${approval.incident_id}`} className="btn-ghost">
                      Incident
                    </Link>
                  </div>
                </li>
              ))}
            </ul>
            <Pagination
              page={approvals.data.page}
              pages={approvals.data.pages}
              total={approvals.data.total}
              onChange={setPage}
            />
          </>
        ) : (
          <EmptyState
            icon={<ShieldCheck className="h-8 w-8" />}
            title="Nothing waiting for you"
            description="When an investigation proposes a sensitive action it pauses here until an engineer decides."
          />
        )}
      </Card>

      <Modal
        open={target !== null}
        onClose={() => setTarget(null)}
        title={target ? `${DECISION_LABELS[target.decision]} · ${target.approval.action_title ?? 'remediation'}` : ''}
        description={
          target
            ? `${target.approval.incident_reference ?? 'Incident'} — the decision is recorded in the audit trail and cannot be changed later.`
            : undefined
        }
        footer={
          <>
            <Button variant="ghost" onClick={() => setTarget(null)}>
              Cancel
            </Button>
            <Button
              variant={target?.decision === 'rejected' ? 'danger' : 'primary'}
              onClick={() => target && decide.mutate({ approval: target.approval, decision: target.decision })}
              loading={decide.isPending}
              disabled={target?.decision !== 'approved' && comment.trim().length < 3}
            >
              {target ? DECISION_LABELS[target.decision] : 'Confirm'}
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <div className="rounded-lg border border-line bg-bg/40 px-3 py-2 text-xs leading-relaxed text-sub">
            <p className="font-medium text-ink">{target?.approval.expected_result || 'No expected result recorded'}</p>
            <p className="mt-1 text-muted">Rollback: {target?.approval.rollback_procedure || 'not documented'}</p>
          </div>
          <Field
            label="Comment"
            hint={
              target?.decision === 'approved'
                ? 'Optional — why this is safe to run now.'
                : 'Required — explain what must change before this can proceed.'
            }
          >
            <Textarea
              placeholder={
                target?.decision === 'approved'
                  ? 'Traffic is already drained from the affected nodes; pool restart is safe.'
                  : 'Please add a canary step and a metric check before restarting the pool.'
              }
              value={comment}
              onChange={(event) => setComment(event.target.value)}
            />
          </Field>
          <ErrorNote error={decide.error} />
        </div>
      </Modal>
    </div>
  );
}

function DecisionOutcome({ result }: { result: ApprovalDecisionResult }) {
  return (
    <div className="mb-4 space-y-2">
      <div className="rounded-lg border border-success/30 bg-success/10 px-3 py-2 text-xs text-success">
        <p className="font-medium">{humanize(result.approval.status)} recorded.</p>
        <p className="mt-0.5 text-success/80">
          Plan is now {humanize(result.plan_status)} · {result.pending_approvals} approval
          {result.pending_approvals === 1 ? '' : 's'} still pending
          {result.run_status ? ` · investigation ${humanize(result.run_status)}` : ''}
        </p>
        {result.resumed_run_id ? (
          <Link to={`/investigations/${result.resumed_run_id}`} className="mt-1 inline-block underline">
            Open the resumed run
          </Link>
        ) : null}
      </div>
      {result.resume_error ? (
        <div className="rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
          Your decision was saved, but the workflow could not resume: {result.resume_error}. Use Resume on the
          run page.
        </div>
      ) : null}
    </div>
  );
}

function PlanPanel({
  planId,
  plan,
  loading,
  error,
  onExecute,
  executing,
  executeError,
  lastExecution,
  onClose,
}: {
  planId: string;
  plan: RemediationPlan | undefined;
  loading: boolean;
  error: unknown;
  onExecute: (actionId: string) => void;
  executing: string | null;
  executeError: unknown;
  lastExecution: { status: string; output: string; duration_ms: number | null; is_simulated: boolean } | null;
  onClose: () => void;
}) {
  const { can } = useAuth();
  return (
    <Card className="mb-4">
      <CardHeader
        title={plan ? plan.title : 'Remediation plan'}
        subtitle={plan ? `${humanize(plan.status)} · risk ${plan.risk_level} · ${plan.actions.length} actions` : planId}
        action={
          <Button variant="ghost" onClick={onClose}>
            Close
          </Button>
        }
      />
      {loading ? (
        <div className="px-5 py-6">
          <Spinner label="Loading plan" />
        </div>
      ) : error ? (
        <div className="px-5 py-4">
          <ErrorNote error={error} />
        </div>
      ) : plan ? (
        <div className="space-y-4 px-5 py-4">
          <p className="text-sm leading-relaxed text-sub">{plan.summary}</p>

          <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <KeyValue label="Status">
              <StatusBadge status={plan.status} />
            </KeyValue>
            <KeyValue label="Risk">{humanize(plan.risk_level)}</KeyValue>
            <KeyValue label="Agent">{humanize(plan.created_by_agent)}</KeyValue>
            <KeyValue label="Created">{formatDateTime(plan.created_at)}</KeyValue>
          </dl>

          <div>
            <p className="mb-2 text-[11px] font-semibold uppercase tracking-[0.1em] text-muted">Actions</p>
            <ol className="space-y-2">
              {plan.actions.map((action) => {
                const approved = plan.approvals.some(
                  (approval) => approval.action_id === action.id && approval.status === 'approved',
                );
                const runnable =
                  action.status !== 'succeeded' &&
                  action.status !== 'rejected' &&
                  (!action.requires_approval || approved);
                return (
                  <li
                    key={action.id}
                    className="rounded-lg border border-line bg-bg/40 px-3 py-2.5"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="mono text-[11px] text-muted">{action.sequence}</span>
                      <p className="text-sm font-medium text-ink">{action.title}</p>
                      <Tag>{humanize(action.action_type)}</Tag>
                      <StatusBadge status={action.status} />
                      {action.requires_approval ? (
                        <span className="chip border-warning/30 bg-warning/10 text-warning">needs approval</span>
                      ) : (
                        <span className="chip border-info/30 bg-info/10 text-info">low risk</span>
                      )}
                      <span className="ml-auto text-[11px] text-muted">
                        {action.execution_count} run{action.execution_count === 1 ? '' : 's'}
                      </span>
                    </div>
                    <p className="mt-1 text-xs leading-relaxed text-sub">{action.description}</p>
                    <p className="mt-1 text-[11px] text-muted">Expected: {action.expected_result}</p>
                    {Object.keys(action.parameters).length > 0 ? (
                      <pre className="mono mt-2 overflow-x-auto rounded border border-line bg-bg/70 p-2 text-[10px] text-muted">
                        {JSON.stringify(action.parameters, null, 2)}
                      </pre>
                    ) : null}
                    <div className="mt-2 flex items-center gap-2">
                      {can('engineer') ? (
                        <>
                          <Button
                            variant="subtle"
                            className="!px-2 !py-1 text-xs"
                            onClick={() => onExecute(action.id)}
                            loading={executing === action.id}
                            disabled={!runnable}
                            title={
                              runnable
                                ? 'Execute in the simulated environment'
                                : 'This action needs an approved human decision first'
                            }
                          >
                            <Play className="h-3.5 w-3.5" />
                            Execute
                          </Button>
                          <span className="text-[10px] text-muted">
                            Runs against the simulated environment only.
                          </span>
                        </>
                      ) : (
                        <span className="text-[10px] text-muted">
                          Execution requires an engineer or administrator role.
                        </span>
                      )}
                    </div>
                  </li>
                );
              })}
            </ol>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-line bg-bg/40 px-3 py-2">
              <p className="text-[10px] uppercase tracking-[0.1em] text-muted">Rollback steps</p>
              <ol className="mt-1 list-decimal space-y-0.5 pl-4 text-xs text-sub">
                {plan.rollback_steps.length === 0 ? <li>None recorded.</li> : null}
                {plan.rollback_steps.map((step, index) => (
                  <li key={index}>{step}</li>
                ))}
              </ol>
            </div>
            <div className="rounded-lg border border-line bg-bg/40 px-3 py-2">
              <p className="text-[10px] uppercase tracking-[0.1em] text-muted">Verification criteria</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-sub">
                {plan.verification_criteria.length === 0 ? <li>None recorded.</li> : null}
                {plan.verification_criteria.map((step, index) => (
                  <li key={index}>{step}</li>
                ))}
              </ul>
            </div>
          </div>

          {plan.runbook_references.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] text-muted">Runbooks:</span>
              {plan.runbook_references.map((reference) => (
                <Tag key={reference}>{reference}</Tag>
              ))}
            </div>
          ) : null}

          <ErrorNote error={executeError} />

          {lastExecution ? (
            <div className="rounded-lg border border-line bg-bg/60 px-3 py-2">
              <div className="flex items-center gap-2">
                <TerminalSquare className="h-3.5 w-3.5 text-primary" />
                <p className="text-xs font-medium text-ink">
                  Execution {humanize(lastExecution.status)}
                  {lastExecution.is_simulated ? ' · simulated' : ''}
                </p>
                <span className="ml-auto text-[11px] text-muted">
                  {lastExecution.duration_ms ?? 0} ms
                </span>
              </div>
              <pre className="mono mt-1.5 whitespace-pre-wrap text-[11px] leading-relaxed text-sub">
                {lastExecution.output || 'No output recorded.'}
              </pre>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
            <Link to={`/incidents/${plan.incident_id}`} className="btn-ghost">
              Incident
            </Link>
            {plan.agent_run_id ? (
              <Link to={`/investigations/${plan.agent_run_id}`} className="btn-ghost">
                Investigation run
              </Link>
            ) : null}
            <span className="ml-auto text-[11px] text-muted">
              Estimated duration{' '}
              {plan.estimated_duration_seconds
                ? `${Math.round(plan.estimated_duration_seconds / 60)} min`
                : '—'}
            </span>
          </div>
        </div>
      ) : null}
    </Card>
  );
}
