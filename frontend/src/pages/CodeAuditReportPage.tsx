import { Link, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Download, FileText, ShieldAlert, ShieldCheck } from 'lucide-react';
import { api } from '@/lib/api';
import type { AuditModule, AuditReportFinding, AuditReportResponse } from '@/lib/codeTypes';
import { cx, formatDateTime, humanize } from '@/lib/format';
import {
  CopyButton,
  DiffViewer,
  KindTag,
  LayerTags,
  Location,
  SeverityBars,
  layerLabel,
} from '@/components/code';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  PageHeader,
  Select,
  SeverityBadge,
  Spinner,
  Stat,
  StatusBadge,
  Tag,
} from '@/components/ui';

const MODULE_STATUS_TONE: Record<string, string> = {
  supported: 'border-success/30 bg-success/10 text-success',
  partial: 'border-info/30 bg-info/10 text-info',
  requires_configuration: 'border-warning/30 bg-warning/10 text-warning',
  unsupported: 'border-line bg-elevated text-muted',
};

const CHECK_DOT: Record<string, string> = {
  supported: 'bg-success',
  requires_configuration: 'bg-warning',
  unsupported: 'bg-muted',
};

function downloadMarkdown(markdown: string, filename: string) {
  const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function LayerCounts({ counts }: { counts: Record<string, number> }) {
  const entries = Object.entries(counts)
    .filter(([, value]) => value > 0)
    .sort((a, b) => b[1] - a[1]);
  if (entries.length === 0) {
    return <p className="text-xs text-muted">No finding layers recorded.</p>;
  }
  const max = Math.max(...entries.map(([, value]) => value));
  return (
    <div className="space-y-1.5">
      {entries.map(([layer, value]) => (
        <div key={layer} className="flex items-center gap-2 text-[11.5px]">
          <span className="w-24 shrink-0 truncate text-sub">{layerLabel(layer)}</span>
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-elevated">
            <div
              className="h-full rounded-full bg-primary"
              style={{ width: `${Math.max(6, (value / max) * 100)}%` }}
            />
          </div>
          <span className="w-6 shrink-0 text-right font-medium text-ink">{value}</span>
        </div>
      ))}
    </div>
  );
}

function ModuleReportList({ modules }: { modules: AuditModule[] }) {
  if (modules.length === 0) {
    return <p className="text-xs text-muted">No audit modules were recorded for this report.</p>;
  }
  return (
    <ul className="divide-y divide-line/60">
      {modules.map((module) => {
        const unsupported = module.checks.filter((check) => check.status === 'unsupported');
        const configured = module.checks.filter((check) => check.status === 'requires_configuration');
        return (
          <li key={module.key} className="px-4 py-2.5 text-xs">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="font-medium text-ink">{module.name}</span>
              <span
                className={cx(
                  'inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide',
                  MODULE_STATUS_TONE[module.status] ?? MODULE_STATUS_TONE.unsupported,
                )}
              >
                {module.status.replace(/_/g, ' ')}
              </span>
              <LayerTags layers={[module.layer]} />
              <span className="ml-auto text-[11px] text-muted">
                {module.checks.length} check{module.checks.length === 1 ? '' : 's'}
              </span>
            </div>
            <ul className="mt-1.5 grid gap-x-4 gap-y-1 sm:grid-cols-2">
              {module.checks.map((check) => (
                <li key={check.key} className="flex items-start gap-1.5 text-[11px] text-sub">
                  <span
                    className={cx(
                      'mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full',
                      CHECK_DOT[check.status] ?? 'bg-muted',
                    )}
                  />
                  <span className="min-w-0">
                    {check.name}{' '}
                    <span className="text-muted">· {check.status.replace(/_/g, ' ')}</span>
                    {check.note ? (
                      <span className="block text-[10.5px] leading-snug text-muted">{check.note}</span>
                    ) : null}
                  </span>
                </li>
              ))}
            </ul>
            {unsupported.length + configured.length > 0 ? (
              <p className="mt-1 text-[10.5px] text-muted">
                {configured.length > 0
                  ? `${configured.length} check${configured.length === 1 ? '' : 's'} require additional configuration. `
                  : ''}
                {unsupported.length > 0
                  ? `${unsupported.length} check${unsupported.length === 1 ? ' is' : 's are'} unsupported on this deployment.`
                  : ''}
              </p>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

function ReportFindingCard({ finding }: { finding: AuditReportFinding }) {
  const hasFileLocation = Boolean(finding.file_path);
  return (
    <li className="px-4 py-3.5 text-xs">
      <div className="flex flex-wrap items-center gap-1.5">
        <SeverityBadge severity={finding.severity} />
        <Link
          to={`/code/findings/${finding.finding_id}`}
          className="text-[13px] font-medium text-ink hover:text-primary"
        >
          {finding.title}
        </Link>
        <KindTag kind={finding.kind} />
        <StatusBadge status={finding.status} />
        <span className="text-[11px] text-muted">
          confidence {Math.round(finding.confidence * 100)}%
        </span>
      </div>

      <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-muted">
        <span className="mono">{finding.rule_id}</span>
        <span className="mono">{finding.finding_id}</span>
        <span>· {humanize(finding.category)}</span>
        {finding.repository_full_name ? <span>· {finding.repository_full_name}</span> : null}
        {finding.last_seen_at ? <span>· last seen {formatDateTime(finding.last_seen_at)}</span> : null}
      </div>

      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        <LayerTags layers={finding.affected_layers} />
        {finding.primary_layer ? (
          <span className="text-[10.5px] text-muted">
            primary layer: {layerLabel(finding.primary_layer)}
          </span>
        ) : null}
      </div>

      <dl className="mt-2 grid gap-2 sm:grid-cols-2">
        <div>
          <dt className="text-[10px] uppercase tracking-[0.08em] text-muted">Location</dt>
          <dd className="mt-0.5">
            {hasFileLocation ? (
              <Location path={finding.file_path} line={finding.start_line} />
            ) : finding.location ? (
              <span className="mono break-all text-[11px] text-sub">{finding.location}</span>
            ) : (
              <span className="text-[11px] text-muted">
                No source location recorded — none was evidenced.
              </span>
            )}
            {hasFileLocation && finding.end_line && finding.start_line && finding.end_line !== finding.start_line ? (
              <span className="ml-1 text-[10.5px] text-muted">
                (lines {finding.start_line}–{finding.end_line})
              </span>
            ) : null}
          </dd>
        </div>
        <div>
          <dt className="text-[10px] uppercase tracking-[0.08em] text-muted">
            Detection source / scanner
          </dt>
          <dd className="mt-0.5 text-[11px] text-sub">
            {finding.detection_source || 'not recorded'}
            {finding.scanner ? <span className="ml-1.5 mono text-muted">{finding.scanner}</span> : null}
          </dd>
        </div>
      </dl>

      {finding.description ? (
        <p className="mt-2 leading-relaxed text-sub">{finding.description}</p>
      ) : null}

      {finding.business_impact ? (
        <div className="mt-2">
          <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Business impact</p>
          <p className="mt-0.5 leading-relaxed text-sub">{finding.business_impact}</p>
        </div>
      ) : null}

      {finding.false_positive_considerations.length > 0 ? (
        <div className="mt-2">
          <p className="text-[10px] uppercase tracking-[0.08em] text-muted">
            False-positive considerations
          </p>
          <ul className="mt-0.5 list-disc space-y-0.5 pl-4 text-[11px] leading-relaxed text-muted">
            {finding.false_positive_considerations.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {finding.root_cause ? (
        <div className="mt-2">
          <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Root cause</p>
          <p className="mt-0.5 leading-relaxed text-sub">{finding.root_cause}</p>
        </div>
      ) : null}

      {finding.developer_instructions.length > 0 ? (
        <div className="mt-2">
          <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Developer instructions</p>
          <ol className="mt-0.5 list-decimal space-y-0.5 pl-4 text-[11px] leading-relaxed text-sub">
            {finding.developer_instructions.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ol>
        </div>
      ) : null}

      {finding.recommended_remediation ? (
        <div className="mt-2">
          <p className="text-[10px] uppercase tracking-[0.08em] text-muted">Recommended remediation</p>
          <p className="mt-0.5 leading-relaxed text-sub">{finding.recommended_remediation}</p>
        </div>
      ) : null}

      {finding.suggested_fix ? (
        <div className="mt-2">
          <p className="mb-1 text-[10px] uppercase tracking-[0.08em] text-muted">Suggested fix</p>
          <DiffViewer diff={finding.suggested_fix} />
        </div>
      ) : null}

      {Object.keys(finding.evidence ?? {}).length > 0 ? (
        <details className="mt-2">
          <summary className="cursor-pointer text-[11px] font-medium text-primary">
            Evidence ({Object.keys(finding.evidence).length} field
            {Object.keys(finding.evidence).length === 1 ? '' : 's'})
          </summary>
          <pre className="mono mt-1 max-h-[260px] overflow-auto rounded-lg border border-line bg-bg/60 p-2.5 text-[11px] leading-relaxed text-sub">
            {JSON.stringify(finding.evidence, null, 2)}
          </pre>
        </details>
      ) : null}

      <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
        <Link
          to={`/code/findings/${finding.finding_id}`}
          className="font-medium text-primary hover:underline"
        >
          Open AI investigation workspace →
        </Link>
        <Tag>validation: {finding.validation_status.replace(/_/g, ' ')}</Tag>
      </div>
    </li>
  );
}

export function CodeAuditReportPage() {
  const [params, setParams] = useSearchParams();
  const repositoryId = params.get('repository') ?? '';

  const repositories = useQuery({
    queryKey: ['code-repositories', 'audit-report'],
    queryFn: () => api.code.repositories.list({ page_size: 200 }),
  });

  const report = useQuery<AuditReportResponse>({
    queryKey: ['code-audit-report', repositoryId],
    queryFn: () => api.code.auditReport(repositoryId || undefined),
  });

  const data = report.data;
  const setRepository = (value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set('repository', value);
    else next.delete('repository');
    setParams(next, { replace: true });
  };

  const filename = `agentops-audit-report-${repositoryId ? repositoryId.slice(0, 8) : 'organization'}.md`;

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Guided audit · Step 5"
        title="Final audit report"
        description="Generated from persisted findings, audit modules, patch records and deployment capabilities. Unsupported checks and blocked validation are listed explicitly instead of being omitted."
        actions={
          <>
            <Link
              to={repositoryId ? `/code/audit?repository=${repositoryId}` : '/code/audit'}
              className="btn-ghost"
            >
              Guided audit
            </Link>
            {data ? (
              <>
                <CopyButton
                  text={data.markdown}
                  label="Copy Markdown"
                  className="!px-3 !py-1.5 text-xs"
                />
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => downloadMarkdown(data.markdown, filename)}
                >
                  <Download className="h-4 w-4" />
                  Download report.md
                </button>
              </>
            ) : null}
          </>
        }
      />

      <Card className="mb-3">
        <CardHeader
          title="Report scope"
          subtitle="All repositories in your organization, or one audited target"
        />
        <div className="grid gap-3 px-4 pb-4 sm:grid-cols-2 xl:grid-cols-4">
          <Field label="Target scope" hint="Organization isolation is enforced server-side.">
            <Select value={repositoryId} onChange={(event) => setRepository(event.target.value)}>
              <option value="">All repositories in organization</option>
              {(repositories.data?.items ?? []).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.full_name}
                  {item.is_demo ? ' (demo)' : ''}
                </option>
              ))}
            </Select>
          </Field>
          {data ? (
            <>
              <Field label="Generated at">
                <p className="text-sm text-ink">{formatDateTime(data.generated_at)}</p>
              </Field>
              <Field label="Generated by">
                <p className="mono truncate text-xs text-sub" title={data.generated_by}>
                  {data.generated_by ? `${data.generated_by.slice(0, 8)}…` : 'system'}
                </p>
              </Field>
              <Field label="Scope">
                <p className="truncate text-sm text-ink" title={data.scope_repository_full_name}>
                  {data.scope_repository_full_name || 'Organization-wide'}
                </p>
              </Field>
            </>
          ) : null}
        </div>
        <ErrorNote error={repositories.error} />
      </Card>

      <ErrorNote error={report.error} />

      {report.isLoading ? (
        <Card>
          <div className="px-4 py-6">
            <Spinner label="Building report from persisted evidence" />
          </div>
        </Card>
      ) : data ? (
        <>
          {data.targets.length > 0 ? (
            <div className="mb-3 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
              <span>Targets in scope:</span>
              {data.targets.map((target) => (
                <span key={target} className="mono rounded border border-line bg-elevated px-1.5 py-0.5 text-[11px] text-sub">
                  {target}
                </span>
              ))}
            </div>
          ) : null}

          <Card className="mb-3">
            <CardHeader
              title="Executive summary"
              subtitle={`${data.findings.length} finding${data.findings.length === 1 ? '' : 's'} in scope`}
            />
            <div className="space-y-3 px-4 pb-4">
              <p className="whitespace-pre-line text-[13px] leading-relaxed text-sub">
                {data.executive_summary}
              </p>
              <div className="grid gap-3 lg:grid-cols-3">
                <div className="rounded-lg border border-line bg-bg/40 p-3">
                  <p className="mb-2 text-[10px] uppercase tracking-[0.08em] text-muted">
                    Findings by severity
                  </p>
                  <SeverityBars counts={data.counts_by_severity} />
                </div>
                <div className="rounded-lg border border-line bg-bg/40 p-3">
                  <p className="mb-2 text-[10px] uppercase tracking-[0.08em] text-muted">
                    Findings by application layer
                  </p>
                  <LayerCounts counts={data.counts_by_layer} />
                </div>
                <div className="rounded-lg border border-line bg-bg/40 p-3">
                  <p className="mb-2 text-[10px] uppercase tracking-[0.08em] text-muted">
                    Findings by status
                  </p>
                  {Object.keys(data.counts_by_status).length === 0 ? (
                    <p className="text-xs text-muted">No findings recorded.</p>
                  ) : (
                    <div className="flex flex-wrap gap-1.5">
                      {Object.entries(data.counts_by_status).map(([status, value]) => (
                        <span
                          key={status}
                          className="inline-flex items-center gap-1 rounded border border-line bg-elevated px-1.5 py-0.5 text-[11px] text-sub"
                        >
                          <StatusBadge status={status} /> {value}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          </Card>

          <div className="mb-3 grid gap-3 xl:grid-cols-[1.4fr_1fr]">
            <Card>
              <CardHeader
                title="Audit modules and checks"
                subtitle="What was selected, supported, blocked or unsupported for this report"
              />
              <ModuleReportList modules={data.modules} />
            </Card>

            <div className="space-y-3">
              <Card>
                <CardHeader
                  title="Validation & approval"
                  subtitle="No repository writes, branch pushes, PRs or deployments happen without explicit human approval"
                  action={
                    <Link to="/code/approvals" className="btn-ghost !px-2 !py-1 text-xs">
                      Patch approvals
                    </Link>
                  }
                />
                <div className="space-y-3 px-4 pb-4">
                  <div
                    className={cx(
                      'flex items-start gap-2 rounded-lg border px-3 py-2 text-[11.5px] leading-relaxed',
                      data.validation.sandbox_available
                        ? 'border-success/30 bg-success/5 text-success'
                        : 'border-warning/30 bg-warning/5 text-warning',
                    )}
                  >
                    {data.validation.sandbox_available ? (
                      <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />
                    ) : (
                      <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
                    )}
                    <span>{data.validation.sandbox_note}</span>
                  </div>
                  {data.validation.static_only_note ? (
                    <p className="rounded-lg border border-info/30 bg-info/5 px-3 py-2 text-[11.5px] leading-relaxed text-info">
                      {data.validation.static_only_note}
                    </p>
                  ) : null}
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    <Stat label="Patches" value={data.validation.patches_total} />
                    <Stat
                      label="Blocked"
                      value={data.validation.patches_blocked}
                      tone={data.validation.patches_blocked > 0 ? 'text-warning' : 'text-ink'}
                    />
                    <Stat
                      label="Passed"
                      value={data.validation.patches_passed}
                      tone={data.validation.patches_passed > 0 ? 'text-success' : 'text-ink'}
                    />
                    <Stat label="Pending" value={data.validation.patches_pending} />
                  </div>
                  <p className="text-[11px] leading-relaxed text-muted">
                    Validation results reflect persisted patch records only. Proposed fixes are
                    static analysis output and were not applied to any repository.
                  </p>
                </div>
              </Card>

              <Card>
                <CardHeader
                  title="Unsupported checks"
                  subtitle="Checks that could not run on this deployment"
                />
                <div className="px-4 pb-4">
                  {data.unsupported_checks.length === 0 ? (
                    <p className="text-xs text-success">
                      No unsupported checks were recorded for the selected modules.
                    </p>
                  ) : (
                    <ul className="list-disc space-y-1 pl-4 text-[11.5px] leading-relaxed text-warning">
                      {data.unsupported_checks.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </Card>
            </div>
          </div>

          <Card className="mb-3">
            <CardHeader
              title="Findings in detail"
              subtitle="Evidence, root cause, developer instructions, suggested fixes and validation status"
            />
            {data.findings.length === 0 ? (
              <EmptyState
                icon={<ShieldAlert className="h-7 w-7" />}
                title="No findings recorded in this scope"
                description="Nothing was fabricated to fill this report. Run a scan or static check first."
              />
            ) : (
              <ul className="divide-y divide-line/60">
                {data.findings.map((finding) => (
                  <ReportFindingCard key={finding.finding_id} finding={finding} />
                ))}
              </ul>
            )}
          </Card>

          <div className="mb-3 grid gap-3 xl:grid-cols-2">
            <Card>
              <CardHeader title="Recommendations" />
              <div className="px-4 pb-4">
                {data.recommendations.length === 0 ? (
                  <p className="text-xs text-muted">No recommendations were generated.</p>
                ) : (
                  <ol className="list-decimal space-y-1 pl-4 text-[12px] leading-relaxed text-sub">
                    {data.recommendations.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ol>
                )}
              </div>
            </Card>
            <Card>
              <CardHeader title="Residual risks" />
              <div className="px-4 pb-4">
                {data.residual_risks.length === 0 ? (
                  <p className="text-xs text-muted">No residual risks were recorded.</p>
                ) : (
                  <ul className="list-disc space-y-1 pl-4 text-[12px] leading-relaxed text-warning">
                    {data.residual_risks.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                )}
              </div>
            </Card>
          </div>

          <Card>
            <CardHeader
              title="Markdown output"
              subtitle="The same report as downloadable Markdown"
              action={
                <CopyButton text={data.markdown} label="Copy Markdown" />
              }
            />
            <details className="px-4 pb-4">
              <summary className="cursor-pointer text-[11.5px] font-medium text-primary">
                Show raw Markdown ({data.markdown.split('\n').length} lines)
              </summary>
              <pre className="mono mt-2 max-h-[520px] overflow-auto rounded-lg border border-line bg-bg/60 p-3 text-[11px] leading-relaxed whitespace-pre-wrap text-sub">
                {data.markdown}
              </pre>
            </details>
          </Card>
        </>
      ) : (
        <EmptyState
          icon={<FileText className="h-7 w-7" />}
          title="Report could not be generated"
          description="Check the error above and try again. The report only includes persisted findings and evidence."
        />
      )}
    </div>
  );
}
