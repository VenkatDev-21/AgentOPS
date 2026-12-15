import { useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowDownWideNarrow,
  FileUp,
  Filter,
  Search,
  ShieldAlert,
  TerminalSquare,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import { api } from '@/lib/api';
import { formatBytes, formatDateTime, formatNumber, humanize, relativeTime } from '@/lib/format';
import type { LogEvent, LogSource } from '@/lib/types';
import { useAuth } from '@/app/AuthProvider';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  LevelBadge,
  Modal,
  PageHeader,
  Pagination,
  Select,
  Spinner,
  Stat,
  StatusBadge,
  Tag,
} from '@/components/ui';

const LEVELS = ['error', 'warn', 'info', 'debug', 'trace'];
const ACCEPT = '.txt,.log,.json,.csv';

export function LogsPage() {
  const queryClient = useQueryClient();
  const { can } = useAuth();
  const fileInput = useRef<HTMLInputElement>(null);

  const [file, setFile] = useState<File | null>(null);
  const [sourceName, setSourceName] = useState('');
  const [uploadService, setUploadService] = useState('');
  const [q, setQ] = useState('');
  const [level, setLevel] = useState('');
  const [service, setService] = useState('');
  const [order, setOrder] = useState<'asc' | 'desc'>('desc');
  const [page, setPage] = useState(1);
  const [pendingDelete, setPendingDelete] = useState<LogSource | null>(null);

  const stats = useQuery({ queryKey: ['log-stats'], queryFn: api.logs.stats });
  const services = useQuery({ queryKey: ['log-services'], queryFn: api.logs.services });
  const sources = useQuery({
    queryKey: ['log-sources'],
    queryFn: () => api.logs.sources({ page_size: 50 }),
  });
  const servicesCatalog = useQuery({
    queryKey: ['services', 'options'],
    queryFn: () => api.services.list({ page_size: 200 }),
  });
  const events = useQuery({
    queryKey: ['log-events', q, level, service, order, page],
    queryFn: () =>
      api.logs.events({
        q: q.trim() || undefined,
        level: level ? [level] : undefined,
        service_name: service || undefined,
        order,
        page,
        page_size: 25,
      }),
    refetchInterval: 30_000,
  });

  const errorCount = useMemo(
    () =>
      (stats.data?.by_level.error ?? 0) +
      (stats.data?.by_level.critical ?? 0) +
      (stats.data?.by_level.fatal ?? 0),
    [stats.data],
  );
  const warnCount = useMemo(
    () => (stats.data?.by_level.warn ?? 0) + (stats.data?.by_level.warning ?? 0),
    [stats.data],
  );

  const upload = useMutation({
    mutationFn: () =>
      api.logs.upload(file as File, {
        name: sourceName.trim() || undefined,
        serviceName: uploadService || undefined,
      }),
    onSuccess: () => {
      setFile(null);
      setSourceName('');
      setUploadService('');
      if (fileInput.current) fileInput.current.value = '';
      void queryClient.invalidateQueries({ queryKey: ['log-sources'] });
      void queryClient.invalidateQueries({ queryKey: ['log-stats'] });
      void queryClient.invalidateQueries({ queryKey: ['log-events'] });
      void queryClient.invalidateQueries({ queryKey: ['log-services'] });
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] });
    },
  });

  const removeSource = useMutation({
    mutationFn: (id: string) => api.logs.removeSource(id),
    onSuccess: () => {
      setPendingDelete(null);
      void queryClient.invalidateQueries({ queryKey: ['log-sources'] });
      void queryClient.invalidateQueries({ queryKey: ['log-stats'] });
      void queryClient.invalidateQueries({ queryKey: ['log-events'] });
      void queryClient.invalidateQueries({ queryKey: ['log-services'] });
    },
  });

  const redactions = upload.data ? Object.entries(upload.data.redaction_counts) : [];
  const redactionTotal = redactions.reduce((sum, [, count]) => sum + count, 0);

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Log ingestion"
        title="Logs"
        description="Upload plain text, JSON or CSV logs. Secrets are redacted before storage, every event is fingerprinted, and the agents only ever read what is indexed here."
        actions={
          <span className="chip border-line bg-elevated text-sub">
            <ShieldAlert className="h-3 w-3" />
            redaction runs before persistence
          </span>
        }
      />

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          label="Events indexed"
          value={formatNumber(stats.data?.total_events ?? 0)}
          hint={`${sources.data?.total ?? 0} source${(sources.data?.total ?? 0) === 1 ? '' : 's'}`}
          icon={<TerminalSquare className="h-4 w-4" />}
        />
        <Stat
          label="Errors"
          value={formatNumber(errorCount)}
          tone={errorCount > 0 ? 'text-critical' : 'text-ink'}
          hint="error, critical and fatal"
        />
        <Stat
          label="Warnings"
          value={formatNumber(warnCount)}
          tone={warnCount > 0 ? 'text-warning' : 'text-ink'}
          hint="warn and warning levels"
        />
        <Stat
          label="Services seen"
          value={formatNumber(services.data?.length ?? 0)}
          hint="distinct service names in logs"
        />
      </div>

      <div className="mb-4 grid gap-4 xl:grid-cols-[1fr_1.25fr]">
        <Card>
          <CardHeader
            title="Upload a log file"
            subtitle="TXT, LOG, JSON or CSV · max upload size is enforced server-side"
            action={<FileUp className="h-4 w-4 text-muted" />}
          />
          <div className="space-y-3 px-5 py-4">
            <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-line bg-bg/40 px-4 py-6 text-center transition-colors hover:border-primary/40">
              <UploadCloud className="h-6 w-6 text-muted" />
              <span className="text-sm text-ink">
                {file ? file.name : 'Choose a log file'}
              </span>
              <span className="text-[11px] text-muted">
                {file ? formatBytes(file.size) : 'Nothing leaves your browser until you press upload'}
              </span>
              <input
                ref={fileInput}
                type="file"
                accept={ACCEPT}
                className="sr-only"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
            </label>

            <Field label="Source name" hint="Optional — defaults to the filename.">
              <Input
                placeholder="checkout-api · production"
                value={sourceName}
                onChange={(event) => setSourceName(event.target.value)}
                maxLength={200}
              />
            </Field>

            <Field
              label="Service"
              hint="Tagged on every line that has no service field, so investigations can find these logs."
            >
              <Select
                value={uploadService}
                onChange={(event) => setUploadService(event.target.value)}
                aria-label="Service these logs belong to"
              >
                <option value="">Not specified</option>
                {(servicesCatalog.data?.items ?? []).map((service) => (
                  <option key={service.id} value={service.name}>
                    {service.name}
                  </option>
                ))}
              </Select>
            </Field>

            <div className="flex items-center gap-2">
              <Button
                onClick={() => upload.mutate()}
                loading={upload.isPending}
                disabled={!file || !can('engineer')}
              >
                <UploadCloud className="h-4 w-4" />
                Ingest
              </Button>
              <span className="text-[11px] text-muted">
                {can('engineer') ? 'Parsed, redacted and indexed immediately.' : 'Your role cannot upload logs.'}
              </span>
            </div>

            <ErrorNote error={upload.error} />

            {upload.data ? (
              <div className="rounded-lg border border-success/30 bg-success/10 px-3 py-2 text-xs text-success">
                <p className="font-medium">
                  {upload.data.filename} accepted · {upload.data.source.parsed_count} of{' '}
                  {upload.data.source.event_count} lines parsed
                </p>
                <p className="mt-0.5 text-success/80">
                  {redactionTotal} secret{redactionTotal === 1 ? '' : 's'} redacted
                  {upload.data.truncated ? ' · the file was truncated to the size limit' : ''}
                </p>
                {redactions.length > 0 ? (
                  <ul className="mt-1 flex flex-wrap gap-1.5">
                    {redactions.map(([kind, count]) => (
                      <li key={kind} className="rounded border border-success/30 px-1.5 py-0.5 text-[11px]">
                        {humanize(kind)} × {count}
                      </li>
                    ))}
                  </ul>
                ) : null}
                {upload.data.source.skipped_count > 0 ? (
                  <p className="mt-1 text-warning">
                    {upload.data.source.skipped_count} line
                    {upload.data.source.skipped_count === 1 ? '' : 's'} skipped as unparseable.
                  </p>
                ) : null}
              </div>
            ) : null}
          </div>
        </Card>

        <Card>
          <CardHeader
            title="Ingested sources"
            subtitle="Deleting a source also deletes its events"
            action={<Tag>{(sources.data?.total ?? 0).toString()} total</Tag>}
          />
          <ErrorNote error={sources.error} />
          {sources.isLoading ? (
            <div className="px-5 py-6">
              <Spinner label="Loading sources" />
            </div>
          ) : sources.data && sources.data.items.length > 0 ? (
            <div className="max-h-[420px] overflow-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Source</th>
                    <th>Status</th>
                    <th className="text-right">Events</th>
                    <th className="text-right">Size</th>
                    <th>Ingested</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {sources.data.items.map((source) => (
                    <tr key={source.id}>
                      <td>
                        <p className="truncate text-sm text-ink">{source.name}</p>
                        <p className="text-[11px] text-muted">
                          {source.file_format.toUpperCase()}
                          {source.original_filename ? ` · ${source.original_filename}` : ''}
                        </p>
                      </td>
                      <td>
                        <StatusBadge status={source.status} />
                        {source.error_message ? (
                          <p className="mt-0.5 max-w-[180px] truncate text-[10px] text-critical">
                            {source.error_message}
                          </p>
                        ) : null}
                      </td>
                      <td className="text-right text-xs">
                        {formatNumber(source.parsed_count)}
                        <span className="text-muted"> / {formatNumber(source.event_count)}</span>
                      </td>
                      <td className="text-right text-xs text-muted">{formatBytes(source.size_bytes)}</td>
                      <td className="text-xs text-muted">{relativeTime(source.created_at)}</td>
                      <td className="text-right">
                        {can('admin') ? (
                          <button
                            type="button"
                            aria-label={`Delete ${source.name}`}
                            className="rounded-md p-1 text-muted transition-colors hover:bg-critical/10 hover:text-critical"
                            onClick={() => setPendingDelete(source)}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyState
              icon={<TerminalSquare className="h-8 w-8" />}
              title="No logs ingested yet"
              description="Upload a log file to give the investigation agents something to read."
            />
          )}
        </Card>
      </div>

      <Card>
        <CardHeader
          title="Search events"
          subtitle="Full-text over messages, filterable by level, service and direction"
          action={
            <Button
              variant="ghost"
              className="!px-2 !py-1"
              onClick={() => setOrder((current) => (current === 'desc' ? 'asc' : 'desc'))}
              title="Toggle sort direction"
            >
              <ArrowDownWideNarrow className="h-3.5 w-3.5" />
              {order === 'desc' ? 'Newest first' : 'Oldest first'}
            </Button>
          }
        />

        <div className="grid gap-2 border-b border-line px-5 py-3 sm:grid-cols-[1.6fr_0.8fr_0.9fr_auto]">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
            <Input
              className="!pl-8"
              placeholder="Search messages, request ids, hostnames…"
              value={q}
              onChange={(event) => {
                setQ(event.target.value);
                setPage(1);
              }}
            />
          </div>
          <Select
            value={level}
            onChange={(event) => {
              setLevel(event.target.value);
              setPage(1);
            }}
            aria-label="Filter by level"
          >
            <option value="">All levels</option>
            {LEVELS.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </Select>
          <Select
            value={service}
            onChange={(event) => {
              setService(event.target.value);
              setPage(1);
            }}
            aria-label="Filter by service"
          >
            <option value="">All services</option>
            {(services.data ?? []).map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </Select>
          <Button
            variant="subtle"
            onClick={() => {
              setQ('');
              setLevel('');
              setService('');
              setPage(1);
            }}
            disabled={!q && !level && !service}
          >
            <Filter className="h-3.5 w-3.5" />
            Reset
          </Button>
        </div>

        <ErrorNote error={events.error} />

        {events.isLoading ? (
          <div className="py-14">
            <Spinner label="Searching logs" />
          </div>
        ) : events.data && events.data.items.length > 0 ? (
          <>
            <ul className="divide-y divide-line/60">
              {events.data.items.map((event) => (
                <LogRow key={event.id} event={event} />
              ))}
            </ul>
            <Pagination
              page={events.data.page}
              pages={events.data.pages}
              total={events.data.total}
              onChange={setPage}
            />
          </>
        ) : (
          <EmptyState
            icon={<TerminalSquare className="h-8 w-8" />}
            title="No events match this filter"
            description="Try a broader query or clear the level and service filters."
          />
        )}
      </Card>

      <Modal
        open={pendingDelete !== null}
        onClose={() => setPendingDelete(null)}
        title="Delete log source"
        description="This removes the source and every event parsed from it. The action is audited and cannot be undone."
        footer={
          <>
            <Button variant="ghost" onClick={() => setPendingDelete(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={removeSource.isPending}
              onClick={() => pendingDelete && removeSource.mutate(pendingDelete.id)}
            >
              <Trash2 className="h-4 w-4" />
              Delete source
            </Button>
          </>
        }
      >
        <p className="text-sm text-sub">
          {pendingDelete?.name} ·{' '}
          {formatNumber(pendingDelete?.event_count ?? 0)} events ·{' '}
          {formatBytes(pendingDelete?.size_bytes ?? 0)}
        </p>
        <ErrorNote error={removeSource.error} />
      </Modal>
    </div>
  );
}

function LogRow({ event }: { event: LogEvent }) {
  const extraKeys = Object.keys(event.extra ?? {});
  return (
    <li className="px-5 py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="mono text-[11px] text-muted">{formatDateTime(event.timestamp)}</span>
        <LevelBadge level={event.level} />
        {event.service_name ? (
          <span className="text-[11px] font-medium text-sub">{event.service_name}</span>
        ) : null}
        {event.hostname ? <Tag>{event.hostname}</Tag> : null}
        {event.is_sample ? <Tag>sample</Tag> : null}
        <span className="ml-auto flex flex-wrap items-center gap-2 text-[10px] text-muted">
          {event.correlation_id ? <span className="mono">corr {event.correlation_id.slice(0, 12)}</span> : null}
          <span>{event.source}</span>
        </span>
      </div>
      <p className="mono mt-1 whitespace-pre-wrap break-words text-xs leading-relaxed text-sub">
        {event.message}
      </p>
      {extraKeys.length > 0 ? (
        <details className="mt-1">
          <summary className="cursor-pointer text-[10px] text-muted hover:text-sub">
            {extraKeys.length} structured field{extraKeys.length === 1 ? '' : 's'}
          </summary>
          <pre className="mono mt-1 overflow-x-auto rounded border border-line bg-bg/70 p-2 text-[10px] text-muted">
            {JSON.stringify(event.extra, null, 2)}
          </pre>
        </details>
      ) : null}
    </li>
  );
}
