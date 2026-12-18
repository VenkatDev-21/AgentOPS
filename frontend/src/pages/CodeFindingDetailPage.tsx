import { useState } from 'react';
import type { ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Bot,
  FileCode2,
  FileDiff,
  MessageSquare,
  Pencil,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  UserPlus,
} from 'lucide-react';
import { api } from '@/lib/api';
import type { CodeInvestigation, SourceVerificationCreate } from '@/lib/codeTypes';
import { formatDateTime, humanize, relativeTime } from '@/lib/format';
import { useAuth } from '@/app/AuthProvider';
import {
  AnalysisModeBadge,
  CapabilityStrip,
  CopyButton,
  DemoBadge,
  DiffViewer,
  KindTag,
  LayerTags,
  Location,
  RepoLink,
  layerLabel,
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
  SeverityBadge,
  Spinner,
  StatusBadge,
  Tag,
  Textarea,
} from '@/components/ui';
import {
  SourceVerificationForm,
  SourceVerificationSummary,
  verificationLocation,
} from '@/components/sourceVerification';

const STATUSES = ['open', 'triaged', 'in_progress', 'fixed', 'false_positive', 'wont_fix', 'duplicate'];
const SEVERITIES = ['critical', 'high', 'medium', 'low', 'info'];

function InvestigationAnswer({
  n,
  question,
  children,
}: {
  n: number;
  question: string;
  children: ReactNode;
}) {
  return (
    <div className="mt-1.5">
      <p className="text-[11px] font-medium text-sub">
        {n}. {question}
      </p>
      <div className="mt-0.5 text-[11px] leading-relaxed text-muted">{children}</div>
    </div>
  );
}

function hasStructuredInvestigation(run: CodeInvestigation): boolean {
  return Boolean(
    run.issue ||
      run.why_happening ||
      run.technical_root_cause ||
      run.where_exactly ||
      (run.supporting_evidence && run.supporting_evidence.length > 0) ||
      run.security_impact ||
      run.confidence_analysis ||
      (run.developer_action && run.developer_action.length > 0),
  );
}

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
  const [fixOpen, setFixOpen] = useState(false);
  const [sourceOpen, setSourceOpen] = useState(false);
  const [fixDraft, setFixDraft] = useState({
    file_content: '',
    instructions: '',
    base_commit_sha: '',
  });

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
    void queryClient.invalidateQueries({ queryKey: ['code-audit-report'] });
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

  const generateFix = useMutation({
    mutationFn: () =>
      api.code.findings.fixProposal(findingId, {
        file_content: fixDraft.file_content,
        instructions: fixDraft.instructions.trim() || undefined,
        base_commit_sha: fixDraft.base_commit_sha.trim() || undefined,
      }),
    onSuccess: (patch) => {
      setFixOpen(false);
      setFixDraft({ file_content: '', instructions: '', base_commit_sha: '' });
      invalidate();
      navigate(`/code/patches/${patch.id}`);
    },
  });

  const developerPrompt = useMutation({
    mutationFn: () => api.code.findings.developerPrompt(findingId),
  });

  const verifySource = useMutation({
    mutationFn: (payload: SourceVerificationCreate) =>
      api.code.findings.sourceVerification(findingId, payload),
    onSuccess: () => {
      setSourceOpen(false);
      developerPrompt.reset();
      invalidate();
    },
  });

  const data = finding.data;
  const prompt = developerPrompt.data;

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

  const passedValidation = data.patches.filter(
    (item) => item.validation_status === 'passed' && !item.validation_blocked,
  ).length;
  const validationNotRun = data.patches.filter(
    (item) => item.validation_blocked || item.validation_status !== 'passed',
  ).length;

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
                <Button variant="subtle" onClick={() => setFixOpen(true)}>
                  <Bot className="h-4 w-4" />
                  Generate safe fix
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
        {data.affected_layers && data.affected_layers.length > 0 ? (
          <LayerTags layers={data.affected_layers} />
        ) : null}
        {data.is_demo ? <DemoBadge /> : null}
        {data.source_verification ? (
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <Tag>verified source</Tag>
            <Location
              path={data.source_verification.file_path}
              line={data.source_verification.start_line}
            />
          </span>
        ) : data.file_path ? (
          <Location path={data.file_path} line={data.start_line} />
        ) : (
          <span className="text-[11px] text-muted">no source location recorded</span>
        )}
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
            <CardHeader
              title="Code location"
              subtitle={
                data.file_path ||
                'Deployed target — the scanner recorded no source file for this finding'
              }
              action={
                data.source_verification ? <Tag>source verified</Tag> : undefined
              }
            />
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
              title="AI developer fix assistant"
              subtitle="Recommended solution, verified location, developer-ready prompt, patch and validation steps"
              action={
                can('engineer') ? (
                  <Button
                    variant="subtle"
                    className="!px-2 !py-1 text-xs"
                    loading={developerPrompt.isPending}
                    onClick={() => developerPrompt.mutate()}
                  >
                    <FileCode2 className="h-3.5 w-3.5" />
                    Generate developer prompt
                  </Button>
                ) : (
                  <span className="text-[11px] text-muted">Requires the engineer role</span>
                )
              }
            />
            <div className="space-y-3 px-4 pb-4 text-xs">
              <ErrorNote error={developerPrompt.error} />
              {prompt ? (
                <>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <AnalysisModeBadge
                      analysisMode={prompt.analysis_mode}
                      provider={prompt.provider}
                      aiGenerated={prompt.ai_generated}
                    />
                    <LayerTags layers={prompt.affected_layers} />
                    {prompt.location_verified ? (
                      <Tag>location verified from evidence</Tag>
                    ) : (
                      <Tag>location not verified — none invented</Tag>
                    )}
                  </div>
                  <div>
                    <p className="text-[10px] uppercase tracking-[0.08em] text-muted">
                      Recommended solution
                    </p>
                    <p className="mt-0.5 leading-relaxed text-sub">
                      {prompt.recommended_solution || 'No recommendation was recorded.'}
                    </p>
                  </div>
                  <div>
                    <p className="text-[10px] uppercase tracking-[0.08em] text-muted">
                      Affected file and code location
                    </p>
                    <p className="mono mt-0.5 break-all text-[11px] text-sub">
                      {prompt.location_verified && prompt.location
                        ? prompt.location
                        : 'No verified source location is available for this finding.'}
                    </p>
                  </div>
                  {prompt.source_verification ? (
                    <p className="text-[11px] leading-relaxed text-muted">
                      Human-confirmed source verification:{' '}
                      <span className="mono text-sub">
                        {verificationLocation(prompt.source_verification)}
                      </span>
                      {prompt.source_verification.affected_directives.length > 0
                        ? ` — affected directive(s): ${prompt.source_verification.affected_directives.join(', ')}`
                        : ''}
                      {prompt.source_verification.script_execution_relaxed === false
                        ? ' (script execution not relaxed)'
                        : prompt.source_verification.script_execution_relaxed === true
                          ? ' (script execution relaxed)'
                          : ''}
                      .
                    </p>
                  ) : null}
                  {prompt.implementation_explanation ? (
                    <div>
                      <p className="text-[10px] uppercase tracking-[0.08em] text-muted">
                        Implementation explanation
                      </p>
                      <p className="mt-0.5 leading-relaxed text-sub">
                        {prompt.implementation_explanation}
                      </p>
                    </div>
                  ) : null}
                  <div>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-[10px] uppercase tracking-[0.08em] text-muted">
                        Developer-ready AI prompt
                      </p>
                      <CopyButton text={prompt.developer_prompt} label="Copy Developer Prompt" />
                    </div>
                    <pre className="mono mt-1 max-h-[260px] overflow-auto whitespace-pre-wrap rounded-lg border border-line bg-bg/60 p-3 text-[11px] leading-relaxed text-sub">
                      {prompt.developer_prompt}
                    </pre>
                  </div>
                  {prompt.patch_available && prompt.suggested_patch ? (
                    <div>
                      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
                        <p className="text-[10px] uppercase tracking-[0.08em] text-muted">
                          Suggested patch (not applied)
                        </p>
                        {prompt.patch_id ? (
                          <Link
                            to={`/code/patches/${prompt.patch_id}`}
                            className="text-[11px] text-primary hover:underline"
                          >
                            Review patch proposal →
                          </Link>
                        ) : null}
                      </div>
                      <DiffViewer diff={prompt.suggested_patch} />
                    </div>
                  ) : (
                    <p className="rounded-lg border border-line bg-elevated/40 px-3 py-2 text-[11px] text-muted">
                      No safe automatic patch is available from the recorded evidence — apply the
                      developer prompt manually and validate it.
                    </p>
                  )}
                  {prompt.test_cases.length > 0 ? (
                    <div>
                      <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Test cases</p>
                      <ul className="mt-0.5 list-disc space-y-0.5 pl-4 text-[11px] leading-relaxed text-sub">
                        {prompt.test_cases.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  {prompt.validation_instructions.length > 0 ? (
                    <div>
                      <p className="text-[10px] uppercase tracking-[0.08em] text-muted">
                        Validation instructions
                      </p>
                      <ol className="mt-0.5 list-decimal space-y-0.5 pl-4 text-[11px] leading-relaxed text-sub">
                        {prompt.validation_instructions.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ol>
                    </div>
                  ) : null}
                  {prompt.regression_risk ? (
                    <div>
                      <p className="text-[10px] uppercase tracking-[0.08em] text-muted">
                        Risk of introducing regressions
                      </p>
                      <p className="mt-0.5 leading-relaxed text-warning">{prompt.regression_risk}</p>
                    </div>
                  ) : null}
                  {prompt.limitations.length > 0 ? (
                    <div>
                      <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Limitations</p>
                      <ul className="mt-0.5 list-disc space-y-0.5 pl-4 text-[11px] leading-relaxed text-muted">
                        {prompt.limitations.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  <p className="border-t border-line pt-2 text-[10.5px] text-muted">
                    This assistant never modifies the target repository. Any patch must go through
                    human approval before a write, branch push, PR or deployment.
                  </p>
                </>
              ) : (
                <p className="text-[11px] leading-relaxed text-muted">
                  Generate a developer-ready prompt from this finding&apos;s persisted evidence:
                  recommended solution, verified location, implementation explanation, test cases,
                  validation steps and regression risk. Nothing is written to the repository.
                </p>
              )}
            </div>
          </Card>

          <Card>
            <CardHeader
              title="Source verification"
              subtitle="Human-confirmed responsible file and line, separate from scanner evidence"
              action={
                can('engineer') ? (
                  <Button
                    variant="subtle"
                    className="!px-2 !py-1 text-xs"
                    onClick={() => {
                      verifySource.reset();
                      setSourceOpen(true);
                    }}
                  >
                    <Pencil className="h-3.5 w-3.5" />
                    {data.source_verification ? 'Record another' : 'Record verification'}
                  </Button>
                ) : (
                  <span className="text-[11px] text-muted">Requires the engineer role</span>
                )
              }
            />
            <div className="px-4 pb-4">
              {data.source_verification ? (
                <SourceVerificationSummary verification={data.source_verification} />
              ) : (
                <div className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-[11.5px] leading-relaxed text-warning">
                  <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>
                    No human source verification has been recorded for this finding. The scanner
                    evidence above is the only location evidence; no file or line is claimed until a
                    developer records the exact location.
                  </span>
                </div>
              )}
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
            <CardHeader
              title="Finding context"
              subtitle="Affected layer, evidence source and business impact"
            />
            <div className="space-y-2.5 px-4 pb-4 text-xs">
              <div className="flex flex-wrap items-center gap-1.5">
                <LayerTags layers={data.affected_layers} />
                {data.primary_layer ? (
                  <span className="text-[11px] text-muted">
                    primary layer: {layerLabel(data.primary_layer)}
                  </span>
                ) : null}
              </div>
              <KeyValue label="Detection source">
                <span className="text-xs text-sub">
                  {data.detection_source || data.scanner}
                </span>
              </KeyValue>
              {typeof data.evidence.url === 'string' && data.evidence.url ? (
                <KeyValue label="Observed URL">
                  <span className="mono break-all text-[11px] text-sub">
                    {data.evidence.url}
                  </span>
                </KeyValue>
              ) : null}
              {data.business_impact ? (
                <div>
                  <p className="text-[11px] uppercase tracking-[0.08em] text-muted">
                    Business impact
                  </p>
                  <p className="mt-0.5 text-xs leading-relaxed text-sub">{data.business_impact}</p>
                </div>
              ) : null}
              {data.false_positive_considerations &&
              data.false_positive_considerations.length > 0 ? (
                <div>
                  <p className="text-[11px] uppercase tracking-[0.08em] text-muted">
                    False-positive considerations
                  </p>
                  <ul className="mt-0.5 list-disc space-y-0.5 pl-4 text-[11px] leading-relaxed text-muted">
                    {data.false_positive_considerations.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          </Card>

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
                      <AnalysisModeBadge
                        analysisMode={run.analysis_mode}
                        provider={run.provider}
                        model={run.model}
                        aiGenerated={run.ai_generated}
                      />
                      <StatusBadge status={run.status} />
                      {run.requires_manual_investigation ? (
                        <Tag>manual investigation required</Tag>
                      ) : null}
                      {run.auto_remediation_safe ? <Tag>auto-remediation safe</Tag> : null}
                      {run.auto_remediation_safe === false && !run.requires_manual_investigation ? (
                        <Tag>manual remediation only</Tag>
                      ) : null}
                      <span className="ml-auto text-[11px] text-muted">
                        {relativeTime(run.created_at)}
                      </span>
                    </div>
                    {run.affected_layers && run.affected_layers.length > 0 ? (
                      <div className="mt-1">
                        <LayerTags layers={run.affected_layers} />
                      </div>
                    ) : null}
                    {hasStructuredInvestigation(run) ? (
                      <div className="mt-1">
                        <InvestigationAnswer n={1} question="What is the issue?">
                          {run.issue || run.summary}
                        </InvestigationAnswer>
                        <InvestigationAnswer n={2} question="Why is it happening?">
                          {run.why_happening || 'No separate explanation was recorded.'}
                        </InvestigationAnswer>
                        <InvestigationAnswer n={3} question="Where exactly is the problem?">
                          {run.where_exactly ||
                            run.affected_component ||
                            'No verified location was recorded.'}
                        </InvestigationAnswer>
                        <InvestigationAnswer
                          n={4}
                          question="What evidence supports the finding?"
                        >
                          {run.supporting_evidence && run.supporting_evidence.length > 0 ? (
                            <ul className="list-disc space-y-0.5 pl-4">
                              {run.supporting_evidence.map((item, index) => (
                                <li key={index}>{item}</li>
                              ))}
                            </ul>
                          ) : (
                            'See the evidence recorded on the finding.'
                          )}
                        </InvestigationAnswer>
                        <InvestigationAnswer n={5} question="What is the technical root cause?">
                          {run.technical_root_cause || run.root_cause || 'Not recorded.'}
                        </InvestigationAnswer>
                        <InvestigationAnswer n={6} question="What is the security impact?">
                          {run.security_impact || 'Not recorded.'}
                        </InvestigationAnswer>
                        <InvestigationAnswer n={7} question="What is the business impact?">
                          {run.business_impact || 'Not recorded.'}
                        </InvestigationAnswer>
                        <InvestigationAnswer n={8} question="How confident is the analysis?">
                          {Math.round(run.confidence * 100)}% confidence
                          {run.confidence_analysis ? ` — ${run.confidence_analysis}` : ''}
                        </InvestigationAnswer>
                        <InvestigationAnswer n={9} question="What should the developer do?">
                          {run.developer_action && run.developer_action.length > 0 ? (
                            <ol className="list-decimal space-y-0.5 pl-4">
                              {run.developer_action.map((item, index) => (
                                <li key={index}>{item}</li>
                              ))}
                            </ol>
                          ) : (
                            run.recommended_remediation || 'No developer action was recorded.'
                          )}
                          {run.validation_steps && run.validation_steps.length > 0 ? (
                            <div className="mt-1">
                              <p className="font-medium text-sub">Validation steps</p>
                              <ol className="mt-0.5 list-decimal space-y-0.5 pl-4">
                                {run.validation_steps.map((step, index) => (
                                  <li key={index}>{step}</li>
                                ))}
                              </ol>
                            </div>
                          ) : null}
                        </InvestigationAnswer>
                      </div>
                    ) : (
                      <>
                        <p className="mt-1 text-sub">{run.summary}</p>
                        {run.root_cause ? (
                          <p className="mt-0.5 text-[11px] text-muted">
                            Root cause: {run.root_cause}
                          </p>
                        ) : null}
                        {run.affected_component ? (
                          <p className="mt-0.5 text-[11px] text-muted">
                            <span className="font-medium text-sub">Affected component:</span>{' '}
                            {run.affected_component}
                          </p>
                        ) : null}
                        {run.business_impact ? (
                          <p className="mt-0.5 text-[11px] text-muted">
                            <span className="font-medium text-sub">Business impact:</span>{' '}
                            {run.business_impact}
                          </p>
                        ) : null}
                        {run.recommended_remediation ? (
                          <p className="mt-0.5 text-[11px] text-muted">
                            <span className="font-medium text-sub">Recommended remediation:</span>{' '}
                            {run.recommended_remediation}
                          </p>
                        ) : null}
                        {run.validation_steps && run.validation_steps.length > 0 ? (
                          <div className="mt-1">
                            <p className="text-[11px] font-medium text-sub">Validation steps</p>
                            <ol className="mt-0.5 list-decimal space-y-0.5 pl-4 text-[11px] text-muted">
                              {run.validation_steps.map((step, index) => (
                                <li key={index}>{step}</li>
                              ))}
                            </ol>
                          </div>
                        ) : null}
                        <p className="mt-0.5 text-[11px] text-muted">
                          confidence {Math.round(run.confidence * 100)}%
                        </p>
                      </>
                    )}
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
                      {patch.validation_blocked ? <Tag>tests blocked</Tag> : null}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <CardHeader
              title="Validation & approval"
              subtitle="Human approval is required before any write, push, PR or deployment"
              action={
                <Link to="/code/approvals" className="btn-ghost !px-2 !py-1 text-xs">
                  Approvals
                </Link>
              }
            />
            <div className="space-y-2 px-4 pb-4 text-xs">
              {data.patches.length === 0 ? (
                <p className="text-[11px] leading-relaxed text-muted">
                  No proposed fix has been submitted yet. Generate a developer prompt or propose a
                  patch to start human review and validation.
                </p>
              ) : (
                <>
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    <div className="rounded-lg border border-line bg-bg/40 p-2">
                      <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Proposed</p>
                      <p className="mt-0.5 text-base font-semibold text-ink">
                        {data.patches.length}
                      </p>
                    </div>
                    <div className="rounded-lg border border-line bg-bg/40 p-2">
                      <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Passed</p>
                      <p className="mt-0.5 text-base font-semibold text-success">
                        {
                          data.patches.filter((item) => item.validation_status === 'passed').length
                        }
                      </p>
                    </div>
                    <div className="rounded-lg border border-line bg-bg/40 p-2">
                      <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Blocked</p>
                      <p className="mt-0.5 text-base font-semibold text-warning">
                        {data.patches.filter((item) => item.validation_blocked).length}
                      </p>
                    </div>
                    <div className="rounded-lg border border-line bg-bg/40 p-2">
                      <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Pending</p>
                      <p className="mt-0.5 text-base font-semibold text-ink">
                        {
                          data.patches.filter(
                            (item) => !item.validation_status || item.validation_status === 'pending',
                          ).length
                        }
                      </p>
                    </div>
                  </div>
                  <ul className="space-y-1">
                    {data.patches.map((patch) => (
                      <li key={patch.id} className="flex flex-wrap items-center gap-1.5">
                        <Link
                          to={`/code/patches/${patch.id}`}
                          className="text-[11px] font-medium text-primary hover:underline"
                        >
                          {patch.title}
                        </Link>
                        <StatusBadge status={patch.status} />
                        <Tag>
                          validation{' '}
                          {patch.validation_status
                            ? patch.validation_status.replace(/_/g, ' ')
                            : 'not run'}
                        </Tag>
                        {patch.validation_blocked ? <Tag>tests not run — blocked</Tag> : null}
                      </li>
                    ))}
                  </ul>
                </>
              )}
              <p className="text-[11px] leading-relaxed text-muted">
                {capabilities.data?.sandbox_execution
                  ? 'A sandbox runner is configured; validation results above reflect the persisted test record for each patch.'
                  : 'No sandbox runner is configured: validation is blocked or static-only. Tests are not executed in the API or worker, and an approver must explicitly acknowledge that tests did not run before approval.'}
              </p>
              <div className="rounded-lg border border-line bg-bg/40 p-2.5 text-[11px] leading-relaxed text-sub">
                <p>
                  <span className="font-medium text-ink">Tests executed:</span>{' '}
                  {capabilities.data?.sandbox_execution
                    ? `${passedValidation} of ${data.patches.length} patch(es) passed sandbox validation; open each patch for the exact test count.`
                    : '0 — no sandbox runner is configured, so no repository tests were executed.'}
                </p>
                <p className="mt-1">
                  <span className="font-medium text-ink">Tests not run:</span>{' '}
                  {data.patches.length === 0
                    ? 'No proposed patch has been submitted yet.'
                    : validationNotRun > 0
                      ? `${validationNotRun} of ${data.patches.length} proposed patch(es) — validation is blocked or pending; static-only checks are not test execution.`
                      : 'None recorded as blocked or pending.'}
                </p>
              </div>
              <p className="text-[11px] leading-relaxed text-muted">
                Remaining risk is recorded per patch (risk level, changed files and approver
                decision). Nothing is applied, pushed or deployed without approval.
              </p>
            </div>
          </Card>
        </div>
      </div>

      <Modal
        open={sourceOpen}
        onClose={() => setSourceOpen(false)}
        title="Record source verification"
        description="Append a human-confirmed responsible file and line to this finding. Nothing is written to the repository and raw header values are not stored."
        width="max-w-3xl"
      >
        <SourceVerificationForm
          initial={data.source_verification ?? undefined}
          loading={verifySource.isPending}
          error={verifySource.error}
          submitLabel="Record verification"
          onSubmit={(payload) => verifySource.mutate(payload)}
          onCancel={() => setSourceOpen(false)}
        />
      </Modal>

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
            <span className="mono">partial</span>, and approval requires an approver to acknowledge
            that tests did not run.
          </p>
        </div>
      </Modal>

      <Modal
        open={fixOpen}
        onClose={() => setFixOpen(false)}
        title="Generate a safe fix"
        description="The remediation workflow records six agent stages: scan, analysis, planning, fix, validation and review. High-risk changes (authentication, database and infrastructure code) and findings with insufficient evidence are blocked."
        width="max-w-3xl"
        footer={
          <>
            <Button variant="ghost" onClick={() => setFixOpen(false)}>
              Cancel
            </Button>
            <Button loading={generateFix.isPending} onClick={() => generateFix.mutate()}>
              Generate proposal
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field
            label="Current file content"
            hint="Paste the current contents of the affected file. It is treated as data only — never written to disk or executed."
          >
            <Textarea
              value={fixDraft.file_content}
              onChange={(event) =>
                setFixDraft({ ...fixDraft, file_content: event.target.value })
              }
              className="mono !min-h-[220px] !text-[11.5px]"
              placeholder="Paste the file text here so the Fix Agent can compute a minimal diff…"
            />
          </Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Base commit SHA" hint="Optional. Defaults to the finding's commit.">
              <Input
                value={fixDraft.base_commit_sha}
                onChange={(event) =>
                  setFixDraft({ ...fixDraft, base_commit_sha: event.target.value })
                }
                maxLength={64}
                placeholder="optional"
              />
            </Field>
            <Field label="Instructions" hint="Optional context for the planning stage.">
              <Input
                value={fixDraft.instructions}
                onChange={(event) =>
                  setFixDraft({ ...fixDraft, instructions: event.target.value })
                }
                maxLength={1000}
                placeholder="optional"
              />
            </Field>
          </div>
          <ErrorNote error={generateFix.error} />
          <p className="text-[11px] leading-relaxed text-muted">
            Supported deterministic strategies: removing an unused import (F401) and tightening a
            loose equality comparison (eqeqeq). The proposal is stored for human review against an
            isolated branch name only; AgentOps never applies, commits or pushes it. Without a
            configured sandbox the validation stage is recorded as BLOCKED rather than passed.
          </p>
        </div>
      </Modal>

      <p className="mt-3 text-[11px] text-muted">
        Record: <span className="mono text-sub">finding/{findingId}</span>
      </p>
    </div>
  );
}
