import { cx } from '@/lib/format';

const WINDOWS = [
  { days: 7, label: '7d' },
  { days: 30, label: '30d' },
  { days: 90, label: '90d' },
];

export function WindowSwitch({
  value,
  onChange,
}: {
  value: number;
  onChange: (days: number) => void;
}) {
  return (
    <div className="flex items-center gap-1 rounded-lg border border-line/70 bg-surface/60 p-1 backdrop-blur">
      {WINDOWS.map((option) => (
        <button
          key={option.days}
          type="button"
          onClick={() => onChange(option.days)}
          aria-pressed={value === option.days}
          className={cx(
            'rounded-md px-2.5 py-1 text-xs font-medium transition-colors',
            value === option.days ? 'bg-elevated text-ink' : 'text-muted hover:text-sub',
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
