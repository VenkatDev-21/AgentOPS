import clsx, { type ClassValue } from 'clsx';
import type { PricingStatus } from './types';

export const cx = (...values: ClassValue[]): string => clsx(values);

const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });
const dateTime = new Intl.DateTimeFormat('en-GB', {
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
});

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '—' : dateTime.format(date);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? '—'
    : date.toLocaleDateString('en-GB', { day: '2-digit', month: 'short' });
}

export function relativeTime(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  const seconds = Math.round((date.getTime() - Date.now()) / 1000);
  const units: [Intl.RelativeTimeFormatUnit, number][] = [
    ['second', 60],
    ['minute', 60],
    ['hour', 24],
    ['day', 7],
    ['week', 4.34],
    ['month', 12],
    ['year', Number.POSITIVE_INFINITY],
  ];
  let delta = seconds;
  for (const [unit, span] of units) {
    if (Math.abs(delta) < span || unit === 'year') {
      return relative.format(Math.round(delta), unit);
    }
    delta /= span;
  }
  return '—';
}

export function formatDuration(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined) return '—';
  if (minutes < 1) return `${Math.round(minutes * 60)}s`;
  if (minutes < 60) return `${minutes.toFixed(1)}m`;
  const hours = Math.floor(minutes / 60);
  const rest = Math.round(minutes % 60);
  return `${hours}h ${rest}m`;
}

export function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  if (value < 1000) return `${Math.round(value)} ms`;
  return `${(value / 1000).toFixed(1)} s`;
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  return new Intl.NumberFormat('en').format(value);
}

export function formatCost(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  return `$${value.toFixed(value < 1 ? 4 : 2)}`;
}

export function pricingStatusLabel(status: PricingStatus | null | undefined): string {
  switch (status) {
    case 'priced':
      return 'Priced';
    case 'unpriced':
      return 'Unpriced';
    case 'zero_usage':
      return 'Zero usage';
    case 'usage_unknown':
      return 'Usage unknown';
    default:
      return '—';
  }
}

export function formatBytes(bytes: number | null | undefined): string {
  if (!bytes) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / 1024 ** index).toFixed(index === 0 ? 0 : 1)} ${units[index]}`;
}

export function humanize(value: string | null | undefined): string {
  if (!value) return '—';
  return value.replace(/[_.]/g, ' ').replace(/\b\w/g, (character) => character.toUpperCase());
}

type Tone = 'neutral' | 'success' | 'warning' | 'critical' | 'info' | 'primary';

const TONES: Record<Tone, string> = {
  neutral: 'border-line bg-elevated text-sub',
  success: 'border-success/30 bg-success/10 text-success',
  warning: 'border-warning/30 bg-warning/10 text-warning',
  critical: 'border-critical/30 bg-critical/10 text-critical',
  info: 'border-info/30 bg-info/10 text-info',
  primary: 'border-primary/30 bg-primary/10 text-primary',
};

export function toneClasses(tone: Tone): string {
  return TONES[tone];
}

const SEVERITY_TONE: Record<string, Tone> = {
  critical: 'critical',
  high: 'warning',
  medium: 'info',
  low: 'success',
  info: 'neutral',
};

const STATUS_TONE: Record<string, Tone> = {
  open: 'critical',
  acknowledged: 'warning',
  investigating: 'primary',
  awaiting_approval: 'warning',
  remediating: 'primary',
  verifying: 'info',
  resolved: 'success',
  closed: 'neutral',
  failed: 'critical',
  operational: 'success',
  degraded: 'warning',
  down: 'critical',
  unknown: 'neutral',
  pending: 'warning',
  approved: 'success',
  rejected: 'critical',
  changes_requested: 'info',
  expired: 'neutral',
  completed: 'success',
  waiting_approval: 'warning',
  running: 'primary',
  cancelled: 'neutral',
  succeeded: 'success',
  executing: 'primary',
  pending_approval: 'warning',
  partially_approved: 'info',
  simulated: 'info',
  generated: 'success',
  draft: 'neutral',
  parsed: 'success',
  failed_parse: 'critical',
  indexed: 'success',
  processing: 'info',
};

export function severityTone(severity: string): string {
  return toneClasses(SEVERITY_TONE[severity] ?? 'neutral');
}

export function statusTone(status: string): string {
  return toneClasses(STATUS_TONE[status] ?? 'neutral');
}

export function levelTone(level: string): string {
  const normalised = level.toLowerCase();
  if (normalised === 'error' || normalised === 'critical' || normalised === 'fatal') return TONES.critical;
  if (normalised === 'warn' || normalised === 'warning') return TONES.warning;
  if (normalised === 'info' || normalised === 'notice') return TONES.info;
  if (normalised === 'debug' || normalised === 'trace') return TONES.neutral;
  return TONES.neutral;
}
