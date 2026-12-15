import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  Gauge,
  GitBranch,
  Plus,
  Radar,
  RefreshCw,
  Search,
  Server,
  Trash2,
} from 'lucide-react';
import { api } from '@/lib/api';
import { formatDateTime, formatMs, humanize, relativeTime } from '@/lib/format';
import type { Service } from '@/lib/types';
import { useAuth } from '@/app/AuthProvider';
import {
  Button,
  Card,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  KeyValue,
  Modal,
  PageHeader,
  Pagination,
  ProgressBar,
  Select,
  Spinner,
  Stat,
  StatusBadge,
  Tag,
  Textarea,
} from '@/components/ui';

const ENVIRONMENTS = ['production', 'staging', 'development', 'simulation'];
const STATUSES = ['operational', 'degraded', 'down', 'unknown'];

interface NewService {
  name: string;
  description: string;
  environment: string;
  endpoint: string;
  health_check_path: string;
  team: string;
  owner_email: string;
  tags: string;
}

const EMPTY_SERVICE: NewService = {
  name: '',
  description: '',
  environment: 'production',
  endpoint: '',
  health_check_path: '/health',
  team: '',
  owner_email: '',
  tags: '',
};

export function ServicesPage() {
  const queryClient = useQueryClient();
  const { can } = useAuth();

  const [q, setQ] = useState('');
  const [status, setStatus] = useState('');
  const [environment, setEnvironment] = useState('');
  const [page, setPage] = useState(1);
  const [createOpen, setCreateOpen] = useState(false);
  const [draft, setDraft] = useState<NewService>(EMPTY_SERVICE);
  const [pendingDelete, setPendingDelete] = useState<Service | null>(null);
  const [impactId, setImpactId] = useState<string | null>(null);

  const services = useQuery({
    queryKey: ['services', q, status, environment, page],
    queryFn: () =>
      api.services.list({
        q: q.trim() || undefined,
        status: status || undefined,
        environment: environment || undefined,
        page,
        page_size: 24,
      }),
  });

  const impact = useQuery({
    queryKey: ['service-impact', impactId],
    queryFn: () => api.services.impact(impactId as string),
    enabled: Boolean(impactId),
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['services'] });
    void queryClient.invalidateQueries({ queryKey: ['service-graph'] });
    void queryClient.invalidateQueries({ queryKey: ['dashboard'] });
  };

  const create = useMutation({
    mutationFn: () =>
      api.services.create({
        name: draft.name.trim(),
        description: draft.description.trim(),
        environment: draft.environment,
        endpoint: draft.endpoint.trim() || null,
        health_check_path: draft.health_check_path.trim() || '/health',
        team: draft.team.trim() || null,
        owner_email: draft.owner_email.trim() || null,
        tags: draft.tags
          .split(',')
          .map((tag) => tag.trim())
          .filter(Boolean)
          .slice(0, 20),
      }),
    onSuccess: () => {
      setCreateOpen(false);
      setDraft(EMPTY_SERVICE);
      invalidate();
    },
  });

  const healthCheck = useMutation({
    mutationFn: (id: string) => api.services.healthCheck(id),
    onSuccess: invalidate,
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.services.remove(id),
    onSuccess: () => {
      setPendingDelete(null);
      invalidate();
    },
  });

  const counts = services.data?.items.reduce(
    (acc, service) => {
      acc.total += 1;
      if (service.status === 'operational') acc.up += 1;
      if (service.status === 'degraded') acc.degraded += 1;
      if (service.status === 'down') acc.down += 1;
      acc.incidents += service.open_incident_count;
      return acc;
    },
    { total: 0, up: 0, degraded: 0, down: 0, incidents: 0 },
  ) ?? { total: 0, up: 0, degraded: 0, down: 0, incidents: 0 };

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Service monitoring"
        title="Services"
        description="The registry the agents reason over. Health checks are guarded against SSRF: only allow-listed hosts and private simulation endpoints can be probed."
        actions={
          <>
            <Link to="/service-map" className="btn-ghost">
              <GitBranch className="h-4 w-4" />
              Service map
            </Link>
            {can('engineer') ? (
              <Button onClick={() => setCreateOpen(true)}>
                <Plus className="h-4 w-4" />
                Register service
              </Button>
            ) : null}
          </>
        }
      />

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Services" value={counts.total} hint="in this registry view" icon={<Server className="h-4 w-4" />} />
        <Stat label="Operational" value={counts.up} tone="text-success" hint="passing their last check" />
        <Stat
          label="Degraded / down"
          value={`${counts.degraded} / ${counts.down}`}
          tone={counts.down > 0 ? 'text-critical' : counts.degraded > 0 ? 'text-warning' : 'text-ink'}
          hint="needs attention"
        />
        <Stat label="Open incidents" value={counts.incidents} hint="linked to these services" />
      </div>

      <Card className="mb-4">
        <div className="grid gap-2 px-4 py-3 sm:grid-cols-[1.6fr_0.8fr_0.8fr_auto]">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
            <Input
              className="!pl-8"
              placeholder="Search services by name, team or tag…"
              value={q}
              onChange={(event) => {
                setQ(event.target.value);
                setPage(1);
              }}
            />
          </div>
          <Select
            value={status}
            onChange={(event) => {
              setStatus(event.target.value);
              setPage(1);
            }}
            aria-label="Filter by status"
          >
            <option value="">All statuses</option>
            {STATUSES.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </Select>
          <Select
            value={environment}
            onChange={(event) => {
              setEnvironment(event.target.value);
              setPage(1);
            }}
            aria-label="Filter by environment"
          >
            <option value="">All environments</option>
            {ENVIRONMENTS.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </Select>
          <Button
            variant="subtle"
            onClick={() => {
              setQ('');
              setStatus('');
              setEnvironment('');
              setPage(1);
            }}
            disabled={!q && !status && !environment}
          >
            Reset
          </Button>
        </div>
      </Card>

      <ErrorNote error={services.error} />
      <ErrorNote error={healthCheck.error} />

      {healthCheck.data ? (
        <div
          className={
            'mb-4 rounded-lg border px-3 py-2 text-xs ' +
            (healthCheck.data.status === 'operational'
              ? 'border-success/30 bg-success/10 text-success'
              : healthCheck.data.status === 'down'
                ? 'border-critical/30 bg-critical/10 text-critical'
                : 'border-warning/30 bg-warning/10 text-warning')
          }
        >
          <p className="font-medium">
            {healthCheck.data.service_name} · {humanize(healthCheck.data.status)}
            {healthCheck.data.simulated ? ' · simulated' : ''}
          </p>
          <p className="mt-0.5">
            {healthCheck.data.message} · latency {formatMs(healthCheck.data.latency_ms)} ·{' '}
            {relativeTime(healthCheck.data.checked_at)}
          </p>
        </div>
      ) : null}

      {services.isLoading ? (
        <div className="py-16">
          <Spinner label="Loading services" />
        </div>
      ) : services.data && services.data.items.length > 0 ? (
        <>
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {services.data.items.map((service) => (
              <ServiceCard
                key={service.id}
                service={service}
                checking={healthCheck.isPending && healthCheck.variables === service.id}
                onCheck={() => healthCheck.mutate(service.id)}
                onImpact={() => setImpactId(service.id)}
                onDelete={() => setPendingDelete(service)}
                canOperate={can('engineer')}
                canDelete={can('admin')}
              />
            ))}
          </div>
          <div className="mt-2 rounded-xl border border-line bg-surface">
            <Pagination
              page={services.data.page}
              pages={services.data.pages}
              total={services.data.total}
              onChange={setPage}
            />
          </div>
        </>
      ) : (
        <Card>
          <EmptyState
            icon={<Server className="h-8 w-8" />}
            title="No services match this filter"
            description="Register the services you operate so incidents, logs and dependencies can be tied together."
            action={
              can('engineer') ? (
                <Button onClick={() => setCreateOpen(true)}>
                  <Plus className="h-4 w-4" />
                  Register service
                </Button>
              ) : undefined
            }
          />
        </Card>
      )}

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Register a service"
        description="A service can be a real endpoint or a simulated one. Health checks never leave the allow-list."
        width="max-w-2xl"
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              onClick={() => create.mutate()}
              loading={create.isPending}
              disabled={draft.name.trim().length < 2}
            >
              Register
            </Button>
          </>
        }
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name" className="sm:col-span-2">
            <Input
              value={draft.name}
              onChange={(event) => setDraft({ ...draft, name: event.target.value })}
              placeholder="Checkout API"
              maxLength={160}
            />
          </Field>
          <Field label="Environment">
            <Select
              value={draft.environment}
              onChange={(event) => setDraft({ ...draft, environment: event.target.value })}
            >
              {ENVIRONMENTS.map((value) => (
                <option key={value} value={value}>
                  {humanize(value)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Team">
            <Input
              value={draft.team}
              onChange={(event) => setDraft({ ...draft, team: event.target.value })}
              placeholder="Payments"
              maxLength={120}
            />
          </Field>
          <Field label="Endpoint" hint="Optional. Health checks only run when this is set.">
            <Input
              value={draft.endpoint}
              onChange={(event) => setDraft({ ...draft, endpoint: event.target.value })}
              placeholder="https://checkout.internal/health"
              maxLength={500}
            />
          </Field>
          <Field label="Health check path">
            <Input
              value={draft.health_check_path}
              onChange={(event) => setDraft({ ...draft, health_check_path: event.target.value })}
              placeholder="/health"
              maxLength={200}
            />
          </Field>
          <Field label="Owner email">
            <Input
              type="email"
              value={draft.owner_email}
              onChange={(event) => setDraft({ ...draft, owner_email: event.target.value })}
              placeholder="oncall@example.com"
              maxLength={255}
            />
          </Field>
          <Field label="Tags" hint="Comma separated, up to 20.">
            <Input
              value={draft.tags}
              onChange={(event) => setDraft({ ...draft, tags: event.target.value })}
              placeholder="payments, tier-1"
            />
          </Field>
          <Field label="Description" className="sm:col-span-2">
            <Textarea
              value={draft.description}
              onChange={(event) => setDraft({ ...draft, description: event.target.value })}
              placeholder="What this service does and what breaks when it is unhealthy."
              maxLength={2000}
            />
          </Field>
        </div>
        <div className="mt-3">
          <ErrorNote error={create.error} />
        </div>
      </Modal>

      <Modal
        open={impactId !== null}
        onClose={() => setImpactId(null)}
        title="Blast radius"
        description="What this service would take down if it failed right now, and what it depends on."
        width="max-w-2xl"
      >
        {impact.isLoading ? (
          <Spinner label="Walking the graph" />
        ) : impact.data ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-sm font-medium text-ink">{impact.data.service.name}</p>
              <StatusBadge status={impact.data.service.status} />
              <Tag>{impact.data.service.environment}</Tag>
              <span className="ml-auto text-xs text-muted">
                {impact.data.affected_incident_count} open incident
                {impact.data.affected_incident_count === 1 ? '' : 's'} in the blast radius
              </span>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-lg border border-line bg-bg/40 px-3 py-2">
                <p className="text-[10px] uppercase tracking-[0.1em] text-critical">Dependents affected</p>
                <ul className="mt-1 space-y-1 text-xs text-sub">
                  {impact.data.dependents.length === 0 ? <li>Nothing depends on this service.</li> : null}
                  {impact.data.dependents.map((item) => (
                    <li key={item.id} className="flex items-center justify-between gap-2">
                      <span>{item.name}</span>
                      <span className="text-muted">{impact.data.dependent_hops[item.id] ?? 1} hop(s)</span>
                    </li>
                  ))}
                </ul>
              </div>
              <div className="rounded-lg border border-line bg-bg/40 px-3 py-2">
                <p className="text-[10px] uppercase tracking-[0.1em] text-info">Depends on</p>
                <ul className="mt-1 space-y-1 text-xs text-sub">
                  {impact.data.dependencies.length === 0 ? <li>No declared dependencies.</li> : null}
                  {impact.data.dependencies.map((item) => (
                    <li key={item.id} className="flex items-center justify-between gap-2">
                      <span>{item.name}</span>
                      <span className="text-muted">{impact.data.dependency_hops[item.id] ?? 1} hop(s)</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        ) : (
          <ErrorNote error={impact.error} />
        )}
      </Modal>

      <Modal
        open={pendingDelete !== null}
        onClose={() => setPendingDelete(null)}
        title="Remove service"
        description="Dependencies pointing at this service are removed with it. The action is audited."
        footer={
          <>
            <Button variant="ghost" onClick={() => setPendingDelete(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() => pendingDelete && remove.mutate(pendingDelete.id)}
            >
              <Trash2 className="h-4 w-4" />
              Remove
            </Button>
          </>
        }
      >
        <p className="text-sm text-sub">
          {pendingDelete?.name} · {pendingDelete?.environment}
        </p>
        <ErrorNote error={remove.error} />
      </Modal>
    </div>
  );
}

function ServiceCard({
  service,
  checking,
  onCheck,
  onImpact,
  onDelete,
  canOperate,
  canDelete,
}: {
  service: Service;
  checking: boolean;
  onCheck: () => void;
  onImpact: () => void;
  onDelete: () => void;
  canOperate: boolean;
  canDelete: boolean;
}) {
  const uptime = service.uptime_percentage;
  const errorRate = service.error_rate;
  return (
    <article className="card flex flex-col">
      <div className="flex items-start justify-between gap-2 px-4 pt-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <p className="truncate text-sm font-medium text-ink">{service.name}</p>
            {service.is_simulated ? <Tag>simulated</Tag> : null}
          </div>
          <p className="mt-0.5 text-[11px] text-muted">
            {humanize(service.environment)} · {service.team ?? 'no team'}
          </p>
        </div>
        <StatusBadge status={service.status} />
      </div>

      <p className="mt-2 line-clamp-2 px-4 text-xs leading-relaxed text-sub">
        {service.description || 'No description recorded.'}
      </p>

      <dl className="mt-3 grid grid-cols-2 gap-3 px-4">
        <KeyValue label="Response">{formatMs(service.response_time_ms)}</KeyValue>
        <KeyValue label="Error rate">
          <span className={(errorRate ?? 0) > 1 ? 'text-critical' : 'text-ink'}>
            {errorRate === null ? '—' : `${errorRate.toFixed(2)}%`}
          </span>
        </KeyValue>
        <KeyValue label="Open incidents">
          <span className={service.open_incident_count > 0 ? 'text-warning' : 'text-ink'}>
            {service.open_incident_count}
          </span>
        </KeyValue>
        <KeyValue label="Last check">{relativeTime(service.last_health_check_at)}</KeyValue>
      </dl>

      <div className="mt-3 px-4">
        <div className="mb-1 flex items-center justify-between text-[10px] text-muted">
          <span>Uptime</span>
          <span>{uptime === null ? '—' : `${uptime.toFixed(2)}%`}</span>
        </div>
        <ProgressBar
          value={uptime ?? 0}
          tone={
            (uptime ?? 0) >= 99.5 ? 'bg-success' : (uptime ?? 0) >= 97 ? 'bg-warning' : 'bg-critical'
          }
        />
      </div>

      {service.tags.length > 0 ? (
        <div className="mt-3 flex flex-wrap gap-1 px-4">
          {service.tags.map((tag) => (
            <Tag key={tag}>{tag}</Tag>
          ))}
        </div>
      ) : null}

      <div className="mt-auto flex flex-wrap items-center gap-1.5 border-t border-line px-4 py-2.5">
        <Button
          variant="subtle"
          className="!px-2 !py-1 text-xs"
          onClick={onCheck}
          loading={checking}
          disabled={!service.health_check_enabled || !canOperate || !service.endpoint}
          title={
            !service.endpoint
              ? 'No endpoint is configured for this service'
              : !service.health_check_enabled
                ? 'Health checks are disabled'
                : 'Probe the service'
          }
        >
          <RefreshCw className="h-3 w-3" />
          Check now
        </Button>
        <Button variant="ghost" className="!px-2 !py-1 text-xs" onClick={onImpact}>
          <Radar className="h-3 w-3" />
          Blast radius
        </Button>
        <Link to={`/incidents?service=${service.id}`} className="btn-ghost !px-2 !py-1 text-xs">
          <Activity className="h-3 w-3" />
          Incidents
        </Link>
        {canDelete ? (
          <button
            type="button"
            aria-label={`Remove ${service.name}`}
            onClick={onDelete}
            className="ml-auto rounded-md p-1 text-muted transition-colors hover:bg-critical/10 hover:text-critical"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </div>

      <div className="flex items-center justify-between border-t border-line px-4 py-1.5 text-[10px] text-muted">
        <span className="text-muted">
          <Gauge className="mr-1 inline h-3 w-3" />
          {service.health_check_enabled ? `every ${service.check_interval_seconds}s` : 'checks off'}
        </span>
        <span className="mono">{service.slug}</span>
      </div>
      <div className="px-4 pb-2 text-[10px] text-muted">
        registered {formatDateTime(service.created_at)}
      </div>
    </article>
  );
}
