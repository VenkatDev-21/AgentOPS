import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { ErrorNote, Spinner } from '@/components/ui';
import { useAuth } from '@/app/AuthProvider';
import { primaryRole } from '@/lib/roles';
import { AdminHome } from './dashboard/AdminHome';
import { EngineerHome } from './dashboard/EngineerHome';
import { ViewerHome } from './dashboard/ViewerHome';
import type { HomeBundle } from './dashboard/types';

/**
 * One route, three workspaces. The signed-in role decides which home is mounted,
 * so an administrator lands on governance, an engineer on the response cockpit
 * and a viewer on a read-only briefing — not the same screen with hidden buttons.
 */
export function DashboardPage() {
  const { user } = useAuth();
  const [windowDays, setWindowDays] = useState(30);
  const role = primaryRole(user?.roles);

  const summary = useQuery({
    queryKey: ['dashboard', 'summary', windowDays],
    queryFn: () => api.dashboard.summary(windowDays),
  });
  const trend = useQuery({
    queryKey: ['dashboard', 'trend', 14],
    queryFn: () => api.dashboard.trend(14),
  });
  const breakdowns = useQuery({
    queryKey: ['dashboard', 'breakdowns', windowDays],
    queryFn: () => api.dashboard.breakdowns(windowDays),
  });
  const agents = useQuery({
    queryKey: ['dashboard', 'agents', windowDays],
    queryFn: () => api.dashboard.agents(windowDays),
  });
  const active = useQuery({
    queryKey: ['incidents', 'active'],
    queryFn: () => api.incidents.list({ active_only: true, page_size: 6, sort: 'priority' }),
  });
  const queue = useQuery({ queryKey: ['approval-queue'], queryFn: api.approvals.queue });

  if (summary.isLoading) {
    return (
      <div className="py-24">
        <Spinner label="Opening your workspace" />
      </div>
    );
  }

  if (!summary.data) {
    return <ErrorNote error={summary.error ?? 'Dashboard metrics are unavailable.'} />;
  }

  const bundle: HomeBundle = {
    windowDays,
    setWindowDays,
    summary: summary.data,
    trend: trend.data,
    breakdowns: breakdowns.data,
    agents: agents.data,
    active: active.data?.items ?? [],
    queue: queue.data,
  };

  if (role === 'admin') return <AdminHome key={role} bundle={bundle} />;
  if (role === 'engineer') return <EngineerHome key={role} bundle={bundle} />;
  return <ViewerHome key={role} bundle={bundle} />;
}

export default DashboardPage;
