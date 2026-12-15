import { useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowLeft,
  BellRing,
  CheckCircle2,
  FileText,
  GitBranch,
  MessageSquarePlus,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  UploadCloud,
} from 'lucide-react';
import { useAuth } from '@/app/AuthProvider';
import { api } from '@/lib/api';
import { formatDateTime, humanize, relativeTime } from '@/lib/format';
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
  SeverityBadge,
  Spinner,
  StatusBadge,
  Tag,
  Textarea,
} from '@/components/ui';

export function IncidentDetailPage() {
  const { incidentId = '' } = useParams();
  const queryClient = useQueryClient();
  const { can } = useAuth();
  const fileInput = useRef<HTMLInputElement>(null);
  const [evidenceFile, setEvidenceFile] = useState<File | null>(null);
  const [resolveOpen, setResolveOpen] = useState(false);
  const [reopenOpen, setReopenOpen] = useState(false);
  const [resolutionNote, setResolutionNote] = useState('');
  const [confirmedRootCause, setConfirmedRootCause] = useState('');
  const [reopenReason, setReopenReason] = useState('');
  const [note, setNote] = useState('');

  const incident = useQuery({
    queryKey: ['incident', incidentId],
    queryFn: () => api.incidents.get(incidentId),
    enabled: Boolean(incidentId),
    refetchInterval: 15_000,
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['incident', incidentId] });
    void queryClient.invalidateQueries({ queryKey: ['incidents'] });
    void queryClient.invalidateQueries({ queryKey: ['dashboard'] });
  };

  const acknowledge = useMutation({
    mutationFn: () => api.incidents.acknowledge(incidentId),
    onSuccess: invalidate,
  });
  const close = useMutation({
    mutationFn: () => api.incidents.close(incidentId),
    onSuccess: invalidate,
  });

  const resolve = useMutation({
    mutationFn: () =>
      api.incidents.resolve(incidentId, resolutionNote, confirmedRootCause || undefined),
    onSuccess: () => {
      setResolveOpen(false);
      setResolutionNote('');
      setConfirmedRootCause('');
      invalidate();
    },
  });

  const reopen = useMutation({
    mutationFn: () => api.incidents.reopen(incidentId, reopenReason),
    onSuccess: () => {
      setReopenOpen(false);
      setReopenReason('');
      invalidate();
    },
  });

  const addNote = useMutation({
    mutationFn: () => api.incidents.note(incidentId, note),
    onSuccess: () => {
      setNote('');
      invalidate();
    },
  });

  const startInvestigation = useMutation({
    mutationFn: () => api.investigations.start(incidentId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['investigations'] });
      invalidate();
    },
  });

  const uploadEvidence = useMutation({
    mutationFn: () =>
      api.logs.upload(evidenceFile as File, {
        name: evidenceFile?.name,
        serviceName: incident.data?.service?.name,
        incidentId,
      }),
    onSuccess: () => {
      setEvidenceFile(null);
      if (fileInput.current) fileInput.current.value = '';
      void queryClient.invalidateQueries({ queryKey: ['log-events'] });
      void queryClient.invalidateQueries({ queryKey: ['log-sources'] });
      void queryClient.invalidateQueries({ queryKey: ['log-services'] });
      invalidate();
    },
  });

  if (incident.isLoading) {
    return (
      <div className="py-20">
        <Spinner label="Loading incident" />
      </div>
    );
  }

  if (!incident.data) {
    return (
      <div className="space-y-4">
        <Link to="/incidents" className="btn-ghost w-fit">
          <ArrowLeft className="h-4 w-4" />
          Back to incidents
        </Link>
        <ErrorNote error={incident.error ?? 'Incident not found.'} />
      </div>
    );
  }

  const data = incident.data;
  const isTerminal = ['resolved', 'closed'].includes(data.status);
  const canResolve = !isTerminal && data.status !== 'failed';
  const actionError =
    acknowledge.error ?? close.error ?? startInvestigation.error ?? addNote.error;

  return (
    <div className="animate-fade-up">
      <Link
        to="/incidents"
        className="mb-4 inline-flex items-center gap-1.5 text-xs text-muted transition-colors hover:text-ink"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        All incidents
      </Link>

      <header className="mb-5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="mono text-xs text-primary">{data.reference}</span>
          <SeverityBadge severity={data.severity} />
          <StatusBadge status={data.status} />
          {data.tags.map((tag) => (
            <Tag key={tag}>{tag}</Tag>
          ))}
          {data.is_sample ? <Tag>sample data</Tag> : null}
        </div>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight text-ink">{data.title}</h1>
        <p className="mt-1 text-sm text-sub">
          {data.service?.name ?? 'No service'} · detected {relativeTime(data.detected_at)} ·{' '}
          {data.assigned_to?.full_name ?? 'unassigned'}
        </p>
      </header>

      <div className="mb-5 flex flex-wrap items-center gap-2">
        {can('engineer') ? (
          <>
            {data.status === 'open' ? (
              <Button
                variant="subtle"
                onClick={() => acknowledge.mutate()}
                loading={acknowledge.isPending}
              >
                <CheckCircle2 className="h-4 w-4" />
                Acknowledge
              </Button>
            ) : null}
            <Button
              onClick={() => startInvestigation.mutate()}
              loading={startInvestigation.isPending}
              disabled={data.status === 'closed'}
            >
              <Sparkles className="h-4 w-4" />
              Start AI investigation
            </Button>
            {canResolve ? (
              <Button variant="ghost" onClick={() => setResolveOpen(true)}>
                Resolve
              </Button>
            ) : null}
            {data.status === 'resolved' ? (
              <Button variant="ghost" onClick={() => close.mutate()} loading={close.isPending}>
                Close
              </Button>
            ) : null}
            {isTerminal ? (
              <Button variant="ghost" onClick={() => setReopenOpen(true)}>
                <RotateCcw className="h-4 w-4" />
                Reopen
              </Button>
            ) : null}
          </>
        ) : null}
        {data.latest_agent_run_id ? (
          <Link to={`/investigations/${data.latest_agent_run_id}`} className="btn-ghost">
            <Sparkles className="h-4 w-4" />
            Latest run
          </Link>
        ) : null}
        {data.latest_plan_id ? (
          <Link to={`/approvals?plan=${data.latest_plan_id}`} className="btn-ghost">
            <ShieldCheck className="h-4 w-4" />
            Remediation plan
          </Link>
        ) : null}
        {data.latest_report_id ? (
          <Link to={`/reports?report=${data.latest_report_id}`} className="btn-ghost">
            <FileText className="h-4 w-4" />
            Report
          </Link>
        ) : null}
      </div>

      <ErrorNote error={actionError} />

      <div className="mt-4 grid gap-4 xl:grid-cols-[1.65fr_1fr]">
        <div className="space-y-4">
          <Card>
            <CardHeader title="What happened" subtitle="Reported context and business impact" />
            <div className="space-y-4 px-5 py-4">
              <p className="whitespace-pre-line text-sm leading-relaxed text-sub">
                {data.description || 'No description was provided.'}
              </p>
              {data.impact_summary ? (
                <div className="rounded-lg border border-warning/25 bg-warning/5 px-3 py-2">
                  <p className="text-[11px] uppercase tracking-[0.08em] text-warning">Impact</p>
                  <p className="mt-1 text-sm text-sub">{data.impact_summary}</p>
                </div>
              ) : null}
            </div>
          </Card>

          {data.root_cause_summary ? (
            <Card>
              <CardHeader
                title="Root cause"
                subtitle={
                  data.root_cause_confidence !== null
                    ? `Agent confidence ${Math.round(data.root_cause_confidence * 100)}%`
                    : 'Recorded by the root-cause agent'
                }
                action={<GitBranch className="h-4 w-4 text-primary" />}
              />
              <p className="whitespace-pre-line px-5 py-4 text-sm leading-relaxed text-sub">
                {data.root_cause_summary}
              </p>
            </Card>
          ) : null}

          <Card>
            <CardHeader
              title="Timeline"
              subtitle={`${data.timeline.length} events · newest last`}
              action={<BellRing className="h-4 w-4 text-muted" />}
            />
            <ol className="relative space-y-4 px-5 py-4">
              {data.timeline.length === 0 ? (
                <p className="text-xs text-muted">No events yet.</p>
              ) : (
                data.timeline.map((entry) => (
                  <li key={entry.id} className="relative border-l border-line/70 pl-4">
                    <span className="absolute -left-[3px] top-1.5 h-1.5 w-1.5 rounded-full bg-primary" />
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-medium text-ink">
                        {humanize(entry.event_type)}
                      </span>
                      <span className="text-[11px] text-muted">{formatDateTime(entry.created_at)}</span>
                      <Tag>{entry.actor_type}</Tag>
                    </div>
                    <p className="mt-1 text-sm text-sub">{entry.message}</p>
                    {entry.actor ? (
                      <p className="text-[11px] text-muted">by {entry.actor.full_name}</p>
                    ) : null}
                  </li>
                ))
              )}
            </ol>
            <div className="border-t border-line px-5 py-3">
              {can('engineer') ? (
                <div className="flex items-end gap-2">
                  <Field label="Add a note" className="flex-1">
                    <Input
                      placeholder="What did you try? What did you learn?"
                      value={note}
                      onChange={(event) => setNote(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter' && note.trim().length > 1) addNote.mutate();
                      }}
                    />
                  </Field>
                  <Button
                    variant="subtle"
                    onClick={() => addNote.mutate()}
                    loading={addNote.isPending}
                    disabled={note.trim().length < 2}
                  >
                    <MessageSquarePlus className="h-4 w-4" />
                    Add
                  </Button>
                </div>
              ) : (
                <p className="text-xs text-muted">Viewers can read the timeline but cannot add notes.</p>
              )}
            </div>
          </Card>
        </div>

        <div className="space-y-4">
          <Card>
            <CardHeader title="Details" />
            <dl className="grid grid-cols-2 gap-4 px-5 py-4">
              <KeyValue label="Service">{data.service?.name ?? '—'}</KeyValue>
              <KeyValue label="Environment">{data.service?.environment ?? '—'}</KeyValue>
              <KeyValue label="Assignee">{data.assigned_to?.full_name ?? 'Unassigned'}</KeyValue>
              <KeyValue label="Source">{data.source}</KeyValue>
              <KeyValue label="Detected">{formatDateTime(data.detected_at)}</KeyValue>
              <KeyValue label="Acknowledged">{formatDateTime(data.acknowledged_at)}</KeyValue>
              <KeyValue label="Resolved">{formatDateTime(data.resolved_at)}</KeyValue>
              <KeyValue label="Closed">{formatDateTime(data.closed_at)}</KeyValue>
              <KeyValue label="Created by">{data.created_by?.full_name ?? '—'}</KeyValue>
              <KeyValue label="Updated">{relativeTime(data.updated_at)}</KeyValue>
            </dl>
          </Card>

          <Card>
            <CardHeader
              title="Evidence logs"
              subtitle="Uploaded lines are tagged to this incident for the agents"
              action={<UploadCloud className="h-4 w-4 text-muted" />}
            />
            <div className="space-y-3 px-5 py-4">
              <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-dashed border-line bg-bg/40 px-3 py-2 text-xs text-sub transition-colors hover:border-primary/40">
                <UploadCloud className="h-4 w-4 shrink-0 text-muted" />
                <span className="truncate">
                  {evidenceFile ? evidenceFile.name : 'Choose a .log, .txt, .json or .csv file'}
                </span>
                <input
                  ref={fileInput}
                  type="file"
                  accept=".txt,.log,.json,.csv"
                  className="sr-only"
                  onChange={(event) => setEvidenceFile(event.target.files?.[0] ?? null)}
                />
              </label>
              <Button
                variant="subtle"
                className="w-full"
                onClick={() => uploadEvidence.mutate()}
                loading={uploadEvidence.isPending}
                disabled={!evidenceFile || !can('engineer')}
              >
                <UploadCloud className="h-4 w-4" />
                Upload evidence
              </Button>
              <p className="text-[11px] text-muted">
                {data.service
                  ? `Lines are tagged to ${data.service.name} and to this incident.`
                  : 'No service attached — attach one so correlations are tighter.'}
              </p>
              <ErrorNote error={uploadEvidence.error} />
              {uploadEvidence.data ? (
                <p className="text-[11px] text-success">
                  {uploadEvidence.data.source.parsed_count} line
                  {uploadEvidence.data.source.parsed_count === 1 ? '' : 's'} indexed.
                </p>
              ) : null}
            </div>
          </Card>

          <Card>
            <CardHeader title="Linked alerts" subtitle={`${data.alerts.length} alerts`} />
            {data.alerts.length === 0 ? (
              <EmptyState title="No alerts linked" description="Alerts attached to this incident appear here." />
            ) : (
              <ul className="divide-y divide-line/60">
                {data.alerts.map((alert) => (
                  <li key={alert.id} className="px-5 py-3">
                    <div className="flex items-center justify-between gap-2">
                      <p className="truncate text-sm text-ink">{alert.name}</p>
                      <SeverityBadge severity={alert.severity} />
                    </div>
                    <p className="mt-0.5 text-[11px] text-muted">
                      {alert.source} · {relativeTime(alert.triggered_at)} · {alert.status}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>

      <Modal
        open={resolveOpen}
        onClose={() => setResolveOpen(false)}
        title="Resolve incident"
        description="Record how it was fixed so the report can be generated from facts."
        footer={
          <>
            <Button variant="ghost" onClick={() => setResolveOpen(false)}>
              Cancel
            </Button>
            <Button onClick={() => resolve.mutate()} loading={resolve.isPending}>
              Resolve
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <Field label="Resolution note">
            <Textarea
              placeholder="Error rate returned below 1% after the connection pool was drained."
              value={resolutionNote}
              onChange={(event) => setResolutionNote(event.target.value)}
            />
          </Field>
          <Field label="Confirmed root cause" hint="Optional — leave blank to keep the agent's finding.">
            <Input
              placeholder="Connection pool exhaustion caused by a leaked transaction"
              value={confirmedRootCause}
              onChange={(event) => setConfirmedRootCause(event.target.value)}
            />
          </Field>
          <ErrorNote error={resolve.error} />
        </div>
      </Modal>

      <Modal
        open={reopenOpen}
        onClose={() => setReopenOpen(false)}
        title="Reopen incident"
        description="Reopening adds an event to the immutable timeline."
        footer={
          <>
            <Button variant="ghost" onClick={() => setReopenOpen(false)}>
              Cancel
            </Button>
            <Button onClick={() => reopen.mutate()} loading={reopen.isPending} disabled={reopenReason.trim().length < 3}>
              Reopen
            </Button>
          </>
        }
      >
        <Field label="Reason">
          <Textarea
            placeholder="The error rate returned after the rollback."
            value={reopenReason}
            onChange={(event) => setReopenReason(event.target.value)}
          />
        </Field>
        <ErrorNote error={reopen.error} />
      </Modal>
    </div>
  );
}
