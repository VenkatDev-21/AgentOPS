import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, FileText, Plus, Search, X } from 'lucide-react';
import { api } from '@/lib/api';
import { formatDateTime, humanize, relativeTime } from '@/lib/format';
import { useAuth } from '@/app/AuthProvider';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  KeyValue,
  Modal,
  PageHeader,
  Pagination,
  Select,
  Spinner,
  StatusBadge,
  Tag,
} from '@/components/ui';

const STATUSES = ['generated', 'draft'];
const TERMINAL = ['resolved', 'closed'];

export function ReportsPage() {
  const [params, setParams] = useSearchParams();
  const reportId = params.get('report');
  const queryClient = useQueryClient();
  const { can } = useAuth();

  const [q, setQ] = useState('');
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const [generateOpen, setGenerateOpen] = useState(false);
  const [incidentId, setIncidentId] = useState('');
  const [title, setTitle] = useState('');

  const reports = useQuery({
    queryKey: ['reports', q, status, page],
    queryFn: () =>
      api.reports.list({
        q: q.trim() || undefined,
        status: status || undefined,
        page,
        page_size: 20,
      }),
  });

  const detail = useQuery({
    queryKey: ['report', reportId],
    queryFn: () => api.reports.get(reportId as string),
    enabled: Boolean(reportId),
  });

  const incidents = useQuery({
    queryKey: ['incidents', 'reportable'],
    queryFn: () => api.incidents.list({ page_size: 100, sort: 'priority' }),
    enabled: generateOpen,
  });

  const generate = useMutation({
    mutationFn: () => api.reports.generate(incidentId, title.trim() || undefined),
    onSuccess: (report) => {
      setGenerateOpen(false);
      setIncidentId('');
      setTitle('');
      void queryClient.invalidateQueries({ queryKey: ['reports'] });
      void queryClient.invalidateQueries({ queryKey: ['report'] });
      void queryClient.invalidateQueries({ queryKey: ['incident'] });
      const next = new URLSearchParams(params);
      next.set('report', report.id);
      setParams(next, { replace: true });
    },
  });

  const download = useMutation({
    mutationFn: ({ id, format, reference }: { id: string; format: 'md' | 'csv' | 'pdf'; reference: string }) =>
      api.reports.download(id, format, reference),
  });

  const reportable = (incidents.data?.items ?? []).filter((incident) =>
    TERMINAL.includes(incident.status),
  );

  const openReport = (id: string) => {
    const next = new URLSearchParams(params);
    next.set('report', id);
    setParams(next, { replace: true });
  };

  const closeReport = () => {
    const next = new URLSearchParams(params);
    next.delete('report');
    setParams(next, { replace: true });
  };

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Post-incident evidence"
        title="Reports & audit"
        description="Generated from persisted facts — the run's checkpoint, remediation plan, executions and verified outcome — not re-asked from a model. Markdown, CSV and PDF share one source of truth."
        actions={
          can('engineer') ? (
            <Button onClick={() => setGenerateOpen(true)}>
              <Plus className="h-4 w-4" />
              Generate report
            </Button>
          ) : null
        }
      />

      {reportId ? (
        <Card className="mb-4">
          <CardHeader
            title={detail.data?.title ?? 'Report'}
            subtitle={
              detail.data
                ? `${humanize(detail.data.report_type)} · version ${detail.data.version} · generated ${relativeTime(detail.data.created_at)}`
                : reportId
            }
            action={
              <>
                {detail.data ? (
                  <>
                    <Button
                      variant="subtle"
                      className="!px-2 !py-1 text-xs"
                      onClick={() =>
                        download.mutate({
                          id: detail.data.id,
                          format: 'md',
                          reference: detail.data.incident_id.slice(0, 8),
                        })
                      }
                    >
                      <Download className="h-3 w-3" />
                      MD
                    </Button>
                    <Button
                      variant="subtle"
                      className="!px-2 !py-1 text-xs"
                      onClick={() =>
                        download.mutate({
                          id: detail.data.id,
                          format: 'csv',
                          reference: detail.data.incident_id.slice(0, 8),
                        })
                      }
                    >
                      <Download className="h-3 w-3" />
                      CSV
                    </Button>
                    <Button
                      variant="subtle"
                      className="!px-2 !py-1 text-xs"
                      onClick={() =>
                        download.mutate({
                          id: detail.data.id,
                          format: 'pdf',
                          reference: detail.data.incident_id.slice(0, 8),
                        })
                      }
                    >
                      <Download className="h-3 w-3" />
                      PDF
                    </Button>
                  </>
                ) : null}
                <Button variant="ghost" className="!px-2 !py-1" onClick={closeReport} aria-label="Close report">
                  <X className="h-3.5 w-3.5" />
                </Button>
              </>
            }
          />
          {detail.isLoading ? (
            <div className="px-5 py-8">
              <Spinner label="Loading report" />
            </div>
          ) : detail.data ? (
            <div className="px-5 py-4">
              <dl className="mb-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
                <KeyValue label="Status">
                  <StatusBadge status={detail.data.status} />
                </KeyValue>
                <KeyValue label="Agent">{humanize(detail.data.generated_by_agent)}</KeyValue>
                <KeyValue label="Created">{formatDateTime(detail.data.created_at)}</KeyValue>
                <KeyValue label="Sample data">{detail.data.is_sample ? 'Yes' : 'No'}</KeyValue>
              </dl>
              <ErrorNote error={download.error} />
              <pre className="mono max-h-[60vh] overflow-auto whitespace-pre-wrap rounded-lg border border-line bg-bg/60 p-4 text-[11.5px] leading-relaxed text-sub">
                {detail.data.content_markdown}
              </pre>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <Link to={`/incidents/${detail.data.incident_id}`} className="btn-ghost">
                  Incident
                </Link>
                {detail.data.agent_run_id ? (
                  <Link to={`/investigations/${detail.data.agent_run_id}`} className="btn-ghost">
                    Investigation run
                  </Link>
                ) : null}
                <span className="ml-auto text-[11px] text-muted">
                  Downloads are generated on demand from the stored content.
                </span>
              </div>
            </div>
          ) : (
            <div className="px-5 py-4">
              <ErrorNote error={detail.error ?? 'Report not found.'} />
            </div>
          )}
        </Card>
      ) : null}

      <Card>
        <CardHeader
          title="Report library"
          subtitle="Newest first"
          action={
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
                <Input
                  className="!w-56 !pl-8 !py-1.5 text-xs"
                  placeholder="Search titles…"
                  value={q}
                  onChange={(event) => {
                    setQ(event.target.value);
                    setPage(1);
                  }}
                />
              </div>
              <Select
                className="!w-auto !py-1.5 text-xs"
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
            </div>
          }
        />
        <ErrorNote error={reports.error} />
        {reports.isLoading ? (
          <div className="py-14">
            <Spinner label="Loading reports" />
          </div>
        ) : reports.data && reports.data.items.length > 0 ? (
          <>
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Report</th>
                    <th>Type</th>
                    <th>Status</th>
                    <th className="text-right">Version</th>
                    <th>Generated</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {reports.data.items.map((report) => (
                    <tr key={report.id}>
                      <td>
                        <button
                          type="button"
                          onClick={() => openReport(report.id)}
                          className="text-left text-sm text-primary hover:text-cyan"
                        >
                          {report.title}
                        </button>
                        <p className="max-w-xl truncate text-[11px] text-muted">{report.summary}</p>
                      </td>
                      <td className="text-xs text-sub">{humanize(report.report_type)}</td>
                      <td>
                        <StatusBadge status={report.status} />
                        {report.is_sample ? <Tag>sample</Tag> : null}
                      </td>
                      <td className="text-right text-xs">v{report.version}</td>
                      <td className="text-xs text-muted">{relativeTime(report.created_at)}</td>
                      <td className="text-right">
                        <div className="flex items-center justify-end gap-1">
                          <Button variant="subtle" className="!px-2 !py-1 text-xs" onClick={() => openReport(report.id)}>
                            Open
                          </Button>
                          <button
                            type="button"
                            aria-label={`Download ${report.title} as PDF`}
                            className="rounded-md p-1 text-muted transition-colors hover:bg-elevated hover:text-ink"
                            onClick={() =>
                              download.mutate({
                                id: report.id,
                                format: 'pdf',
                                reference: report.incident_id.slice(0, 8),
                              })
                            }
                          >
                            <Download className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={reports.data.page}
              pages={reports.data.pages}
              total={reports.data.total}
              onChange={setPage}
            />
          </>
        ) : (
          <EmptyState
            icon={<FileText className="h-8 w-8" />}
            title="No reports yet"
            description="Reports are produced at the end of an investigation, and can be regenerated here once the incident is resolved."
            action={
              can('engineer') ? (
                <Button onClick={() => setGenerateOpen(true)}>
                  <Plus className="h-4 w-4" />
                  Generate report
                </Button>
              ) : undefined
            }
          />
        )}
      </Card>

      <Modal
        open={generateOpen}
        onClose={() => setGenerateOpen(false)}
        title="Generate a report"
        description="Only resolved or closed incidents can be reported on, so the numbers are final."
        footer={
          <>
            <Button variant="ghost" onClick={() => setGenerateOpen(false)}>
              Cancel
            </Button>
            <Button
              onClick={() => generate.mutate()}
              loading={generate.isPending}
              disabled={!incidentId}
            >
              Generate
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="Incident" hint="Terminal incidents only.">
            <Select value={incidentId} onChange={(event) => setIncidentId(event.target.value)}>
              <option value="">Select an incident…</option>
              {reportable.map((incident) => (
                <option key={incident.id} value={incident.id}>
                  {incident.reference} · {incident.title}
                </option>
              ))}
            </Select>
          </Field>
          {incidents.data && reportable.length === 0 ? (
            <p className="text-xs text-muted">
              No resolved incidents yet. Resolve an incident first, then generate its report.
            </p>
          ) : null}
          <Field label="Title" hint="Optional — a versioned default is used when blank.">
            <Input
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="Checkout API outage — 18 March"
              maxLength={200}
            />
          </Field>
          <ErrorNote error={generate.error} />
        </div>
      </Modal>
    </div>
  );
}
