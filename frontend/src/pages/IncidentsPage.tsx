import { useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { Plus, Search, Siren, Sparkles, Wand2 } from 'lucide-react';
import { useAuth } from '@/app/AuthProvider';
import { api } from '@/lib/api';
import { formatDateTime, humanize, relativeTime } from '@/lib/format';
import {
  Button,
  Card,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  Modal,
  PageHeader,
  Pagination,
  Select,
  SeverityBadge,
  Spinner,
  StatusBadge,
  Textarea,
} from '@/components/ui';

const SEVERITIES = ['critical', 'high', 'medium', 'low', 'info'];
const STATUSES = [
  'open',
  'acknowledged',
  'investigating',
  'awaiting_approval',
  'remediating',
  'verifying',
  'resolved',
  'closed',
  'failed',
];

interface IncidentForm {
  title: string;
  description: string;
  severity: string;
  service_id: string;
  assigned_to_id: string;
}

const SAMPLE_INCIDENT = {
  title: 'Payment API returning HTTP 500 errors',
  description: 'Customers are experiencing failed payment requests.',
  severity: 'critical',
};

export function IncidentsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { can } = useAuth();
  const [params] = useSearchParams();
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [severity, setSeverity] = useState('');
  const [status, setStatus] = useState('');
  const [serviceId, setServiceId] = useState(params.get('service') ?? '');
  const [createOpen, setCreateOpen] = useState(false);

  const services = useQuery({
    queryKey: ['services', 'options'],
    queryFn: () => api.services.list({ page_size: 200 }),
  });

  const assignees = useQuery({
    queryKey: ['users', 'assignable'],
    queryFn: api.users.assignable,
    enabled: createOpen && can('engineer'),
  });

  const filters = useMemo(
    () => ({
      q: search || undefined,
      severity: severity || undefined,
      status: status || undefined,
      service_id: serviceId || undefined,
      page,
      page_size: 20,
      sort: 'priority',
    }),
    [search, severity, status, serviceId, page],
  );

  const incidents = useQuery({
    queryKey: ['incidents', filters],
    queryFn: () => api.incidents.list(filters),
  });

  const form = useForm<IncidentForm>({
    defaultValues: {
      title: '',
      description: '',
      severity: 'high',
      service_id: '',
      assigned_to_id: '',
    },
  });

  const createIncident = useMutation({
    mutationFn: (values: IncidentForm) =>
      api.incidents.create({
        title: values.title.trim(),
        description: values.description,
        severity: values.severity,
        service_id: values.service_id || null,
        assigned_to_id: values.assigned_to_id || null,
      }),
    onSuccess: (incident) => {
      setCreateOpen(false);
      form.reset();
      void queryClient.invalidateQueries({ queryKey: ['incidents'] });
      navigate(`/incidents/${incident.id}`);
    },
  });

  const fillSample = () => {
    const paymentService = (services.data?.items ?? []).find((item) =>
      item.name.toLowerCase().includes('payment'),
    );
    form.setValue('title', SAMPLE_INCIDENT.title, { shouldValidate: true });
    form.setValue('description', SAMPLE_INCIDENT.description);
    form.setValue('severity', SAMPLE_INCIDENT.severity);
    if (paymentService) form.setValue('service_id', paymentService.id);
  };

  const investigate = useMutation({
    mutationFn: (incidentId: string) => api.investigations.start(incidentId),
    onSuccess: (run) => {
      void queryClient.invalidateQueries({ queryKey: ['incidents'] });
      void queryClient.invalidateQueries({ queryKey: ['approval-queue'] });
      navigate(`/investigations/${run.id}`);
    },
  });

  const resetFilters = () => {
    setSearch('');
    setSeverity('');
    setStatus('');
    setServiceId('');
    setPage(1);
  };

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Triage & response"
        title="Incidents"
        description="Declare, triage and drive incidents through a state machine that is enforced server-side."
        actions={
          can('engineer') ? (
            <Button onClick={() => setCreateOpen(true)}>
              <Plus className="h-4 w-4" />
              Declare incident
            </Button>
          ) : null
        }
      />

      <Card>
        <div className="flex flex-col gap-3 border-b border-line px-4 py-3 lg:flex-row lg:items-center">
          <div className="relative min-w-0 flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
            <Input
              className="pl-9"
              placeholder="Search reference, title or impact…"
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setPage(1);
              }}
            />
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:w-auto lg:grid-cols-3">
            <Select
              value={severity}
              onChange={(event) => {
                setSeverity(event.target.value);
                setPage(1);
              }}
              aria-label="Filter by severity"
            >
              <option value="">All severities</option>
              {SEVERITIES.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </Select>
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
                  {value.replace(/_/g, ' ')}
                </option>
              ))}
            </Select>
            <Select
              value={serviceId}
              onChange={(event) => {
                setServiceId(event.target.value);
                setPage(1);
              }}
              aria-label="Filter by service"
            >
              <option value="">All services</option>
              {(services.data?.items ?? []).map((service) => (
                <option key={service.id} value={service.id}>
                  {service.name}
                </option>
              ))}
            </Select>
          </div>
          <Button variant="ghost" onClick={resetFilters}>
            Reset
          </Button>
        </div>

        <ErrorNote error={incidents.error ?? investigate.error} />

        {incidents.isLoading ? (
          <div className="py-16">
            <Spinner label="Loading incidents" />
          </div>
        ) : incidents.data && incidents.data.items.length > 0 ? (
          <>
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Reference</th>
                    <th>Incident</th>
                    <th>Severity</th>
                    <th>Service</th>
                    <th>Status</th>
                    <th>Detected</th>
                    <th className="text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {incidents.data.items.map((incident) => (
                    <tr key={incident.id}>
                      <td>
                        <Link
                          to={`/incidents/${incident.id}`}
                          className="mono text-primary hover:text-cyan"
                        >
                          {incident.reference}
                        </Link>
                      </td>
                      <td className="max-w-[340px]">
                        <Link
                          to={`/incidents/${incident.id}`}
                          className="block truncate font-medium text-ink hover:text-primary"
                        >
                          {incident.title}
                        </Link>
                        <span className="text-[11px] text-muted">
                          {incident.assigned_to?.full_name ?? 'Unassigned'} · {incident.source}
                        </span>
                      </td>
                      <td>
                        <SeverityBadge severity={incident.severity} />
                      </td>
                      <td className="text-xs">{incident.service?.name ?? '—'}</td>
                      <td>
                        <StatusBadge status={incident.status} />
                      </td>
                      <td className="text-xs text-muted" title={formatDateTime(incident.detected_at)}>
                        {relativeTime(incident.detected_at)}
                      </td>
                      <td>
                        <div className="flex items-center justify-end gap-1">
                          {can('engineer') ? (
                            <Button
                              variant="ghost"
                              className="!px-2 !py-1"
                              onClick={() => investigate.mutate(incident.id)}
                              loading={
                                investigate.isPending && investigate.variables === incident.id
                              }
                              title="Start the seven-agent investigation"
                            >
                              <Sparkles className="h-3.5 w-3.5" />
                              Investigate
                            </Button>
                          ) : (
                            <span className="text-[11px] text-muted">Read-only</span>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={incidents.data.page}
              pages={incidents.data.pages}
              total={incidents.data.total}
              onChange={setPage}
            />
          </>
        ) : (
          <EmptyState
            icon={<Siren className="h-8 w-8" />}
            title="No incidents match these filters"
            description="Declare an incident to start the intake, investigation and remediation pipeline."
            action={
              can('engineer') ? (
                <Button onClick={() => setCreateOpen(true)}>Declare incident</Button>
              ) : null
            }
          />
        )}
      </Card>

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Declare an incident"
        description="Just the facts you have now — the agents fill in the rest from telemetry."
        width="max-w-2xl"
        footer={
          <>
            <Button
              variant="ghost"
              onClick={fillSample}
              title="Fill the fields with the practice incident"
            >
              <Wand2 className="h-4 w-4" />
              Use sample incident
            </Button>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              onClick={form.handleSubmit((values) => createIncident.mutate(values))}
              loading={createIncident.isPending}
            >
              Create incident
            </Button>
          </>
        }
      >
        <form className="space-y-4" onSubmit={form.handleSubmit((values) => createIncident.mutate(values))}>
          <Field
            label="Incident title"
            error={form.formState.errors.title?.message}
            hint="One line that names the failure, e.g. “Payment API returning HTTP 500 errors”."
          >
            <Input
              placeholder="Payment API returning HTTP 500 errors"
              maxLength={255}
              {...form.register('title', {
                required: 'A short title is required.',
                minLength: { value: 5, message: 'Use at least 5 characters.' },
                validate: (value) =>
                  value.trim().length >= 5 || 'Use at least 5 characters.',
              })}
            />
          </Field>

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Severity" hint="Impact on users right now.">
              <Select {...form.register('severity')}>
                {SEVERITIES.map((value) => (
                  <option key={value} value={value}>
                    {humanize(value)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field
              label="Service"
              hint="Required for log evidence to be correlated."
              error={services.isError ? 'Services could not be loaded.' : undefined}
            >
              <Select {...form.register('service_id')}>
                <option value="">Unassigned</option>
                {(services.data?.items ?? []).map((service) => (
                  <option key={service.id} value={service.id}>
                    {service.name}
                  </option>
                ))}
              </Select>
            </Field>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Assigned to" hint="Who owns the investigation.">
              <Select {...form.register('assigned_to_id')}>
                <option value="">Unassigned</option>
                {(assignees.data ?? []).map((person) => (
                  <option key={person.id} value={person.id}>
                    {person.full_name} · {person.roles.join(', ')}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Status" hint="Every incident starts open.">
              <Select defaultValue="open" disabled aria-label="Status (fixed)">
                <option value="open">Open</option>
              </Select>
            </Field>
          </div>

          <Field label="Description" hint="What did you observe, and when?">
            <Textarea
              placeholder="Customers are experiencing failed payment requests since 14:00."
              {...form.register('description', { maxLength: 5000 })}
            />
          </Field>

          <ErrorNote error={createIncident.error} />
        </form>
      </Modal>
    </div>
  );
}
