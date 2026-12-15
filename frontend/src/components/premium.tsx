import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { cx } from '@/lib/format';

/* ------------------------------------------------------------------ motion */

export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(
    () =>
      typeof window !== 'undefined' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  );

  useEffect(() => {
    const query = window.matchMedia('(prefers-reduced-motion: reduce)');
    const listener = (event: MediaQueryListEvent) => setReduced(event.matches);
    query.addEventListener('change', listener);
    return () => query.removeEventListener('change', listener);
  }, []);

  return reduced;
}

/** Fades content up on mount. Staggering is done with `delay`.
 *  Pure CSS so it resolves on wall-clock time even when the tab is throttled.
 *  `min-w-0` matters: this wrapper is usually a grid item, and a grid item's
 *  automatic minimum size would otherwise let a wide table push the whole page
 *  sideways instead of scrolling inside its own card. */
export function Reveal({
  children,
  delay = 0,
  className,
}: {
  children: ReactNode;
  delay?: number;
  className?: string;
}) {
  return (
    <div className={cx('reveal min-w-0', className)} style={{ animationDelay: `${delay}ms` }}>
      {children}
    </div>
  );
}

/**
 * Card wrapper. This used to tilt in 3D under the pointer with a light spot
 * chasing the cursor; on an operations console that reads as a demo flourish,
 * so the surface stays flat and hover feedback is left to the card border.
 * `max` is retained so existing call sites keep compiling.
 */
export function TiltCard({
  children,
  className,
  style,
}: {
  children: ReactNode;
  className?: string;
  max?: number;
  style?: CSSProperties;
}) {
  return (
    <div className={cx('relative', className)} style={style}>
      {children}
    </div>
  );
}

const integerFormat = (value: number) => Math.round(value).toLocaleString('en');

/** Counts up to `value` on mount and on change. Static under reduced motion. */
export function AnimatedNumber({
  value,
  format = integerFormat,
  duration = 900,
}: {
  value: number;
  format?: (value: number) => string;
  duration?: number;
}) {
  const reduced = usePrefersReducedMotion();
  const [display, setDisplay] = useState(reduced ? value : 0);
  const from = useRef(0);

  useEffect(() => {
    if (reduced) {
      setDisplay(value);
      from.current = value;
      return;
    }
    const start = performance.now();
    const origin = from.current;
    let frame = 0;
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / duration);
      const eased = 1 - (1 - progress) ** 3;
      setDisplay(origin + (value - origin) * eased);
      if (progress < 1) {
        frame = requestAnimationFrame(tick);
      } else {
        from.current = value;
      }
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value, duration, reduced]);

  return <>{format(display)}</>;
}

/* -------------------------------------------------------------- composition */

/**
 * The page banner for a role's home. One flat navy panel, a cyan eyebrow and
 * the numbers that matter — no orb, no animated headline, so the eye lands on
 * the incident count first.
 */
export function HeroFrame({
  eyebrow,
  title,
  description,
  actions,
  meta,
}: {
  eyebrow: string;
  title: ReactNode;
  description: ReactNode;
  actions?: ReactNode;
  meta?: ReactNode;
}) {
  return (
    <Reveal>
      <TiltCard className="relative overflow-hidden rounded-2xl border border-line/70 shadow-card">
        <div
          className="absolute inset-0"
          style={{
            background: 'linear-gradient(180deg, rgba(16, 26, 43, 0.96), rgba(10, 17, 29, 0.92))',
          }}
        />
        <div className="relative px-6 py-6 sm:px-7">
          <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-primary">
            {eyebrow}
          </p>
          <h1 className="mt-2.5 max-w-3xl text-2xl font-semibold leading-snug tracking-tight text-ink sm:text-[27px]">
            {title}
          </h1>
          <p className="mt-2.5 max-w-2xl text-sm leading-relaxed text-sub">{description}</p>
          {actions ? <div className="mt-5 flex flex-wrap items-center gap-2">{actions}</div> : null}
          {meta ? (
            <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-line/60 pt-4 text-[11px] text-muted">
              {meta}
            </div>
          ) : null}
        </div>
      </TiltCard>
    </Reveal>
  );
}

export function Metric({
  label,
  value,
  format,
  hint,
  icon,
  tone = 'text-ink',
  delay = 0,
}: {
  label: string;
  value: number | string;
  format?: (value: number) => string;
  hint?: ReactNode;
  icon?: ReactNode;
  tone?: string;
  delay?: number;
}) {
  return (
    <Reveal delay={delay}>
      <TiltCard className="card h-full overflow-hidden transition-colors hover:border-line">
        <div className="flex items-start justify-between gap-2 px-4 pt-4">
          <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-muted">{label}</p>
          {icon ? (
            <span className="rounded-lg border border-line/60 bg-bg/50 p-1.5 text-muted">{icon}</span>
          ) : null}
        </div>
        <p className={cx('mt-3 px-4 text-[26px] font-semibold leading-none tracking-tight', tone)}>
          {typeof value === 'number' ? <AnimatedNumber value={value} format={format} /> : value}
        </p>
        <p className="mt-1.5 min-h-[16px] px-4 pb-4 text-[11px] text-muted">{hint}</p>
      </TiltCard>
    </Reveal>
  );
}

/** The seven-agent pipeline as a flowing timeline. */
export function Pipeline({ steps }: { steps: { label: string; hint: string }[] }) {
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:gap-2">
      {steps.map((step, index) => (
        <div key={step.label} className="relative min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span
              className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-[10px] font-semibold"
              style={{
                borderColor: 'var(--accent-glow)',
                color: 'var(--accent)',
                background: 'var(--accent-soft)',
              }}
            >
              {index + 1}
            </span>
            <p className="truncate text-xs font-medium text-ink">{step.label}</p>
          </div>
          <p className="mt-1 text-[10.5px] leading-snug text-muted sm:pl-8">{step.hint}</p>
          {index < steps.length - 1 ? (
            <div className="flow-track absolute left-7 right-1 top-3 hidden sm:block">
              <span className="flow-dot" style={{ animationDelay: `${index * 0.42}s` }} />
            </div>
          ) : null}
        </div>
      ))}
    </div>
  );
}

export function GlowChip({ children }: { children: ReactNode }) {
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium"
      style={{
        borderColor: 'var(--accent-glow)',
        background: 'var(--accent-soft)',
        color: 'var(--accent)',
      }}
    >
      {children}
    </span>
  );
}
