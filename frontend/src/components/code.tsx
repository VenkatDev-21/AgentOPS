/**
 * Shared Code Intelligence presentation pieces.
 *
 * The capability strip exists because this deployment has no sandbox runner
 * and no GitHub App credentials. Every screen renders it so an operator can
 * never mistake demo fixtures or blocked records for real scans or pull
 * requests.
 */

import { Link } from 'react-router-dom';
import { AlertTriangle, Beaker, Bot, CheckCircle2, Github, Lock } from 'lucide-react';
import { cx } from '@/lib/format';
import type { CodeCapabilities } from '@/lib/codeTypes';
import { Tag } from '@/components/ui';

export function DemoBadge() {
  return (
    <span className="inline-flex items-center gap-1 rounded border border-info/40 bg-info/10 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-info">
      <Beaker className="h-3 w-3" />
      synthetic
    </span>
  );
}

export function CapabilityStrip({ capabilities }: { capabilities?: CodeCapabilities }) {
  if (!capabilities) return null;

  const items = [
    {
      key: 'sandbox',
      ok: capabilities.sandbox_execution,
      icon: capabilities.sandbox_execution ? CheckCircle2 : Lock,
      label: capabilities.sandbox_execution ? 'Sandbox execution' : 'Sandbox not provisioned',
      detail: capabilities.sandbox_reason,
    },
    {
      key: 'github',
      ok: capabilities.github_configured,
      icon: capabilities.github_configured ? CheckCircle2 : Github,
      label: capabilities.github_configured ? 'GitHub App connected' : 'GitHub App not configured',
      detail: capabilities.github_configured
        ? capabilities.pull_request_reason
        : `Missing: ${capabilities.github_missing_settings.join(', ') || 'credentials'}`,
    },
    {
      key: 'ai',
      ok: capabilities.ai_investigation,
      icon: capabilities.ai_investigation ? CheckCircle2 : Bot,
      label: capabilities.ai_investigation
        ? `AI investigations via ${capabilities.ai_provider}`
        : 'Deterministic investigations only',
      detail: capabilities.ai_note,
    },
  ] as const;

  return (
    <div className="mb-4 grid gap-2 md:grid-cols-3">
      {items.map((item) => (
        <div
          key={item.key}
          className={cx(
            'flex gap-2 rounded-xl border px-3 py-2.5',
            item.ok ? 'border-success/25 bg-success/5' : 'border-warning/30 bg-warning/5',
          )}
        >
          <item.icon
            className={cx('mt-0.5 h-4 w-4 shrink-0', item.ok ? 'text-success' : 'text-warning')}
          />
          <div className="min-w-0">
            <p className="text-xs font-medium text-ink">{item.label}</p>
            <p className="mt-0.5 text-[11px] leading-snug text-muted">{item.detail}</p>
          </div>
        </div>
      ))}
    </div>
  );
}

const SEVERITY_ORDER = ['critical', 'high', 'medium', 'low', 'info'];

export function SeverityBars({ counts }: { counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
  if (total === 0) {
    return <p className="text-xs text-muted">No findings recorded.</p>;
  }
  const tones: Record<string, string> = {
    critical: 'bg-critical',
    high: 'bg-warning',
    medium: 'bg-info',
    low: 'bg-success',
    info: 'bg-muted',
  };
  return (
    <div className="space-y-2">
      <div className="flex h-2 w-full overflow-hidden rounded-full bg-elevated">
        {SEVERITY_ORDER.map((severity) =>
          counts[severity] ? (
            <div
              key={severity}
              className={cx('h-full', tones[severity])}
              style={{ width: `${(counts[severity] / total) * 100}%` }}
              title={`${severity}: ${counts[severity]}`}
            />
          ) : null,
        )}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted">
        {SEVERITY_ORDER.filter((severity) => counts[severity]).map((severity) => (
          <span key={severity} className="inline-flex items-center gap-1">
            <span className={cx('h-2 w-2 rounded-full', tones[severity])} />
            {severity} · {counts[severity]}
          </span>
        ))}
      </div>
    </div>
  );
}

/** Renders a unified diff with line-level colouring. Never executes anything. */
export function DiffViewer({ diff }: { diff: string }) {
  const lines = diff.split('\n');
  return (
    <div className="max-h-[520px] overflow-auto rounded-lg border border-line bg-bg/60">
      <pre className="mono min-w-full text-[11.5px] leading-[1.55]">
        {lines.map((line, index) => {
          const tone = line.startsWith('+++')
            ? 'text-info font-semibold'
            : line.startsWith('---')
              ? 'text-info font-semibold'
              : line.startsWith('@@')
                ? 'text-primary'
                : line.startsWith('+')
                  ? 'bg-success/10 text-success'
                  : line.startsWith('-')
                    ? 'bg-critical/10 text-critical'
                    : 'text-sub';
          return (
            <div key={index} className={cx('whitespace-pre px-3', tone)}>
              {line || ' '}
            </div>
          );
        })}
      </pre>
    </div>
  );
}

export function ValidationChecklist({
  checks,
}: {
  checks: { name: string; status: string; detail: string }[];
}) {
  const tone = (status: string) =>
    status === 'fail'
      ? 'text-critical'
      : status === 'pass'
        ? 'text-success'
        : status === 'pending'
          ? 'text-info'
          : 'text-warning';
  return (
    <ul className="divide-y divide-line/60">
      {checks.map((check) => (
        <li key={check.name} className="flex items-start gap-2 py-1.5">
          {check.status === 'fail' ? (
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-critical" />
          ) : check.status === 'pass' ? (
            <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" />
          ) : (
            <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" />
          )}
          <div className="min-w-0">
            <p className="text-xs font-medium text-ink">
              {check.name.replace(/_/g, ' ')} ·{' '}
              <span className={tone(check.status)}>{check.status.replace(/_/g, ' ')}</span>
            </p>
            <p className="text-[11px] leading-snug text-muted">{check.detail}</p>
          </div>
        </li>
      ))}
    </ul>
  );
}

export function KindTag({ kind }: { kind: string }) {
  if (kind === 'scanner') return <Tag>scanner</Tag>;
  if (kind === 'ai_hypothesis') return <Tag>AI hypothesis</Tag>;
  if (kind === 'manual') return <Tag>manual</Tag>;
  return <Tag>{kind.replace(/_/g, ' ')}</Tag>;
}

export function RepoLink({
  repositoryId,
  fullName,
}: {
  repositoryId: string;
  fullName: string;
}) {
  if (!fullName) return <span className="text-muted">—</span>;
  return (
    <Link
      to={`/code/repositories/${repositoryId}`}
      className="font-medium text-sub underline-offset-2 hover:text-ink hover:underline"
    >
      {fullName}
    </Link>
  );
}

export function Location({ path, line }: { path: string; line: number | null }) {
  return (
    <span className="mono text-[11px] text-sub">
      {path}
      {line ? `:${line}` : ''}
    </span>
  );
}
