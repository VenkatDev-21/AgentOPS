import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckSquare, ShieldAlert, Search, Square, X } from 'lucide-react';
import { api } from '@/lib/api';
import type { FindingSummary } from '@/lib/codeTypes';
import { humanize, relativeTime } from '@/lib/format';
import { useAuth } from '@/app/AuthProvider';
import { DemoBadge, KindTag, LAYER_OPTIONS, LayerTags, Location, RepoLink } from '@/components/code';
import {
  Button,
  Card,
  EmptyState,
  ErrorNote,
  Input,
  PageHeader,
  Pagination,
  Select,
  SeverityBadge,
  Spinner,
  StatusBadge,
  Tag,
} from '@/components/ui';

const SEVERITIES = ['critical', 'high', 'medium', 'low', 'info'];
const STATUSES = ['open', 'triaged', 'in_progress', 'fixed', 'false_positive', 'wont_fix', 'duplicate'];
const KINDS = ['scanner', 'ai_hypothesis', 'manual'];
const BULK_TARGETS = ['triaged', 'in_progress', 'fixed', 'false_positive', 'wont_fix'];
const BASE_CATEGORIES = [
  'availability',
  'dependencies',
  'links',
  'lint',
  'quality',
  'security',
  'security_headers',
  'tests',
  'tls',
  'types',
];

/**
 * Findings explorer (`/code/findings`).
 *
 * Every finding is a scanner result or an explicitly labelled AI hypothesis; the
 * `synthetic` badge marks rows produced by demo fixtures. Selection drives the
 * bulk endpoint, which enforces the same lifecycle rules as the single update.
 */
export function CodeFindingsPage() {
  const { can } = useAuth();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get('q') ?? '');
  const [repositoryId, setRepositoryId] = useState(params.get('repository') ?? '');
  const [severity, setSeverity] = useState('');
  const [status, setStatus] = useState('');
  const [scanner, setScanner] = useState('');
  const [layer, setLayer] = useState('');
  const [category, setCategory] = useState('');
  const [kind, setKind] = useState(params.get('kind') ?? '');
  const [openOnly, setOpenOnly] = useState(true);
  const [sort, setSort] = useState<'newest' | 'oldest' | 'severity'>('severity');
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkStatus, setBulkStatus] = useState('triaged');

  useEffect(() => {
    const next = new URLSearchParams();
    if (q.trim()) next.set('q', q.trim());
    if (repositoryId) next.set('repository', repositoryId);
    setParams(next, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, repositoryId]);

  const repositories = useQuery({
    queryKey: ['code-repositories', 'picker'],
    queryFn: () => api.code.repositories.list({ page_size: 200 }),
  });

  const findings = useQuery({
    queryKey: [
      'code-findings',
      q,
      repositoryId,
      severity,
      status,
      scanner,
      layer,
      category,
      kind,
      openOnly,
      sort,
      page,
    ],
    queryFn: () =>
      api.code.findings.list({
        q: q.trim() || undefined,
        repository_id: repositoryId || undefined,
        severity: severity || undefined,
        status: status || undefined,
        scanner: scanner || undefined,
        layer: layer || undefined,
        category: category || undefined,
        kind: kind || undefined,
        open_only: openOnly,
        sort,
        page,
        page_size: 25,
      }),
  });

  const bulk = useMutation({
    mutationFn: () =>
      api.code.findings.bulk({
        finding_ids: Array.from(selected),
        status: bulkStatus,
      }),
    onSuccess: () => {
      setSelected(new Set());
      void queryClient.invalidateQueries({ queryKey: ['code-findings'] });
      void queryClient.invalidateQueries({ queryKey: ['code-summary'] });
    },
  });

  const items = findings.data?.items ?? [];
  const scanners = useMemo(
    () => Array.from(new Set(items.map((item) => item.scanner))).sort(),
    [items],
  );
  const categories = useMemo(
    () =>
      Array.from(
        new Set([...BASE_CATEGORIES, ...items.map((item) => item.category).filter(Boolean)]),
      ).sort(),
    [items],
  );
  const allSelected = items.length > 0 && items.every((item) => selected.has(item.id));

  const toggle = (id: string) =>
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const resetFilters = () => {
    setQ('');
    setRepositoryId('');
    setSeverity('');
    setStatus('');
    setScanner('');
    setLayer('');
    setCategory('');
    setKind('');
    setOpenOnly(true);
    setSort('severity');
    setPage(1);
    setSelected(new Set());
  };

  const filterActive =
    Boolean(q || repositoryId || severity || status || scanner || layer || category || kind) ||
    !openOnly;

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Code intelligence"
        title="Findings explorer"
        description="Every finding carries its scanner, rule id, location and lifecycle state. AI hypotheses are labelled as such and never presented as scanner output."
        actions={
          <Link to="/code/investigations" className="btn-ghost">
            <ShieldAlert className="h-4 w-4" />
            Investigations
          </Link>
        }
      />

      <Card className="mb-3">
        <div className="grid gap-2 px-4 py-3 lg:grid-cols-12">
          <div className="relative lg:col-span-4">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
            <Input
              className="!pl-8"
              placeholder="Search title, rule, file or description…"
              value={q}
              onChange={(event) => {
                setQ(event.target.value);
                setPage(1);
              }}
            />
          </div>
          <Select
            className="lg:col-span-3"
            value={repositoryId}
            aria-label="Repository"
            onChange={(event) => {
              setRepositoryId(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All repositories</option>
            {(repositories.data?.items ?? []).map((repository) => (
              <option key={repository.id} value={repository.id}>
                {repository.full_name}
              </option>
            ))}
          </Select>
          <Select
            className="lg:col-span-2"
            value={severity}
            aria-label="Severity"
            onChange={(event) => {
              setSeverity(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All severities</option>
            {SEVERITIES.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </Select>
          <Select
            className="lg:col-span-3"
            value={status}
            aria-label="Status"
            onChange={(event) => {
              setStatus(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All statuses</option>
            {STATUSES.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </Select>
          <Select
            className="lg:col-span-2"
            value={layer}
            aria-label="Affected layer"
            onChange={(event) => {
              setLayer(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All layers</option>
            {LAYER_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </Select>
          <Select
            className="lg:col-span-2"
            value={category}
            aria-label="Category"
            onChange={(event) => {
              setCategory(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All categories</option>
            {categories.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </Select>

          <Select
            className="lg:col-span-2"
            value={scanner}
            aria-label="Scanner"
            onChange={(event) => {
              setScanner(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All scanners</option>
            {scanners.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </Select>
          <Select
            className="lg:col-span-2"
            value={kind}
            aria-label="Kind"
            onChange={(event) => {
              setKind(event.target.value);
              setPage(1);
            }}
          >
            <option value="">Any kind</option>
            {KINDS.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </Select>
          <Select
            className="lg:col-span-2"
            value={sort}
            aria-label="Sort"
            onChange={(event) => setSort(event.target.value as 'newest' | 'oldest' | 'severity')}
          >
            <option value="severity">Severity first</option>
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
          </Select>
          <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-line px-2.5 text-xs text-sub lg:col-span-2">
            <input
              type="checkbox"
              className="h-3.5 w-3.5 accent-[var(--accent)]"
              checked={openOnly}
              onChange={(event) => {
                setOpenOnly(event.target.checked);
                setPage(1);
              }}
            />
            Open only
          </label>
          <div className="flex items-center justify-end lg:col-span-12">
            <Button variant="subtle" onClick={resetFilters} disabled={!filterActive}>
              <X className="h-3.5 w-3.5" />
              Reset filters
            </Button>
          </div>
        </div>
      </Card>

      {selected.size > 0 && can('engineer') ? (
        <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-2">
          <span className="text-xs text-ink">{selected.size} selected</span>
          <Select
            className="!w-auto !py-1 text-xs"
            value={bulkStatus}
            aria-label="Bulk status"
            onChange={(event) => setBulkStatus(event.target.value)}
          >
            {BULK_TARGETS.map((value) => (
              <option key={value} value={value}>
                Set {humanize(value)}
              </option>
            ))}
          </Select>
          <Button className="!px-2 !py-1 text-xs" loading={bulk.isPending} onClick={() => bulk.mutate()}>
            Apply to {selected.size}
          </Button>
          <Button
            variant="ghost"
            className="!px-2 !py-1 text-xs"
            onClick={() => setSelected(new Set())}
          >
            Clear selection
          </Button>
          {bulk.data ? (
            <span className="text-[11px] text-muted">
              {bulk.data.updated} updated · {bulk.data.skipped} skipped by the lifecycle rules
            </span>
          ) : null}
        </div>
      ) : null}

      <ErrorNote error={findings.error} />
      <ErrorNote error={bulk.error} />

      {findings.isLoading ? (
        <div className="py-16">
          <Spinner label="Loading findings" />
        </div>
      ) : findings.data && items.length > 0 ? (
        <Card>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1000px] text-sm">
              <thead>
                <tr className="border-b border-line text-left text-[10px] uppercase tracking-[0.1em] text-muted">
                  <th className="w-8 px-3 py-2">
                    <button
                      type="button"
                      aria-label={allSelected ? 'Clear selection' : 'Select all on page'}
                      className="text-muted hover:text-ink"
                      onClick={() =>
                        setSelected(
                          allSelected ? new Set() : new Set(items.map((item) => item.id)),
                        )
                      }
                    >
                      {allSelected ? <CheckSquare className="h-3.5 w-3.5" /> : <Square className="h-3.5 w-3.5" />}
                    </button>
                  </th>
                  <th className="px-3 py-2 font-medium">Finding</th>
                  <th className="px-3 py-2 font-medium">Location</th>
                  <th className="px-3 py-2 font-medium">Severity</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-3 py-2 font-medium">Seen</th>
                  <th className="px-3 py-2 font-medium">Repository</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60">
                {items.map((finding: FindingSummary) => (
                  <tr key={finding.id} className="align-top hover:bg-elevated/40">
                    <td className="px-3 py-2.5">
                      <input
                        type="checkbox"
                        aria-label={`Select ${finding.title}`}
                        className="h-3.5 w-3.5 accent-[var(--accent)]"
                        checked={selected.has(finding.id)}
                        onChange={() => toggle(finding.id)}
                      />
                    </td>
                    <td className="px-3 py-2.5">
                      <Link
                        to={`/code/findings/${finding.id}`}
                        className="flex items-center gap-1.5 font-medium text-ink hover:text-primary"
                      >
                        <SeverityBadge severity={finding.severity} />
                        <span className="line-clamp-1">{finding.title}</span>
                        {finding.is_demo ? <DemoBadge /> : null}
                      </Link>
                      <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
                        <span className="mono">{finding.rule_id}</span>
                        <span>·</span>
                        <span>{finding.scanner}</span>
                        <span>·</span>
                        <KindTag kind={finding.kind} />
                        <span>·</span>
                        <span>confidence {Math.round(finding.confidence * 100)}%</span>
                      </p>
                      {finding.affected_layers && finding.affected_layers.length > 0 ? (
                        <div className="mt-1">
                          <LayerTags layers={finding.affected_layers} />
                        </div>
                      ) : null}
                    </td>
                    <td className="px-3 py-2.5">
                      <Location path={finding.file_path} line={finding.start_line} />
                    </td>
                    <td className="px-3 py-2.5">
                      <SeverityBadge severity={finding.severity} />
                    </td>
                    <td className="px-3 py-2.5">
                      <StatusBadge status={finding.status} />
                    </td>
                    <td className="px-3 py-2.5 text-[11px] text-sub">
                      {finding.occurrence_count}×
                      <p className="text-muted">{relativeTime(finding.last_seen_at)}</p>
                    </td>
                    <td className="px-3 py-2.5">
                      <RepoLink
                        repositoryId={finding.repository_id}
                        fullName={finding.repository_full_name}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={findings.data.page}
            pages={findings.data.pages}
            total={findings.data.total}
            onChange={setPage}
          />
        </Card>
      ) : (
        <Card>
          <EmptyState
            icon={<ShieldAlert className="h-8 w-8" />}
            title={filterActive ? 'No findings match these filters' : 'No findings recorded'}
            description={
              filterActive
                ? 'Widen the filters, or clear them to see every finding in the organization.'
                : 'Run a scan on a demo repository to replay recorded scanner output, or configure a sandbox for real scans.'
            }
            action={
              <Link to="/code/scans/new" className="btn-primary">
                Open scan center
              </Link>
            }
          />
        </Card>
      )}

      {items.length > 0 ? (
        <p className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted">
          <Tag>{items.length} on this page</Tag>
          {Object.entries(
            items.reduce<Record<string, number>>((acc, item) => {
              acc[item.severity] = (acc[item.severity] ?? 0) + 1;
              return acc;
            }, {}),
          ).map(([key, value]) => (
            <span key={key} className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-elevated" />
              {key}: {value}
            </span>
          ))}
          <span>Counts describe this page only; totals come from the paginator.</span>
        </p>
      ) : null}
    </div>
  );
}
