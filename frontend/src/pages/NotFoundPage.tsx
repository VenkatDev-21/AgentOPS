import { Link } from 'react-router-dom';
import { Compass, LayoutDashboard } from 'lucide-react';

export function NotFoundPage() {
  return (
    <div className="flex min-h-[60vh] flex-col items-center justify-center gap-4 text-center">
      <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-elevated text-primary">
        <Compass className="h-6 w-6" />
      </span>
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-primary">404</p>
        <h1 className="mt-1 text-xl font-semibold tracking-tight text-ink">This page does not exist</h1>
        <p className="mt-1 max-w-md text-sm text-sub">
          The link may be stale, or the record it pointed at was removed. Nothing was changed.
        </p>
      </div>
      <Link to="/" className="btn-primary">
        <LayoutDashboard className="h-4 w-4" />
        Back to the dashboard
      </Link>
    </div>
  );
}
