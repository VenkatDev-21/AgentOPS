import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, ArrowRight, GitBranch, Network, Plus, Trash2 } from 'lucide-react';
import { api } from '@/lib/api';
import { formatMs, humanize } from '@/lib/format';
import type { Dependency, GraphEdge, GraphNode } from '@/lib/types';
import { useAuth } from '@/app/AuthProvider';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  KeyValue,
  Modal,
  PageHeader,
  Select,
  Spinner,
  Stat,
  StatusBadge,
  Tag,
  Textarea,
} from '@/components/ui';

const NODE_WIDTH = 184;
const NODE_HEIGHT = 64;
const COLUMN_GAP = 236;
const ROW_GAP = 92;

const STATUS_FILL: Record<string, string> = {
  operational: '#27C58B',
  degraded: '#E8AA4A',
  down: '#F06464',
  unknown: '#66758C',
};

const DEPENDENCY_TYPES = ['sync', 'async', 'database', 'cache', 'queue', 'external'];

interface Layout {
  positions: Map<string, { x: number; y: number }>;
  width: number;
  height: number;
}

/**
 * Layer the graph so that leaf dependencies sit on the left and the services
 * that depend on them fan out to the right. The relaxation is capped at the
 * node count, which keeps cycles from looping forever.
 */
function layoutGraph(nodes: GraphNode[], edges: GraphEdge[]): Layout {
  const known = new Set(nodes.map((node) => node.id));
  const depth = new Map<string, number>(nodes.map((node) => [node.id, 0]));

  for (let pass = 0; pass < nodes.length; pass += 1) {
    let changed = false;
    for (const edge of edges) {
      if (!known.has(edge.source) || !known.has(edge.target)) continue;
      const candidate = Math.min(nodes.length, (depth.get(edge.target) ?? 0) + 1);
      if (candidate > (depth.get(edge.source) ?? 0)) {
        depth.set(edge.source, candidate);
        changed = true;
      }
    }
    if (!changed) break;
  }

  const layers = new Map<number, string[]>();
  for (const node of nodes) {
    const level = depth.get(node.id) ?? 0;
    layers.set(level, [...(layers.get(level) ?? []), node.id]);
  }

  const nameById = new Map(nodes.map((node) => [node.id, node.name]));
  const positions = new Map<string, { x: number; y: number }>();
  const columns = [...layers.entries()].sort((a, b) => a[0] - b[0]);
  let rows = 1;

  columns.forEach(([level, ids]) => {
    ids.sort((a, b) => (nameById.get(a) ?? '').localeCompare(nameById.get(b) ?? ''));
    rows = Math.max(rows, ids.length);
    ids.forEach((id, index) => {
      positions.set(id, { x: 40 + level * COLUMN_GAP, y: 40 + index * ROW_GAP });
    });
  });

  return {
    positions,
    width: 80 + Math.max(1, columns.length) * COLUMN_GAP,
    height: 80 + rows * ROW_GAP,
  };
}

export function ServiceMapPage() {
  const queryClient = useQueryClient();
  const { can } = useAuth();

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [upstream, setUpstream] = useState('');
  const [downstream, setDownstream] = useState('');
  const [depType, setDepType] = useState('sync');
  const [critical, setCritical] = useState(true);
  const [depNote, setDepNote] = useState('');
  const [pendingRemove, setPendingRemove] = useState<Dependency | null>(null);

  const graph = useQuery({
    queryKey: ['service-graph'],
    queryFn: api.services.graph,
    refetchInterval: 60_000,
  });
  const dependencies = useQuery({
    queryKey: ['service-dependencies'],
    queryFn: api.services.dependencies,
  });
  const impact = useQuery({
    queryKey: ['service-impact', selectedId],
    queryFn: () => api.services.impact(selectedId as string),
    enabled: Boolean(selectedId),
  });

  const layout = useMemo(
    () => layoutGraph(graph.data?.nodes ?? [], graph.data?.edges ?? []),
    [graph.data],
  );
  const nodeById = useMemo(
    () => new Map((graph.data?.nodes ?? []).map((node) => [node.id, node])),
    [graph.data],
  );

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['service-graph'] });
    void queryClient.invalidateQueries({ queryKey: ['service-dependencies'] });
    void queryClient.invalidateQueries({ queryKey: ['service-impact'] });
    void queryClient.invalidateQueries({ queryKey: ['services'] });
  };

  const addDependency = useMutation({
    mutationFn: () =>
      api.services.addDependency({
        upstream_service_id: upstream,
        downstream_service_id: downstream,
        dependency_type: depType,
        is_critical: critical,
        description: depNote.trim(),
      }),
    onSuccess: () => {
      setAddOpen(false);
      setUpstream('');
      setDownstream('');
      setDepNote('');
      invalidate();
    },
  });

  const removeDependency = useMutation({
    mutationFn: (id: string) => api.services.removeDependency(id),
    onSuccess: () => {
      setPendingRemove(null);
      invalidate();
    },
  });

  const nodes = graph.data?.nodes ?? [];
  const edges = graph.data?.edges ?? [];
  const cycles = graph.data?.cycles ?? [];
  const down = nodes.filter((node) => node.status === 'down').length;
  const degraded = nodes.filter((node) => node.status === 'degraded').length;
  const selected = selectedId ? nodeById.get(selectedId) : undefined;

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Service map"
        title="Topology"
        description="How traffic actually flows. Every edge is a declared dependency, so the blast radius shown here is the same graph the agents walk during an investigation."
        actions={
          can('engineer') ? (
            <Button onClick={() => setAddOpen(true)} disabled={nodes.length < 2}>
              <Plus className="h-4 w-4" />
              Add dependency
            </Button>
          ) : null
        }
      />

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Services" value={nodes.length} icon={<Network className="h-4 w-4" />} />
        <Stat label="Dependencies" value={edges.length} hint="declared edges" />
        <Stat
          label="Unhealthy"
          value={down + degraded}
          tone={down > 0 ? 'text-critical' : degraded > 0 ? 'text-warning' : 'text-success'}
          hint={`${down} down · ${degraded} degraded`}
        />
        <Stat
          label="Cycles"
          value={cycles.length}
          tone={cycles.length > 0 ? 'text-warning' : 'text-ink'}
          hint="cycles are rejected on write"
        />
      </div>

      {cycles.length > 0 ? (
        <div className="mb-4 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
          <p className="flex items-center gap-1.5 font-medium">
            <AlertTriangle className="h-3.5 w-3.5" />
            {cycles.length} cycle detected — its ordering cannot be resolved
          </p>
          <ul className="mt-1 space-y-0.5">
            {cycles.map((cycle, index) => (
              <li key={index}>
                {cycle.map((id) => nodeById.get(id)?.name ?? id.slice(0, 8)).join(' → ')}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <ErrorNote error={graph.error} />

      <div className="grid gap-4 xl:grid-cols-[1.9fr_1fr]">
        <Card>
          <CardHeader
            title="Dependency graph"
            subtitle="Left = leaf dependency, right = dependent service · click a node for its blast radius"
          />
          {graph.isLoading ? (
            <div className="px-5 py-16">
              <Spinner label="Building the graph" />
            </div>
          ) : nodes.length === 0 ? (
            <EmptyState
              icon={<GitBranch className="h-8 w-8" />}
              title="No services to map yet"
              description="Register services and declare dependencies to draw the topology."
            />
          ) : (
            <div className="overflow-auto px-3 py-3">
              <svg
                width={Math.max(layout.width, 640)}
                height={Math.max(layout.height, 260)}
                role="img"
                aria-label="Service dependency graph"
                className="min-w-full"
              >
                <defs>
                  <marker
                    id="arrow"
                    viewBox="0 0 10 10"
                    refX="9"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 0 L 10 5 L 0 10 z" fill="#26364C" />
                  </marker>
                  <marker
                    id="arrow-critical"
                    viewBox="0 0 10 10"
                    refX="9"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 0 L 10 5 L 0 10 z" fill="#25C6DA" />
                  </marker>
                </defs>

                {edges.map((edge) => {
                  const source = layout.positions.get(edge.source);
                  const target = layout.positions.get(edge.target);
                  if (!source || !target) return null;
                  const x1 = source.x + NODE_WIDTH;
                  const y1 = source.y + NODE_HEIGHT / 2;
                  const x2 = target.x;
                  const y2 = target.y + NODE_HEIGHT / 2;
                  const bend = Math.max(40, (x2 - x1) / 2);
                  return (
                    <path
                      key={edge.id}
                      d={`M ${x1} ${y1} C ${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}`}
                      fill="none"
                      stroke={edge.is_critical ? '#25C6DA' : '#26364C'}
                      strokeWidth={edge.is_critical ? 1.6 : 1.1}
                      strokeDasharray={edge.dependency_type === 'async' ? '4 3' : undefined}
                      markerEnd={edge.is_critical ? 'url(#arrow-critical)' : 'url(#arrow)'}
                      opacity={selectedId ? (edge.source === selectedId || edge.target === selectedId ? 1 : 0.35) : 0.9}
                    />
                  );
                })}

                {nodes.map((node) => {
                  const position = layout.positions.get(node.id);
                  if (!position) return null;
                  const colour = STATUS_FILL[node.status] ?? STATUS_FILL.unknown;
                  const active = node.id === selectedId;
                  return (
                    <g
                      key={node.id}
                      transform={`translate(${position.x}, ${position.y})`}
                      onClick={() => setSelectedId(active ? null : node.id)}
                      className="cursor-pointer"
                      role="button"
                      tabIndex={0}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter' || event.key === ' ') setSelectedId(active ? null : node.id);
                      }}
                      aria-label={`${node.name}, ${node.status}`}
                    >
                      <rect
                        width={NODE_WIDTH}
                        height={NODE_HEIGHT}
                        rx={10}
                        fill={active ? '#142136' : '#101A2B'}
                        stroke={active ? '#25C6DA' : '#26364C'}
                        strokeWidth={active ? 1.6 : 1}
                      />
                      <rect x={0} y={0} width={3} height={NODE_HEIGHT} rx={1.5} fill={colour} />
                      <text x={14} y={24} fill="#E8EEF7" fontSize={12} fontWeight={600}>
                        {node.name.length > 22 ? `${node.name.slice(0, 21)}…` : node.name}
                      </text>
                      <text x={14} y={42} fill="#91A1B8" fontSize={10}>
                        {node.team ?? 'unowned'} · {node.open_incident_count} incidents
                      </text>
                      <text x={14} y={56} fill={colour} fontSize={9.5} fontWeight={600}>
                        {node.status.toUpperCase()}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-3 border-t border-line px-5 py-2 text-[10px] text-muted">
            <span className="flex items-center gap-1">
              <span className="h-2 w-4 rounded-full bg-primary" /> critical dependency
            </span>
            <span className="flex items-center gap-1">
              <span className="h-2 w-4 rounded-full bg-line" /> best effort
            </span>
            <span className="ml-auto">{graph.data ? `${graph.data.generated_at}` : ''}</span>
          </div>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader title="Blast radius" subtitle="Selection follows the same walk the agents use" />
            {!selectedId ? (
              <p className="px-5 py-8 text-xs text-muted">
                Select a node in the graph to see what depends on it and what it depends on.
              </p>
            ) : impact.isLoading ? (
              <div className="px-5 py-6">
                <Spinner label="Walking the graph" />
              </div>
            ) : impact.data ? (
              <div className="space-y-3 px-5 py-4">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-sm font-medium text-ink">{impact.data.service.name}</p>
                  <StatusBadge status={impact.data.service.status} />
                  <Tag>{impact.data.service.environment}</Tag>
                </div>
                <dl className="grid grid-cols-2 gap-3">
                  <KeyValue label="Open incidents">{impact.data.affected_incident_count}</KeyValue>
                  <KeyValue label="Direct dependents">{impact.data.dependents.length}</KeyValue>
                  <KeyValue label="Dependencies">{impact.data.dependencies.length}</KeyValue>
                  <KeyValue label="Response">{formatMs(selected?.response_time_ms)}</KeyValue>
                </dl>
                <div>
                  <p className="text-[10px] uppercase tracking-[0.1em] text-muted">If this fails</p>
                  <ul className="mt-1 space-y-1 text-xs text-sub">
                    {impact.data.dependents.length === 0 ? <li>No dependents.</li> : null}
                    {impact.data.dependents.map((item) => (
                      <li key={item.id} className="flex items-center justify-between gap-2">
                        <span>{item.name}</span>
                        <Tag>{impact.data.dependent_hops[item.id] ?? 1} hop</Tag>
                      </li>
                    ))}
                  </ul>
                </div>
                <div>
                  <p className="text-[10px] uppercase tracking-[0.1em] text-muted">Because it calls</p>
                  <ul className="mt-1 space-y-1 text-xs text-sub">
                    {impact.data.dependencies.length === 0 ? <li>No declared dependencies.</li> : null}
                    {impact.data.dependencies.map((item) => (
                      <li key={item.id} className="flex items-center justify-between gap-2">
                        <span>{item.name}</span>
                        <Tag>{impact.data.dependency_hops[item.id] ?? 1} hop</Tag>
                      </li>
                    ))}
                  </ul>
                </div>
                <Link to={`/services?focus=${selectedId}`} className="btn-ghost w-fit !py-1 text-xs">
                  Open in registry
                </Link>
              </div>
            ) : (
              <div className="px-5 py-4">
                <ErrorNote error={impact.error} />
              </div>
            )}
          </Card>

          <Card>
            <CardHeader
              title="Declared edges"
              subtitle={`${dependencies.data?.length ?? 0} edges · cycles are refused`}
            />
            <ErrorNote error={dependencies.error} />
            {dependencies.isLoading ? (
              <div className="px-5 py-6">
                <Spinner />
              </div>
            ) : (dependencies.data?.length ?? 0) > 0 ? (
              <ul className="max-h-[360px] divide-y divide-line/60 overflow-auto">
                {dependencies.data?.map((dependency) => (
                  <li key={dependency.id} className="flex items-center gap-2 px-5 py-2.5">
                    <div className="min-w-0 flex-1">
                      <p className="flex items-center gap-1.5 truncate text-xs text-ink">
                        {dependency.upstream.name}
                        <ArrowRight className="h-3 w-3 shrink-0 text-muted" />
                        {dependency.downstream.name}
                      </p>
                      <p className="text-[10px] text-muted">
                        {humanize(dependency.dependency_type)}
                        {dependency.is_critical ? ' · critical' : ' · best effort'}
                        {dependency.description ? ` · ${dependency.description}` : ''}
                      </p>
                    </div>
                    {can('engineer') ? (
                      <button
                        type="button"
                        aria-label="Remove dependency"
                        onClick={() => setPendingRemove(dependency)}
                        className="rounded-md p-1 text-muted transition-colors hover:bg-critical/10 hover:text-critical"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="px-5 py-6 text-xs text-muted">No dependencies declared yet.</p>
            )}
          </Card>
        </div>
      </div>

      <Modal
        open={addOpen}
        onClose={() => setAddOpen(false)}
        title="Declare a dependency"
        description="Upstream depends on downstream. The server rejects anything that would create a cycle."
        footer={
          <>
            <Button variant="ghost" onClick={() => setAddOpen(false)}>
              Cancel
            </Button>
            <Button
              onClick={() => addDependency.mutate()}
              loading={addDependency.isPending}
              disabled={!upstream || !downstream || upstream === downstream}
            >
              Add edge
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="Upstream (the consumer)">
            <Select value={upstream} onChange={(event) => setUpstream(event.target.value)}>
              <option value="">Select a service…</option>
              {nodes.map((node) => (
                <option key={node.id} value={node.id}>
                  {node.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Downstream (the dependency)">
            <Select value={downstream} onChange={(event) => setDownstream(event.target.value)}>
              <option value="">Select a service…</option>
              {nodes
                .filter((node) => node.id !== upstream)
                .map((node) => (
                  <option key={node.id} value={node.id}>
                    {node.name}
                  </option>
                ))}
            </Select>
          </Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Type">
              <Select value={depType} onChange={(event) => setDepType(event.target.value)}>
                {DEPENDENCY_TYPES.map((value) => (
                  <option key={value} value={value}>
                    {humanize(value)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Criticality">
              <Select
                value={critical ? 'true' : 'false'}
                onChange={(event) => setCritical(event.target.value === 'true')}
              >
                <option value="true">Critical — outage propagates</option>
                <option value="false">Best effort — degrades only</option>
              </Select>
            </Field>
          </div>
          <Field label="Note" hint="Optional context shown next to the edge.">
            <Textarea
              value={depNote}
              onChange={(event) => setDepNote(event.target.value)}
              placeholder="Calls the pricing service synchronously on every checkout."
              maxLength={255}
            />
          </Field>
          <ErrorNote error={addDependency.error} />
        </div>
      </Modal>

      <Modal
        open={pendingRemove !== null}
        onClose={() => setPendingRemove(null)}
        title="Remove dependency"
        description="The edge disappears from the map and from every future blast-radius calculation."
        footer={
          <>
            <Button variant="ghost" onClick={() => setPendingRemove(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={removeDependency.isPending}
              onClick={() => pendingRemove && removeDependency.mutate(pendingRemove.id)}
            >
              Remove edge
            </Button>
          </>
        }
      >
        <p className="text-sm text-sub">
          {pendingRemove?.upstream.name} → {pendingRemove?.downstream.name}
        </p>
        <ErrorNote error={removeDependency.error} />
      </Modal>
    </div>
  );
}
