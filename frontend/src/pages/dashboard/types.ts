import type {
  AgentPerformanceResponse,
  ApprovalQueue,
  BreakdownResponse,
  DashboardSummary,
  IncidentListItem,
  TrendResponse,
} from '@/lib/types';

/** Everything the three role home screens need, fetched once by DashboardPage. */
export interface HomeBundle {
  windowDays: number;
  setWindowDays: (days: number) => void;
  summary: DashboardSummary;
  trend?: TrendResponse;
  breakdowns?: BreakdownResponse;
  agents?: AgentPerformanceResponse;
  active: IncidentListItem[];
  queue?: ApprovalQueue;
}
