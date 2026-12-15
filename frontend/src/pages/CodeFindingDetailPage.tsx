import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Bot,
  FileDiff,
  MessageSquare,
  ShieldAlert,
  Sparkles,
  UserPlus,
} from 'lucide-react';
import { api } from '@/lib/api';
import type { CodeInvestigation } from '@/lib/codeTypes';
import { formatDateTime, humanize, relativeTime } from '@/lib/format';
import { useAuth } from '@/app/AuthProvider';
import {
  CapabilityStrip,
  DemoBadge,
  DiffViewer,
  KindTag,
  Location,
  RepoLink,
} from '@/components/code';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  Modal,
  PageHeader,
  Select,
  SeverityBadge,
  Spinner,
  StatusBadge,
  Tag,
  Textarea,
} from '@/components/ui';

const STATUSES = ['open', 'triaged', 'in_progress', 'fixed', 'false_positive', 'wont_fix', 'duplicate'];
const SEVERITIES = ['critical', 'high', 'medium', 'low', 'info'];

export function CodeFindingDetailPage() {
  const { findingId = '' } = useParams();
  const navigate = useNavigate();
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const [comment, setComment] = useState('');
  const [decision, setDecision] = useState({ status: '', severity: '', note: '' });
  const [patchOpen, setPatchOpen] = useState(false);
  const [patchDraft, setPatchDraft] = useState({
    title: '',
    summary: '',
    rationale: '',
    diff: '',
    risk_level: 'medium',
  });
  const [investigateFocus, setInvestigateFocus] = useState('');

  const finding = useQuery({
    queryKey: ['code-finding', findingId],
    queryFn: () => api.code.findings.get(findingId),
    enabled: Boolean(findingId),
  });

  const capabilities = useQuery({ queryKey: ['code-capabilities'], queryFn: api.code.capabilities });
  const assignable = useQuery({
    queryKey: ['users-assignable'],
    queryFn: api.users.assignable,
    enabled: can('engineer'),
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['code-finding', findingId] });
    void queryClient.invalidateQueries({ queryKey: ['code-findings'] });
    void queryClient.invalidateQueries({ queryKey: ['code-summary'] });
  };

  const update = useMutation({
    mutationFn: () =>
      api.code.findings.update(findingId, {
        status: decision.status || undefined,
        severity: decision.severity || undefined,
        note: decision.note.trim() || undefined,
      }),
    onSuccess: () => {
      setDecision({ status: '', severity: '', note: '' });
      invalidate();
    },
  });

  const assign = useMutation({
    mutationFn: (assignedToId: string | null) =>
      api.code.findings.update(findingId, { assigned_to_id: assignedToId }),
    onSuccess: invalidate,
  });

  const addComment = useMutation({
    mutationFn: () => api.code.findings.comment(findingId, comment.trim()),
    onSuccess: () => {
      setComment('');
      invalidate();
    },
  });

  const investigate = useMutation({
    mutationFn: () => api.code.findings.investigate(findingId, investigateFocus.trim() || undefined),
    onSuccess: () => {
      setInvestigateFocus('');
      invalidate();
    },
  });

  const createPatch = useMutation({
    mutationFn: () =>
      api.code.findings.createPatch(findingId, {
        title: patchDraft.title.trim(),
        summary: patchDraft.summary.trim(),
        rationale: patchDraft.rationale.trim(),
        diff: patchDraft.diff,
        risk_level: patchDraft.risk_level,
        generated_by: 'human',
      }),
    onSuccess: (patch) => {
      setPatchOpen(false);
      setPatchDraft({ title: '', summary: '', rationale: '', diff: '', risk_level: 'medium' });
      invalidate();
      navigate(`/code/patches/${patch.id}`);
    },
  });

  const data = finding.data;

  if (finding.isLoading) {
    return (
      <div className="py-16">
        <Spinner label="Loading finding" />
      </div>
    );
  }

  if (!data) {
    return (
      <Card>
        <EmptyState
          icon={<ShieldAlert className="h-8 w-8" />}
          title="Finding unavailable"
          description="It may have been removed, or it belongs to another organization."
          action={
            <Link to="/code/findings" className="btn-ghost">
              Back to findings
            </Link>
          }
        />
      </Card>
    );
  }

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Finding"
        title={data.title}
        description={data.description || 'No description was recorded by the scanner.'}
        actions={
          <>
            <Link to="/code/findings" className="btn-ghost">
              Findings explorer
            </Link>
            {can('engineer') ? (
              <>
                <Button variant="subtle" loading={investigate.isPending} onClick={() => investigate.mutate()}>
                  <Sparkles className="h-4 w-4" />
                  Investigate
                </Button>
                <Button onClick={() => setPatchOpen(true)}>
                  <FileDiff className="h-4 w-4" />
                  Propose patch
                </Button>
              </>
            ) : null}
          </>
        }
      />

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <SeverityBadge severity={data.severity} />
        <StatusBadge status={data.status} />
        <KindTag kind={data.kind} />
        <Tag>{data.scanner}</Tag>
        <Tag>{data.category}</Tag>
        {data.is_demo ? <DemoBadge /> : null}
        <Location path={data.file_path} line={data.start_line} />
        <span className="text-[11px] text-muted">· {data.branch}</span>
        {data.assigned_to ? (
          <Tag>assigned to {data.assigned_to.full_name}</Tag>
        ) : (
          <span className="text-[11px] text-muted">unassigned</span>
        )}
      </div>

      <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted">
        <span className="mono">{data.rule_id}</span>
        <span>confidence {Math.round(data.confidence * 100)}%</span>
        <span>first seen {relativeTime(data.first_seen_at)}</span>
        <span>last seen {relativeTime(data.last_seen_at)}</span>
        <span>{data.occurrence_count} occurrence(s)</span>
        {data.repository ? (
          <RepoLink repositoryId={data.repository.id} fullName={data.repository.full_name} />
        ) : null}
      </div>

      <CapabilityStrip capabilities={capabilities.data} />

      <div className="grid gap-3 lg:grid-cols-[1.55fr_1fr]">
        <div className="space-y-3">
          <Card>
            <CardHeader title="Code location" subtitle={data.file_path} />
            <div className="px-4 pb-4">
              {data.snippet ? (
                <pre className="mono max-h-[320px] overflow-auto rounded-lg border border-line bg-bg/60 p-3 text-[11.5px] leading-[1.55] text-sub">
                  {data.snippet}
                </pre>
              ) : (
                <p className="text-xs text-muted">The scanner did not capture a snippet.</p>
              )}
              {data.remediation_hint ? (
                <div className="mt-3 rounded-lg border border-success/25 bg-success/5 px-3 py-2">
                  <p className="text-[11px] font-medium uppercase tracking-[0.08em] text-success">
                    Remediation guidance
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-sub">{data.remediation_hint}</p>
                </div>
              ) : null}
              {Object.keys(data.evidence).length > 0 ? (
                <div className="mt-3">
                  <p className="mb-1 text-[11px] uppercase tracking-[0.08em] text-muted">Evidence</p>
                  <pre className="mono overflow-x-auto rounded-lg border border-line bg-bg/60 p-3 text-[11px] text-sub">
                    {JSON.stringify(data.evidence, null, 2)}
                  </pre>
                </div>
              ) : null}
            </div>
          </Card>

          <Card>
            <CardHeader
              title="Occurrences"
              subtitle="Each scan that re-detected the same fingerprint"
              action={<Tag>{data.occurrences.length}</Tag>}
            />
            {data.occurrences.length === 0 ? (
              <div className="px-4 pb-4 text-xs text-muted">No occurrence records.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] text-sm">
                  <thead>
                    <tr className="border-y border-line text-left text-[10px] uppercase tracking-[0.1em] text-muted">
                      <th className="px-4 py-2 font-medium">Detected</th>
                      <th className="px-4 py-2 font-medium">Location</th>
                      <th className="px-4 py-2 font-medium">Branch / commit</th>
                      <th className="px-4 py-2 font-medium">Source</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line/60">
                    {data.occurrences.map((occurrence) => (
                      <tr key={occurrence.id}>
                        <td className="px-4 py-2 text-xs text-sub">
                          {formatDateTime(occurrence.detected_at)}
                        </td>
                        <td className="px-4 py-2">
                          <Location path={occurrence.file_path} line={occurrence.start_line} />
                        </td>
                        <td className="px-4 py-2 text-[11px] text-sub">
                          {occurrence.branch}
                          <span className="mono ml-1 text-muted">
                            {occurrence.commit_sha ? occurrence.commit_sha.slice(0, 8) : '—'}
                          </span>
                        </td>
                        <td className="px-4 py-2 text-[11px] text-muted">
                          {occurrence.scan_job_id ? (
                            <Link
                              to={`/code/scans/${occurrence.scan_job_id}`}
                              className="text-primary hover:underline"
                            >
                              scan {occurrence.scan_job_id.slice(0, 8)}
                            </Link>
                          ) : (
                            'manual'
                          )}
                          {occurrence.is_demo ? <DemoBadge /> : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card>
            <CardHeader title="Timeline" subtitle="Lifecycle events recorded by the server" />
            {data.events.length === 0 ? (
              <div className="px-4 pb-4 text-xs text-muted">No events.</div>
            ) : (
              <ul className="divide-y divide-line/60">
                {data.events.map((event) => (
                  <li key={event.id} className="px-4 py-2">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <Tag>{event.event_type.replace(/_/g, ' ')}</Tag>
                      <span className="text-sub">{event.message}</span>
                      <span className="ml-auto text-[11px] text-muted">
                        {event.actor ? `${event.actor.full_name} · ` : ''}
                        {relativeTime(event.created_at)}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <CardHeader title="Comments" subtitle="Visible to everyone in the organization" />
            <div className="space-y-1 px-4">
              {data.comments.length === 0 ? (
                <p className="py-2 text-xs text-muted">No comments yet.</p>
              ) : (
                data.comments.map((entry) => (
                  <div key={entry.id} className="border-b border-line/60 py-2 last:border-0">
                    <p className="text-[11px] text-muted">
                      {entry.author?.full_name ?? 'Unknown'} · {relativeTime(entry.created_at)}
                    </p>
                    <p className="mt-0.5 whitespace-pre-wrap text-xs text-sub">{entry.body}</p>
                  </div>
                ))
              )}
            </div>
            {can('engineer') ? (
              <div className="px-4 pb-4 pt-3">
                <Textarea
                  value={comment}
                  onChange={(event) => setComment(event.target.value)}
                  placeholder="Add context, a link to the fix, or why this is a false positive…"
                  maxLength={4000}
                />
                <div className="mt-2 flex justify-end">
                  <Button
                    className="!px-2 !py-1 text-xs"
                    disabled={!comment.trim()}
                    loading={addComment.isPending}
                    onClick={() => addComment.mutate()}
                  >
                    <MessageSquare className="h-3.5 w-3.5" />
                    Comment
                  </Button>
                </div>
                <ErrorNote error={addComment.error} />
              </div>
            ) : null}
          </Card>
        </div>

        <div className="space-y-3">
          <Card>
            <CardHeader title="Triage" subtitle="The server enforces the lifecycle graph" />
            <div className="space-y-2 px-4 pb-4">
              <Field label="Status">
                <Select
                  value={decision.status}
                  onChange={(event) => setDecision({ ...decision, status: event.target.value })}
                  disabled={!can('engineer')}
                >
                  <option value="">Keep {humanize(data.status)}</option>
                  {STATUSES.filter((value) => value !== data.status).map((value) => (
                    <option key={value} value={value}>
                      {humanize(value)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Severity" hint="Only change this when the scanner's rating is demonstrably wrong.">
                <Select
                  value={decision.severity}
                  onChange={(event) => setDecision({ ...decision, severity: event.target.value })}
                  disabled={!can('engineer')}
                >
                  <option value="">Keep {data.severity}</option>
                  {SEVERITIES.filter((value) => value !== data.severity).map((value) => (
                    <option key={value} value={value}>
                      {humanize(value)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Note" hint="Recorded on the timeline with your name.">
                <Textarea
                  value={decision.note}
                  onChange={(event) => setDecision({ ...decision, note: event.target.value })}
                  maxLength={2000}
                  className="!min-h-[64px]"
                  disabled={!can('engineer')}
                />
              </Field>
              <ErrorNote error={update.error} />
              <Button
                className="w-full"
                loading={update.isPending}
                disabled={!can('engineer') || (!decision.status && !decision.severity && !decision.note.trim())}
                onClick={() => update.mutate()}
              >
                Save triage
              </Button>
              <p className="text-[11px] leading-snug text-muted">
                Invalid transitions return HTTP 409 with the allowed targets — for example a closed
                finding cannot jump straight to <span className="mono">in_progress</span>.
              </p>
            </div>
          </Card>

          <Card>
            <CardHeader title="Assignment" />
            <div className="px-4 pb-4">
              <Field label="Owner">
                <Select
                  value={data.assigned_to?.id ?? ''}
                  disabled={!can('engineer') || assign.isPending}
                  onChange={(event) => assign.mutate(event.target.value || null)}
                >
                  <option value="">Unassigned</option>
                  {(assignable.data ?? []).map((user) => (
                    <option key={user.id} value={user.id}>
                      {user.full_name}
                    </option>
                  ))}
                </Select>
              </Field>
              <ErrorNote error={assign.error} />
              <p className="mt-1 flex items-center gap-1 text-[11px] text-muted">
                <UserPlus className="h-3 w-3" />
                Only members of this organization appear.
              </p>
            </div>
          </Card>

          <Card>
            <CardHeader title="Investigations" subtitle="Deterministic or AI-assisted" />
            {investigate.error ? (
              <div className="px-4 pb-2">
                <ErrorNote error={investigate.error} />
              </div>
            ) : null}
            {capabilities.data?.ai_investigation ? null : (
              <p className="px-4 pb-2 text-[11px] text-muted">
                No LLM provider is configured, so investigations are deterministic summaries of the
                finding's evidence. They are labelled accordingly.
              </p>
            )}
            {can('engineer') ? (
              <div className="px-4 pb-2">
                <Input
                  placeholder="Optional focus, e.g. 'is this reachable from the API?'"
                  value={investigateFocus}
                  onChange={(event) => setInvestigateFocus(event.target.value)}
                  maxLength={500}
                />
              </div>
            ) : null}
            {data.investigations.length === 0 ? (
              <div className="px-4 pb-4 text-xs text-muted">Not investigated yet.</div>
            ) : (
              <ul className="divide-y divide-line/60">
                {data.investigations.map((run: CodeInvestigation) => (
                  <li key={run.id} className="px-4 py-2 text-xs">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Bot className="h-3.5 w-3.5 text-muted" />
                      <span className="font-medium text-ink">{run.provider}</span>
                      <span className="text-muted">{run.model}</span>
                      {run.ai_generated ? <Tag>AI generated</Tag> : <Tag>deterministic</Tag>}
                      <StatusBadge status={run.status} />
                      <span className="ml-auto text-[11px] text-muted">
                        {relativeTime(run.created_at)}
                      </span>
                    </div>
                    <p className="mt-1 text-sub">{run.summary}</p>
                    {run.root_cause ? (
                      <p className="mt-0.5 text-[11px] text-muted">Root cause: {run.root_cause}</p>
                    ) : null}
                    <p className="mt-0.5 text-[11px] text-muted">
                      confidence {Math.round(run.confidence * 100)}%
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <CardHeader
              title="Patch proposals"
              action={<Tag>{data.patches.length}</Tag>}
            />
            {data.patches.length === 0 ? (
              <div className="px-4 pb-4 text-xs text-muted">
                No patch proposed for this finding.
              </div>
            ) : (
              <ul className="divide-y divide-line/60">
                {data.patches.map((patch) => (
                  <li key={patch.id} className="px-4 py-2 text-xs">
                    <Link
                      to={`/code/patches/${patch.id}`}
                      className="font-medium text-ink hover:text-primary"
                    >
                      {patch.title}
                    </Link>
                    <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
                      <StatusBadge status={patch.status} />
                      <span>{patch.files_changed} file(s)</span>
                      <span>+{patch.additions}/-{patch.deletions}</span>
                      <span>risk {patch.risk_level}</span>
                      {patch.validation_status ? (
                        <Tag>validation {patch.validation_status.replace(/_/g, ' ')}</Tag>
                      ) : null}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>

      <Modal
        open={patchOpen}
        onClose={() => setPatchOpen(false)}
        title="Propose a patch"
        description="Paste a real unified diff. AgentOps validates structure and paths, then stores it for review — it never applies changes to a branch."
        width="max-w-3xl"
        footer={
          <>
            <Button variant="ghost" onClick={() => setPatchOpen(false)}>
              Cancel
            </Button>
            <Button
              loading={createPatch.isPending}
              disabled={patchDraft.title.trim().length < 3 || patchDraft.diff.trim().length < 10}
              onClick={() => createPatch.mutate()}
            >
              Create proposal
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="Title">
            <Input
              value={patchDraft.title}
              onChange={(event) => setPatchDraft({ ...patchDraft, title: event.target.value })}
              maxLength={255}
              placeholder="Escape shell argument before subprocess call"
            />
          </Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Summary">
              <Input
                value={patchDraft.summary}
                onChange={(event) => setPatchDraft({ ...patchDraft, summary: event.target.value })}
                maxLength={4000}
              />
            </Field>
            <Field label="Risk level" hint="Conservative by default: medium.">
              <Select
                value={patchDraft.risk_level}
                onChange={(event) => setPatchDraft({ ...patchDraft, risk_level: event.target.value })}
              >
                {['low', 'medium', 'high', 'critical'].map((value) => (
                  <option key={value} value={value}>
                    {humanize(value)}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Field label="Rationale" hint="Why this change is correct and complete.">
            <Textarea
              value={patchDraft.rationale}
              onChange={(event) => setPatchDraft({ ...patchDraft, rationale: event.target.value })}
              maxLength={8000}
              className="!min-h-[64px]"
            />
          </Field>
          <Field
            label="Unified diff"
            hint="Must start with diff --git, include ---/+++ headers and an @@ hunk. Files outside the repository root are rejected."
          >
            <Textarea
              value={patchDraft.diff}
              onChange={(event) => setPatchDraft({ ...patchDraft, diff: event.target.value })}
              className="mono !min-h-[220px] !text-[11.5px]"
              placeholder={'diff --git a/path b/path\n--- a/path\n+++ b/path\n@@ -1,2 +1,2 @@\n-old\n+new'}
            />
          </Field>
          {patchDraft.diff.trim() ? (
            <div>
              <p className="label">Preview</p>
              <DiffViewer diff={patchDraft.diff} />
            </div>
          ) : null}
          <ErrorNote error={createPatch.error} />
          <p className="text-[11px] leading-relaxed text-muted">
            Tests are not executed here. With no sandbox runner the validation result is{' '}
            <span className="mono">partial</span>, and approval requires a reviewer to acknowledge
            that tests did not run.
          </p>
        </div>
      </Modal>

      <p className="mt-3 text-[11px] text-muted">
        Record: <span className="mono text-sub">finding/{findingId}</span>
      </p>
    </div>
  );
}
