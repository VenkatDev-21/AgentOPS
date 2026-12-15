import {
  Area,
  AreaChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { BreakdownItem, TrendPoint } from '@/lib/types';
import { formatDate } from '@/lib/format';

const GRID = '#1b2739';
const AXIS = '#66758C';

const tooltipStyle = {
  background: '#101A2B',
  border: '1px solid #26364C',
  borderRadius: '10px',
  fontSize: '12px',
  color: '#E8EEF7',
} as const;

export function TrendChart({ points }: { points: TrendPoint[] }) {
  const data = points.map((point) => ({
    ...point,
    label: formatDate(point.date),
  }));
  return (
    <ResponsiveContainer width="100%" height={260}>
      <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -18 }}>
        <defs>
          <linearGradient id="createdFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#25C6DA" stopOpacity={0.35} />
            <stop offset="100%" stopColor="#25C6DA" stopOpacity={0} />
          </linearGradient>
          <linearGradient id="resolvedFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#27C58B" stopOpacity={0.28} />
            <stop offset="100%" stopColor="#27C58B" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey="label" stroke={AXIS} tickLine={false} axisLine={false} fontSize={11} />
        <YAxis stroke={AXIS} tickLine={false} axisLine={false} fontSize={11} allowDecimals={false} />
        <Tooltip contentStyle={tooltipStyle} labelStyle={{ color: '#91A1B8' }} />
        <Legend wrapperStyle={{ fontSize: 11, color: '#91A1B8' }} />
        <Area
          type="monotone"
          dataKey="created"
          name="Opened"
          stroke="#25C6DA"
          strokeWidth={2}
          fill="url(#createdFill)"
        />
        <Area
          type="monotone"
          dataKey="resolved"
          name="Resolved"
          stroke="#27C58B"
          strokeWidth={2}
          fill="url(#resolvedFill)"
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}

const PIE_COLOURS = ['#25C6DA', '#27C58B', '#E8AA4A', '#F06464', '#6FA8FF', '#66758C'];

export function DonutChart({ items }: { items: BreakdownItem[] }) {
  const data = items.filter((item) => item.count > 0);
  if (data.length === 0) {
    return <p className="py-10 text-center text-xs text-muted">No data in this window.</p>;
  }
  return (
    <ResponsiveContainer width="100%" height={220}>
      <PieChart>
        <Pie
          data={data}
          dataKey="count"
          nameKey="label"
          innerRadius={54}
          outerRadius={82}
          paddingAngle={2}
          stroke="#101A2B"
        >
          {data.map((entry, index) => (
            <Cell key={entry.key} fill={PIE_COLOURS[index % PIE_COLOURS.length]} />
          ))}
        </Pie>
        <Tooltip contentStyle={tooltipStyle} />
        <Legend wrapperStyle={{ fontSize: 11, color: '#91A1B8' }} />
      </PieChart>
    </ResponsiveContainer>
  );
}
