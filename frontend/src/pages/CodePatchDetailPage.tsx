import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  FileDiff,
  GitPullRequest,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import { api } from '@/lib/api';
import { formatDateTime, humanize, relativeTime } from '@/lib/format';
import { useAuth } from '@/app/AuthProvider';
import {
  CapabilityStrip,
  DiffViewer,
  Location,
  RepoLink,
  ValidationChecklist,
} from '@/components/code';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  KeyValue,
  Modal,
  PageHeader,
  Select,
  Spinner,
  StatusBadge,
  Tag,
  Textarea,
} from '@/components/ui';

type Decision = 'approved' | 'rejected' | 'changes_requested';

export function CodePatchDetailPage() {
  const { patchId = '' } = useParams();
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const [decisionOpen, setDecisionOpen] = useState(false);
  const [decision, setDecision] = useState<Decision>('approved');
  const [comment, setComment] = useState('');
  const [acknowledged, setAcknowledged] = useState(false);
  const [prOpen, setPrOpen] = useState(false);
  const [prDraft, setPrDraft] = useState({ base_branch: '', title: '', body: '', head_branch_ready: false });

  const patch = useQuery({
    queryKey: ['code-patch', patchId],
    queryFn: () => api.code.patches.get(patchId),
    enabled: Boolean(patchId),
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['code-patch', patchId] });
    void queryClient.invalidateQueries({ queryKey: ['code-patches'] });
    void queryClient.invalidateQueries({ queryKey: ['code-summary'] });
  };

  const validate = useMutation({
    mutationFn: () => api.code.patches.validate(patchId),
    onSuccess: invalidate,
  });

  const decide = useMutation({
    mutationFn: () =>
      api.code.patches.decide(patchId, {
        decision,
        comment: comment.trim(),
        acknowledge_tests_not_run: acknowledged,
      }),
    onSuccess: () => {
      setDecisionOpen(false);
      setComment('');
      setAcknowledged(false);
      invalidate();
    },
  });

  const openPr = useMutation({
    mutationFn: () =>
      api.code.patches.pullRequest(patchId, {
        base_branch: prDraft.base_branch.trim() || null,
        title: prDraft.title.trim() || null,
        body: prDraft.body.trim() || null,
        head_branch_ready: prDraft.head_branch_ready,
      }),
    onSuccess: () => {
      setPrOpen(false);
      invalidate();
    },
  });

  const data = patch.data;
  const latestValidation = useMemo(() => data?.validations[0], [data]);
  const testsRan = Boolean(
    latestValidation && latestValidation.tests_status === 'passed' && latestValidation.tests_run > 0,
  );
  const approved = data?.approvals.find((approval) => approval.status === 'approved');

  if (patch.isLoading) {
    return (
      <div className="py-16">
        <Spinner label="Loading patch" />
      </div>
    );
  }

  if (!data) {
    return (
      <Card>
        <EmptyState
          icon={<ShieldAlert className="h-8 w-8" />}
          title="Proposal unavailable"
          description="It may have been removed, or it belongs to another organization."
          action={
            <Link to="/code/fixes" className="btn-ghost">
              Back to fix proposals
            </Link>
          }
        />
      </Card>
    );
  }

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Patch proposal"
        title={data.title}
        description={data.summary || 'No summary recorded for this proposal.'}
        actions={
          <>
            <Link to="/code/fixes" className="btn-ghost">
              Fix proposals
            </Link>
            {can('engineer') ? (
              <Button variant="subtle" loading={validate.isPending} onClick={() => validate.mutate()}>
                <ShieldCheck className="h-4 w-4" />
                Re-run validation
              </Button>
            ) : null}
            {can('engineer') && data.status !== 'rejected' ? (
              <Button onClick={() => setDecisionOpen(true)}>
                <CheckCircle2 className="h-4 w-4" />
                Decide
              </Button>
            ) : null}
            {can('engineer') && data.status === 'approved' ? (
              <Button
                variant="subtle"
                onClick={() => {
                  setPrDraft({
                    base_branch: data.pull_request?.base_branch ?? '',
                    title: data.title,
                    body: '',
                    head_branch_ready: false,
                  });
                  setPrOpen(true);
                }}
              >
                <GitPullRequest className="h-4 w-4" />
                Open pull request
              </Button>
            ) : null}
          </>
        }
      />

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <StatusBadge status={data.status} />
        <Tag>risk {data.risk_level}</Tag>
        <Tag>{data.generated_by}</Tag>
        {data.provider ? <Tag>{data.provider}</Tag> : null}
        <Tag>{data.branch_name}</Tag>
        {latestValidation ? (
          <Tag>validation {latestValidation.status.replace(/_/g, ' ')}</Tag>
        ) : (
          <Tag>not validated</Tag>
        )}
        {data.repository_full_name ? (
          <RepoLink repositoryId={data.repository_id} fullName={data.repository_full_name} />
        ) : null}
      </div>

      <CapabilityStrip capabilities={data.capabilities ?? undefined} />
      <ErrorNote error={validate.error} />

      <div className="grid gap-3 lg:grid-cols-[1.6fr_1fr]">
        <div className="space-y-3">
          <Card>
            <CardHeader
              title="Change set"
              subtitle={`${data.files_changed} file(s) · +${data.additions} / -${data.deletions}`}
            />
            <div className="space-y-2 px-4 pb-4">
              {data.files.length === 0 ? (
                <p className="text-xs text-muted">The diff did not declare any files.</p>
              ) : (
                data.files.map((file) => (
                  <div key={file.id} className="rounded-lg border border-line">
                    <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-1.5 text-[11px]">
                      <FileDiff className="h-3.5 w-3.5 text-muted" />
                      <Location path={file.path} line={null} />
                      <Tag>{file.change_type}</Tag>
                      <span className="text-success">+{file.additions}</span>
                      <span className="text-critical">-{file.deletions}</span>
                    </div>
                    <div className="p-2">
                      <DiffViewer diff={file.diff} />
                    </div>
                  </div>
                ))
              )}
            </div>
          </Card>

          <Card>
            <CardHeader title="Full diff" subtitle="Exactly what the proposal stores" />
            <div className="px-4 pb-4">
              <DiffViewer diff={data.diff} />
              <p className="mt-2 text-[11px] text-muted">
                AgentOps never applies this diff. An authorised engineer or CI job must push the
                branch before a pull request can be opened.
              </p>
            </div>
          </Card>

          <Card>
            <CardHeader
              title="Validation"
              subtitle="Static checks run server-side; tests only inside a configured sandbox"
              action={
                latestValidation ? <StatusBadge status={latestValidation.status} /> : undefined
              }
            />
            <div className="space-y-3 px-4 pb-4">
              {latestValidation ? (
                <>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted">
                    <span>mode {latestValidation.mode}</span>
                    <span>tests {latestValidation.tests_status}</span>
                    <span>
                      {latestValidation.tests_run} run · {latestValidation.tests_failed} failed
                    </span>
                    {latestValidation.sandbox_runner ? (
                      <span>runner {latestValidation.sandbox_runner}</span>
                    ) : (
                      <span>no sandbox runner</span>
                    )}
                    <span>{formatDateTime(latestValidation.finished_at)}</span>
                  </div>
                  <ValidationChecklist checks={latestValidation.checks} />
                  {latestValidation.output ? (
                    <pre className="mono max-h-[240px] overflow-auto rounded-lg border border-line bg-bg/60 p-3 text-[11px] text-sub">
                      {latestValidation.output}
                    </pre>
                  ) : null}
                  {latestValidation.error ? (
                    <p className="text-[11px] text-critical">{latestValidation.error}</p>
                  ) : null}
                </>
              ) : (
                <p className="text-xs text-muted">
                  No validation has run. Re-run validation to execute the static checks.
                </p>
              )}

              {data.validations.length > 1 ? (
                <div>
                  <p className="mb-1 text-[11px] uppercase tracking-[0.08em] text-muted">
                    Earlier runs
                  </p>
                  <ul className="divide-y divide-line/60">
                    {data.validations.slice(1).map((validation) => (
                      <li key={validation.id} className="flex flex-wrap items-center gap-2 py-1 text-[11px]">
                        <StatusBadge status={validation.status} />
                        <span className="text-muted">{validation.mode}</span>
                        <span className="text-muted">tests {validation.tests_status}</span>
                        <span className="ml-auto text-muted">{relativeTime(validation.finished_at)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          </Card>
        </div>

        <div className="space-y-3">
          <Card>
            <CardHeader title="Provenance" />
            <dl className="grid gap-3 px-4 pb-4 sm:grid-cols-2">
              <KeyValue label="Finding">
                <Link to={`/code/findings/${data.finding_id}`} className="text-primary hover:underline">
                  {data.finding_title || data.finding_id.slice(0, 8)}
                </Link>
              </KeyValue>
              <KeyValue label="Repository">
                <RepoLink repositoryId={data.repository_id} fullName={data.repository_full_name} />
              </KeyValue>
              <KeyValue label="Base commit">
                <span className="mono text-xs">{data.base_commit_sha ?? '—'}</span>
              </KeyValue>
              <KeyValue label="Branch">
                <span className="mono text-xs">{data.branch_name}</span>
              </KeyValue>
              <KeyValue label="Created">{formatDateTime(data.created_at)}</KeyValue>
              <KeyValue label="Generated by">{data.generated_by}</KeyValue>
            </dl>
            {data.rationale ? (
              <div className="border-t border-line px-4 py-3">
                <p className="text-[11px] uppercase tracking-[0.08em] text-muted">Rationale</p>
                <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-sub">{data.rationale}</p>
              </div>
            ) : null}
          </Card>

          <Card>
            <CardHeader title="Approvals" subtitle="Author cannot approve their own proposal" />
            {data.approvals.length === 0 ? (
              <div className="px-4 pb-4 text-xs text-muted">No decision recorded.</div>
            ) : (
              <ul className="divide-y divide-line/60">
                {data.approvals.map((approval) => (
                  <li key={approval.id} className="px-4 py-2 text-xs">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <StatusBadge status={approval.status} />
                      <span className="text-sub">
                        {approval.decided_by?.full_name ?? 'awaiting reviewer'}
                      </span>
                      {approval.acknowledged_tests_not_run ? (
                        <Tag>acknowledged tests not run</Tag>
                      ) : null}
                      <span className="ml-auto text-[11px] text-muted">
                        {relativeTime(approval.decided_at ?? approval.created_at)}
                      </span>
                    </div>
                    {approval.comment ? (
                      <p className="mt-0.5 whitespace-pre-wrap text-[11px] text-muted">{approval.comment}</p>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
            {!testsRan && data.status === 'awaiting_approval' ? (
              <p className="border-t border-line px-4 py-2 text-[11px] text-warning">
                Tests did not run for this proposal. Approving requires acknowledging that explicitly.
              </p>
            ) : null}
          </Card>

          <Card>
            <CardHeader
              title="Pull request"
              action={
                data.pull_request ? <StatusBadge status={data.pull_request.status} /> : undefined
              }
            />
            <div className="px-4 pb-4">
              {data.pull_request ? (
                <div className="space-y-2 text-xs">
                  <p className="text-sub">
                    {data.pull_request.url ? (
                      <a
                        href={data.pull_request.url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-primary hover:underline"
                      >
                        #{data.pull_request.number} · {data.pull_request.title}
                      </a>
                    ) : (
                      <span>
                        No URL — attempt #{data.pull_request.number ?? '—'} is recorded as{' '}
                        {data.pull_request.status}.
                      </span>
                    )}
                  </p>
                  <dl className="grid grid-cols-2 gap-2 text-[11px]">
                    <div>
                      <dt className="text-muted">Head</dt>
                      <dd className="mono text-sub">{data.pull_request.head_branch}</dd>
                    </div>
                    <div>
                      <dt className="text-muted">Base</dt>
                      <dd className="mono text-sub">{data.pull_request.base_branch}</dd>
                    </div>
                  </dl>
                  {data.pull_request.blocked_reason ? (
                    <p className="text-warning">
                      Blocked: {data.pull_request.blocked_reason.replace(/_/g, ' ')}
                    </p>
                  ) : null}
                  {data.pull_request.error ? (
                    <p className="text-critical">{data.pull_request.error}</p>
                  ) : null}
                </div>
              ) : (
                <p className="text-xs text-muted">
                  No pull request attempt. A proposal needs approval first, and the fix branch must
                  exist on GitHub.
                </p>
              )}
              {approved ? (
                <p className="mt-2 flex items-center gap-1 text-[11px] text-success">
                  <ShieldCheck className="h-3 w-3" />
                  Approved by {approved.decided_by?.full_name ?? 'a reviewer'}
                </p>
              ) : null}
              <ErrorNote error={openPr.error} />
            </div>
          </Card>
        </div>
      </div>

      <Modal
        open={decisionOpen}
        onClose={() => setDecisionOpen(false)}
        title="Review decision"
        description="The decision and your comment are stored with your name and cannot be edited later."
        footer={
          <>
            <Button variant="ghost" onClick={() => setDecisionOpen(false)}>
              Cancel
            </Button>
            <Button
              loading={decide.isPending}
              variant={decision === 'approved' ? 'primary' : 'danger'}
              disabled={!testsRan && decision === 'approved' && !acknowledged}
              onClick={() => decide.mutate()}
            >
              {decision === 'approved' ? 'Approve proposal' : decision === 'rejected' ? 'Reject proposal' : 'Request changes'}
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="Decision">
            <Select value={decision} onChange={(event) => setDecision(event.target.value as Decision)}>
              <option value="approved">Approve</option>
              <option value="changes_requested">Request changes</option>
              <option value="rejected">Reject</option>
            </Select>
          </Field>
          <Field label="Comment" hint="Required context for the author.">
            <Textarea value={comment} onChange={(event) => setComment(event.target.value)} maxLength={4000} />
          </Field>
          {!testsRan && decision === 'approved' ? (
            <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-warning/40 bg-warning/5 px-3 py-2 text-[11px] text-warning">
              <input
                type="checkbox"
                className="mt-0.5 h-3.5 w-3.5 accent-[var(--accent)]"
                checked={acknowledged}
                onChange={(event) => setAcknowledged(event.target.checked)}
              />
              I understand that validation ran in <span className="mono">{latestValidation?.mode ?? 'static'}</span>{' '}
              mode, tests did not execute, and I am approving the change on review alone.
            </label>
          ) : null}
          <ErrorNote error={decide.error} />
          <p className="text-[11px] text-muted">
            Approving records an approval; it does not push a branch, merge anything or deploy.
          </p>
        </div>
      </Modal>

      <Modal
        open={prOpen}
        onClose={() => setPrOpen(false)}
        title="Open pull request"
        description="AgentOps asks GitHub to open a pull request from the fix branch to the base branch."
        footer={
          <>
            <Button variant="ghost" onClick={() => setPrOpen(false)}>
              Cancel
            </Button>
            <Button loading={openPr.isPending} onClick={() => openPr.mutate()}>
              <GitPullRequest className="h-4 w-4" />
              Open pull request
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="Base branch" hint="Defaults to the repository's default branch.">
            <Input
              value={prDraft.base_branch}
              onChange={(event) => setPrDraft({ ...prDraft, base_branch: event.target.value })}
              placeholder="main"
            />
          </Field>
          <Field label="Title">
            <Input
              value={prDraft.title}
              onChange={(event) => setPrDraft({ ...prDraft, title: event.target.value })}
              maxLength={255}
            />
          </Field>
          <Field label="Body">
            <Textarea
              value={prDraft.body}
              onChange={(event) => setPrDraft({ ...prDraft, body: event.target.value })}
              maxLength={20000}
            />
          </Field>
          <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-warning/40 bg-warning/5 px-3 py-2 text-[11px] text-warning">
            <input
              type="checkbox"
              className="mt-0.5 h-3.5 w-3.5 accent-[var(--accent)]"
              checked={prDraft.head_branch_ready}
              onChange={(event) => setPrDraft({ ...prDraft, head_branch_ready: event.target.checked })}
            />
            <span>
              The branch <span className="mono">{data.branch_name}</span> has already been pushed to
              GitHub. Leave unchecked and the attempt is recorded as blocked instead of failing
              silently.
            </span>
          </label>
          {data.capabilities ? (
            <div className="rounded-lg border border-line bg-elevated/40 px-3 py-2 text-[11px] text-muted">
              {data.capabilities.pull_requests
                ? data.capabilities.pull_request_reason
                : `Pull requests are not possible: ${data.capabilities.pull_request_reason}`}
            </div>
          ) : null}
          <ErrorNote error={openPr.error} />
          <p className="text-[11px] text-muted">
            AgentOps never merges, deploys or force-pushes. A blocked record keeps the exact reason.
          </p>
        </div>
      </Modal>

      <p className="mt-3 text-[11px] text-muted">
        Record: <span className="mono text-sub">patch/{data.id}</span> · {humanize(data.status)}
      </p>
    </div>
  );
}
