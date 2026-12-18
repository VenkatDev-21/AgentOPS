/**
 * Human-confirmed source verification presentation and form.
 *
 * A source verification record is append-only evidence: it names the exact
 * file and line a developer verified, the affected CSP directive(s) and the
 * optional suggested diff. It never edits the finding or the repository and
 * never stores raw response headers.
 */

import { useState } from 'react';
import { CheckCircle2, ExternalLink, ShieldCheck } from 'lucide-react';
import type {
  SourceVerificationCreate,
  SourceVerificationResponse,
} from '@/lib/codeTypes';
import { formatDateTime } from '@/lib/format';
import { DiffViewer } from '@/components/code';
import { Button, ErrorNote, Field, Input, Select, Tag, Textarea } from '@/components/ui';

export function verificationLocation(verification: SourceVerificationResponse): string {
  const range =
    verification.end_line && verification.end_line !== verification.start_line
      ? `-${verification.end_line}`
      : '';
  return `${verification.file_path}:${verification.start_line}${range}`;
}

export function SourceVerificationSummary({
  verification,
}: {
  verification: SourceVerificationResponse;
}) {
  return (
    <div className="space-y-2.5 text-xs">
      <div className="flex flex-wrap items-center gap-1.5">
        <Tag>
          <ShieldCheck className="mr-1 h-3 w-3 text-success" />
          human-confirmed source verification
        </Tag>
        <span className="mono text-[11px] font-medium text-ink">
          {verificationLocation(verification)}
        </span>
        {verification.commit_sha ? (
          <span className="mono text-[11px] text-muted">
            commit {verification.commit_sha.slice(0, 12)}
          </span>
        ) : null}
        {verification.repository_url ? (
          <a
            href={verification.repository_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-[11px] text-primary hover:underline"
          >
            public repository
            <ExternalLink className="h-3 w-3" />
          </a>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {verification.affected_directives.map((directive) => (
          <span
            key={directive}
            className="mono inline-flex items-center rounded border border-primary/30 bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary"
          >
            {directive}
          </span>
        ))}
        {verification.token ? (
          <Tag>
            <span className="mono">{verification.token}</span>
          </Tag>
        ) : null}
        {verification.script_execution_relaxed === true ? (
          <span className="inline-flex items-center rounded border border-critical/30 bg-critical/10 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-critical">
            relaxes script execution
          </span>
        ) : verification.script_execution_relaxed === false ? (
          <span className="inline-flex items-center rounded border border-success/30 bg-success/10 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-success">
            style-only — script execution not relaxed
          </span>
        ) : (
          <Tag>script impact not recorded</Tag>
        )}
      </div>

      {verification.verification_method ? (
        <div>
          <p className="text-[10px] uppercase tracking-[0.08em] text-muted">
            Verification method
          </p>
          <p className="mt-0.5 leading-relaxed text-sub">{verification.verification_method}</p>
        </div>
      ) : null}

      {verification.notes ? (
        <div>
          <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Verification notes</p>
          <p className="mt-0.5 whitespace-pre-line leading-relaxed text-sub">{verification.notes}</p>
        </div>
      ) : null}

      {verification.current_line ? (
        <div>
          <p className="text-[10px] uppercase tracking-[0.08em] text-muted">
            Current line at {verification.file_path}:{verification.start_line}
          </p>
          <pre className="mono mt-1 max-h-[200px] overflow-auto whitespace-pre-wrap break-all rounded-lg border border-line bg-bg/60 p-3 text-[11px] leading-relaxed text-sub">
            {verification.current_line}
          </pre>
        </div>
      ) : null}

      {verification.recommended_line ? (
        <div>
          <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Recommended line</p>
          <pre className="mono mt-1 max-h-[200px] overflow-auto whitespace-pre-wrap break-all rounded-lg border border-success/25 bg-success/5 p-3 text-[11px] leading-relaxed text-sub">
            {verification.recommended_line}
          </pre>
        </div>
      ) : null}

      {verification.suggested_diff ? (
        <div>
          <p className="mb-1 text-[10px] uppercase tracking-[0.08em] text-muted">
            Suggested diff (not applied)
          </p>
          <DiffViewer diff={verification.suggested_diff} />
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line pt-2 text-[10.5px] text-muted">
        <span className="inline-flex items-center gap-1">
          <CheckCircle2 className="h-3 w-3 text-success" />
          Recorded by {verification.verified_by?.full_name ?? 'a developer'}
          {verification.verified_at ? ` on ${formatDateTime(verification.verified_at)}` : ''}
        </span>
        <span>
          Sanitized evidence only — raw header values are not stored and the repository was not
          modified.
        </span>
      </div>
    </div>
  );
}

interface FormState {
  file_path: string;
  start_line: string;
  end_line: string;
  commit_sha: string;
  repository_url: string;
  affected_directives: string;
  token: string;
  script_execution_relaxed: 'unknown' | 'yes' | 'no';
  verification_method: string;
  notes: string;
  current_line: string;
  recommended_line: string;
  suggested_diff: string;
}

function initialState(initial?: SourceVerificationCreate): FormState {
  return {
    file_path: initial?.file_path ?? '',
    start_line: initial?.start_line ? String(initial.start_line) : '',
    end_line: initial?.end_line ? String(initial.end_line) : '',
    commit_sha: initial?.commit_sha ?? '',
    repository_url: initial?.repository_url ?? '',
    affected_directives: (initial?.affected_directives ?? []).join(', '),
    token: initial?.token ?? '',
    script_execution_relaxed:
      initial?.script_execution_relaxed === true
        ? 'yes'
        : initial?.script_execution_relaxed === false
          ? 'no'
          : 'unknown',
    verification_method: initial?.verification_method ?? '',
    notes: initial?.notes ?? '',
    current_line: initial?.current_line ?? '',
    recommended_line: initial?.recommended_line ?? '',
    suggested_diff: initial?.suggested_diff ?? '',
  };
}

function toPayload(state: FormState): SourceVerificationCreate {
  const startLine = Number.parseInt(state.start_line, 10);
  const endLine = state.end_line.trim() ? Number.parseInt(state.end_line, 10) : null;
  const directives = state.affected_directives
    .split(',')
    .map((item) => item.trim().toLowerCase())
    .filter(Boolean);
  return {
    file_path: state.file_path.trim(),
    start_line: startLine,
    end_line: endLine && Number.isFinite(endLine) ? endLine : null,
    commit_sha: state.commit_sha.trim(),
    repository_url: state.repository_url.trim(),
    affected_directives: directives,
    token: state.token.trim(),
    script_execution_relaxed:
      state.script_execution_relaxed === 'unknown'
        ? null
        : state.script_execution_relaxed === 'yes',
    verification_method: state.verification_method.trim(),
    notes: state.notes.trim(),
    current_line: state.current_line.trim(),
    recommended_line: state.recommended_line.trim(),
    suggested_diff: state.suggested_diff,
  };
}

export function SourceVerificationForm({
  initial,
  loading,
  error,
  submitLabel = 'Record source verification',
  onSubmit,
  onCancel,
}: {
  initial?: SourceVerificationCreate;
  loading?: boolean;
  error?: unknown;
  submitLabel?: string;
  onSubmit: (payload: SourceVerificationCreate) => void;
  onCancel?: () => void;
}) {
  const [state, setState] = useState<FormState>(() => initialState(initial));
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setState((current) => ({ ...current, [key]: value }));

  const startLine = Number.parseInt(state.start_line, 10);
  const valid =
    state.file_path.trim().length > 0 &&
    Number.isFinite(startLine) &&
    startLine >= 1 &&
    state.file_path.trim().length <= 500;

  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (valid) onSubmit(toPayload(state));
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field
          label="Responsible file path"
          hint="Repository-relative path, for example web/vercel.json. Absolute paths and traversal are rejected."
        >
          <Input
            aria-label="Responsible file path"
            value={state.file_path}
            onChange={(event) => set('file_path', event.target.value)}
            placeholder="web/vercel.json"
            maxLength={500}
            required
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Start line" hint="1-based.">
            <Input
              aria-label="Start line"
              type="number"
              min={1}
              value={state.start_line}
              onChange={(event) => set('start_line', event.target.value)}
              placeholder="40"
              required
            />
          </Field>
          <Field label="End line" hint="Optional.">
            <Input
              aria-label="End line"
              type="number"
              min={1}
              value={state.end_line}
              onChange={(event) => set('end_line', event.target.value)}
              placeholder="optional"
            />
          </Field>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Commit SHA" hint="Optional 7-64 character hexadecimal commit.">
          <Input
            aria-label="Commit SHA"
            value={state.commit_sha}
            onChange={(event) => set('commit_sha', event.target.value)}
            maxLength={64}
            placeholder="optional"
          />
        </Field>
        <Field label="Repository URL" hint="Optional public http(s) URL.">
          <Input
            aria-label="Repository URL"
            value={state.repository_url}
            onChange={(event) => set('repository_url', event.target.value)}
            maxLength={500}
            placeholder="https://github.com/owner/repository"
          />
        </Field>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <Field
          label="Affected CSP directive(s)"
          hint="Comma-separated, for example style-src or script-src."
        >
          <Input
            aria-label="Affected CSP directives"
            value={state.affected_directives}
            onChange={(event) => set('affected_directives', event.target.value)}
            placeholder="style-src"
          />
        </Field>
        <Field label="Unsafe token" hint="Record only the token, not the whole header.">
          <Select
            aria-label="Unsafe token"
            value={state.token}
            onChange={(event) => set('token', event.target.value)}
          >
            <option value="">Not recorded</option>
            <option value="'unsafe-inline'">&apos;unsafe-inline&apos;</option>
            <option value="'unsafe-eval'">&apos;unsafe-eval&apos;</option>
          </Select>
        </Field>
        <Field label="Script execution relaxed?" hint="Distinguishes style-only from script impact.">
          <Select
            aria-label="Script execution relaxed"
            value={state.script_execution_relaxed}
            onChange={(event) =>
              set(
                'script_execution_relaxed',
                event.target.value as FormState['script_execution_relaxed'],
              )
            }
          >
            <option value="unknown">Not recorded</option>
            <option value="no">No — style-only / mitigated</option>
            <option value="yes">Yes — scripts are relaxed</option>
          </Select>
        </Field>
      </div>

      <Field label="Verification method" hint="How the developer confirmed the exact line.">
        <Textarea
          aria-label="Verification method"
          value={state.verification_method}
          onChange={(event) => set('verification_method', event.target.value)}
          maxLength={500}
          className="!min-h-[56px]"
        />
      </Field>

      <Field label="Verification notes" hint="What was observed and any uncertainty.">
        <Textarea
          aria-label="Verification notes"
          value={state.notes}
          onChange={(event) => set('notes', event.target.value)}
          maxLength={4000}
          className="!min-h-[64px]"
        />
      </Field>

      <Field
        label="Current line (sanitized)"
        hint="Optional excerpt of the responsible configuration line."
      >
        <Textarea
          aria-label="Current line"
          value={state.current_line}
          onChange={(event) => set('current_line', event.target.value)}
          maxLength={2000}
          className="mono !min-h-[64px] !text-[11.5px]"
        />
      </Field>

      <Field label="Recommended line" hint="Optional replacement that removes the unsafe token.">
        <Textarea
          aria-label="Recommended line"
          value={state.recommended_line}
          onChange={(event) => set('recommended_line', event.target.value)}
          maxLength={2000}
          className="mono !min-h-[64px] !text-[11.5px]"
        />
      </Field>

      <Field label="Suggested diff" hint="Optional unified diff. Nothing is applied automatically.">
        <Textarea
          aria-label="Suggested diff"
          value={state.suggested_diff}
          onChange={(event) => set('suggested_diff', event.target.value)}
          className="mono !min-h-[140px] !text-[11.5px]"
        />
      </Field>

      <ErrorNote error={error} />
      <p className="text-[11px] leading-relaxed text-muted">
        This appends a human-confirmed verification event to the finding. It does not change the
        finding&apos;s severity, status or description, does not store raw response headers, and
        does not modify the repository.
      </p>

      <div className="flex flex-wrap justify-end gap-2">
        {onCancel ? (
          <Button type="button" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        ) : null}
        <Button type="submit" loading={loading} disabled={!valid}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
