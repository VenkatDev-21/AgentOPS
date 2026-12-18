import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  AuditModule,
  AuditReportFinding,
  AuditReportResponse,
} from '@/lib/codeTypes';

const repositoriesList = vi.fn();
const auditReport = vi.fn();

vi.mock('@/lib/api', () => ({
  api: {
    code: {
      repositories: {
        list: (...args: unknown[]) => repositoriesList(...args),
      },
      auditReport: (...args: unknown[]) => auditReport(...args),
    },
  },
}));

import { CodeAuditReportPage } from '@/pages/CodeAuditReportPage';

const REPO_ID = '22222222-2222-2222-2222-222222222222';
const OTHER_REPO_ID = '33333333-3333-3333-3333-333333333333';
const CSP_FINDING_ID = '96927c2c-04ba-4b11-ab2c-14719b4f9a75';
const TARGET_SITE = 'https://app.acme.example/';

function finding(overrides: Partial<AuditReportFinding> = {}): AuditReportFinding {
  return {
    finding_id: '11111111-1111-1111-1111-111111111111',
    rule_id: 'TEST-001',
    title: 'Test finding',
    severity: 'low',
    confidence: 0.8,
    category: 'security_headers',
    status: 'open',
    scanner: 'website_health',
    kind: 'scanner',
    repository_full_name: 'acme/web-app',
    affected_layers: ['deployment'],
    primary_layer: 'deployment',
    location: '',
    file_path: '',
    start_line: null,
    end_line: null,
    evidence: {},
    description: 'Evidence-backed description.',
    business_impact: 'Business impact text.',
    false_positive_considerations: [],
    detection_source: 'Website audit',
    root_cause: 'Root cause text.',
    developer_instructions: [],
    recommended_remediation: 'Remediation text.',
    suggested_fix: null,
    validation_status: 'not_started',
    last_seen_at: '2026-12-05T10:00:00Z',
    ...overrides,
  };
}

const WEAK_CSP = finding({
  finding_id: CSP_FINDING_ID,
  rule_id: 'WEBSITE-WEAK-CSP',
  title: 'Weak Content-Security-Policy in deployed response',
  severity: 'low',
  confidence: 0.85,
  category: 'security_headers',
  affected_layers: ['deployment', 'frontend'],
  primary_layer: 'deployment',
  location: TARGET_SITE,
  evidence: { url: TARGET_SITE, weak_directives: ["'unsafe-inline'"] },
  description: 'The deployed response sends a CSP that allows unsafe-inline script.',
  business_impact:
    'Weak script directives reduce the browser’s defense against injected scripts.',
  false_positive_considerations: [
    'Confirm whether the CSP is controlled by the Vercel hosting configuration (e.g. vercel.json) rather than the backend security middleware.',
  ],
  detection_source: 'Website audit — deployed HTTP response headers',
  root_cause: 'The deployed Vercel response returns a CSP containing unsafe-inline.',
  developer_instructions: [
    'Inspect the Vercel hosting configuration (vercel.json headers or middleware).',
    'Remove unsafe-inline from script-src after migrating inline scripts.',
  ],
  recommended_remediation: 'Set the CSP at the hosting layer and redeploy.',
  validation_status: 'not_started',
});

const SQL_FINDING = finding({
  finding_id: '44444444-4444-4444-4444-444444444444',
  rule_id: 'B608',
  title: 'Possible SQL injection in orders route',
  severity: 'high',
  confidence: 0.9,
  category: 'security',
  scanner: 'bandit',
  affected_layers: ['backend', 'api', 'database'],
  primary_layer: 'backend',
  file_path: 'backend/app/api/routes/orders.py',
  start_line: 42,
  end_line: 42,
  evidence: { code: 'cursor.execute(f"SELECT * FROM orders WHERE id = {order_id}")' },
  description: 'SQL is built by string concatenation.',
  detection_source: 'Bandit static analysis (B608)',
  developer_instructions: ['Use parameterized queries.'],
  suggested_fix: [
    'diff --git a/backend/app/api/routes/orders.py b/backend/app/api/routes/orders.py',
    '--- a/backend/app/api/routes/orders.py',
    '+++ b/backend/app/api/routes/orders.py',
    '@@ -42,1 +42,1 @@',
    '-    cursor.execute(f"SELECT * FROM orders WHERE id = {order_id}")',
    '+    cursor.execute("SELECT * FROM orders WHERE id = %s", (order_id,))',
  ].join('\n'),
  validation_status: 'blocked',
});

const NO_LOCATION_FINDING = finding({
  finding_id: '55555555-5555-5555-5555-555555555555',
  rule_id: 'DEP-001',
  title: 'Outdated dependency detected by manifest scan',
  severity: 'medium',
  confidence: 0.7,
  category: 'dependencies',
  affected_layers: ['dependencies'],
  primary_layer: 'dependencies',
  file_path: '',
  location: '',
  evidence: {},
  description: 'A pinned dependency has a known advisory.',
});

const MODULES: AuditModule[] = [
  {
    key: 'deployment_configuration',
    name: 'Deployment & Configuration',
    description: 'Deployed headers, TLS and configuration exposure.',
    layer: 'deployment',
    status: 'supported',
    checks: [
      {
        key: 'website_audit',
        name: 'Website header & TLS audit',
        status: 'supported',
        mode: 'website_health',
        note: '',
      },
    ],
    scanners: ['website_health'],
    requirements: [],
    notes: '',
  },
  {
    key: 'backend_security',
    name: 'Backend Security & Quality',
    description: 'Server-side security and quality checks.',
    layer: 'backend',
    status: 'requires_configuration',
    checks: [
      {
        key: 'sandbox_backend',
        name: 'Sandboxed repository checks',
        status: 'requires_configuration',
        mode: 'sandbox',
        note: 'Requires an isolated sandbox runner.',
      },
    ],
    scanners: ['bandit', 'ruff'],
    requirements: ['Isolated sandbox runner'],
    notes: '',
  },
];

const MARKDOWN = [
  '# AgentOPS Audit Report',
  '',
  '## Executive summary',
  'Three persisted findings remain open for acme/web-app.',
  '',
  '## Findings by application layer',
  '- Deployment: 1',
].join('\n');

function report(overrides: Partial<AuditReportResponse> = {}): AuditReportResponse {
  return {
    generated_at: '2026-12-05T10:30:00Z',
    generated_by: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
    scope_repository_id: REPO_ID,
    scope_repository_full_name: 'acme/web-app',
    targets: ['acme/web-app'],
    executive_summary: 'Three persisted findings remain open for acme/web-app.',
    counts_by_severity: { low: 1, medium: 1, high: 1 },
    counts_by_layer: {
      deployment: 1,
      frontend: 1,
      backend: 1,
      api: 1,
      database: 1,
      dependencies: 1,
    },
    counts_by_status: { open: 3 },
    findings: [WEAK_CSP, SQL_FINDING, NO_LOCATION_FINDING],
    modules: MODULES,
    unsupported_checks: [
      'Backend Security & Quality: Sandboxed repository checks — requires_configuration',
      'Database Security & Configuration: Live database connectivity — unsupported',
    ],
    validation: {
      sandbox_available: false,
      sandbox_note:
        'No isolated sandbox runner is configured for this deployment. Patch validation is blocked until one is provisioned.',
      static_only_note:
        'No isolated sandbox runner is configured. Proposed fixes are static analysis output only and were not executed.',
      patches_total: 1,
      patches_blocked: 1,
      patches_passed: 0,
      patches_pending: 0,
    },
    recommendations: [
      'Remediate the deployed Content-Security-Policy at the hosting layer and redeploy.',
    ],
    residual_risks: [
      'No isolated sandbox runner is configured, so proposed patches were not executed or tested.',
      'AgentOPS never modifies the target repository automatically.',
    ],
    markdown: MARKDOWN,
    ...overrides,
  };
}

function emptyReport(): AuditReportResponse {
  return report({
    scope_repository_id: null,
    scope_repository_full_name: '',
    targets: [],
    executive_summary: 'No repositories or findings are recorded for this organization yet.',
    counts_by_severity: {},
    counts_by_layer: {},
    counts_by_status: {},
    findings: [],
    modules: [],
    unsupported_checks: [],
    validation: {
      sandbox_available: false,
      sandbox_note: 'No isolated sandbox runner is configured for this deployment.',
      static_only_note: '',
      patches_total: 0,
      patches_blocked: 0,
      patches_passed: 0,
      patches_pending: 0,
    },
    recommendations: [],
    residual_risks: [],
    markdown: '# AgentOPS Audit Report\n\nNo findings recorded for this scope.',
  });
}

function renderPage(entry = `/code/reports/audit?repository=${REPO_ID}`) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[entry]}>
        <Routes>
          <Route path="/code/reports/audit" element={<CodeAuditReportPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('CodeAuditReportPage', () => {
  beforeEach(() => {
    repositoriesList.mockReset();
    auditReport.mockReset();
    repositoriesList.mockResolvedValue({
      items: [
        { id: REPO_ID, full_name: 'acme/web-app', is_demo: false },
        { id: OTHER_REPO_ID, full_name: 'acme/payments-api', is_demo: false },
      ],
      total: 2,
      page: 1,
      page_size: 200,
      pages: 1,
    });
  });

  it('renders persisted findings with layers, evidenced locations and validation limits', async () => {
    auditReport.mockResolvedValue(report());
    renderPage();

    await waitFor(() =>
      expect(screen.getByText('Three persisted findings remain open for acme/web-app.')).toBeInTheDocument(),
    );

    expect(auditReport).toHaveBeenCalledWith(REPO_ID);
    expect(repositoriesList).toHaveBeenCalledWith({ page_size: 200 });

    // Executive summary and honest scope counting.
    expect(screen.getByText('3 findings in scope')).toBeInTheDocument();
    expect(screen.getByText('low · 1')).toBeInTheDocument();
    expect(screen.getByText('high · 1')).toBeInTheDocument();
    expect(screen.getAllByText('acme/web-app').length).toBeGreaterThanOrEqual(1);

    // Findings and their affected layers.
    const cspTitle = screen.getByText('Weak Content-Security-Policy in deployed response');
    expect(cspTitle).toBeInTheDocument();
    expect(cspTitle.closest('a')).toHaveAttribute('href', `/code/findings/${CSP_FINDING_ID}`);
    expect(screen.getByText('primary layer: Deployment')).toBeInTheDocument();
    expect(screen.getByText('primary layer: Backend')).toBeInTheDocument();
    expect(screen.getByText('primary layer: Dependencies')).toBeInTheDocument();
    expect(screen.getAllByText('Deployment').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Frontend').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Database').length).toBeGreaterThanOrEqual(1);

    // Locations come from stored evidence only; missing locations are never invented.
    expect(screen.getByText(TARGET_SITE)).toBeInTheDocument();
    expect(screen.getByText('backend/app/api/routes/orders.py:42')).toBeInTheDocument();
    expect(
      screen.getByText('No source location recorded — none was evidenced.'),
    ).toBeInTheDocument();

    // Evidence, business impact, false-positive notes and developer guidance.
    expect(screen.getByText('Evidence (2 fields)')).toBeInTheDocument();
    expect(screen.getByText(/"weak_directives"/)).toBeInTheDocument();
    expect(screen.getAllByText('Business impact').length).toBe(3);
    expect(screen.getByText(/Confirm whether the CSP is controlled by the Vercel hosting configuration/)).toBeInTheDocument();
    expect(screen.getByText(/Inspect the Vercel hosting configuration/)).toBeInTheDocument();
    expect(screen.getByText('Suggested fix')).toBeInTheDocument();
    expect(screen.getByText('validation: blocked')).toBeInTheDocument();
    expect(screen.getAllByText('validation: not started').length).toBe(2);
    expect(screen.getAllByText('Open AI investigation workspace →').length).toBe(3);

    // Validation is marked static-only/blocked, never as a passed test run.
    expect(screen.getByText(/No isolated sandbox runner is configured for this deployment\./)).toBeInTheDocument();
    expect(screen.getByText(/Proposed fixes are static analysis output only and were not executed\./)).toBeInTheDocument();
    expect(
      screen.getByText(/Validation results reflect persisted patch records only\./),
    ).toBeInTheDocument();

    // Unsupported checks are listed explicitly.
    expect(
      screen.getByText('Backend Security & Quality: Sandboxed repository checks — requires_configuration'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Database Security & Configuration: Live database connectivity — unsupported'),
    ).toBeInTheDocument();
    expect(screen.getByText(/1 check require additional configuration\./)).toBeInTheDocument();

    // Report actions and markdown view.
    expect(screen.getAllByText('Copy Markdown').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Download report.md')).toBeInTheDocument();
    expect(
      screen.getByText(`Show raw Markdown (${MARKDOWN.split('\n').length} lines)`),
    ).toBeInTheDocument();

    // Residual risks keep the no-auto-modification and no-sandbox caveats.
    expect(screen.getByText(/AgentOPS never modifies the target repository automatically\./)).toBeInTheDocument();
  });

  it('shows the empty scope without fabricating findings', async () => {
    auditReport.mockResolvedValue(emptyReport());
    renderPage('/code/reports/audit');

    await waitFor(() =>
      expect(screen.getByText('No findings recorded in this scope')).toBeInTheDocument(),
    );

    expect(auditReport).toHaveBeenCalledWith(undefined);
    expect(screen.getByText('0 findings in scope')).toBeInTheDocument();
    expect(
      screen.getByText('Nothing was fabricated to fill this report. Run a scan or static check first.'),
    ).toBeInTheDocument();
    // Severity and status panels both state that nothing was recorded.
    expect(screen.getAllByText('No findings recorded.').length).toBeGreaterThanOrEqual(2);
    expect(
      screen.getByText('No unsupported checks were recorded for the selected modules.'),
    ).toBeInTheDocument();
    expect(screen.getByText('No audit modules were recorded for this report.')).toBeInTheDocument();
    expect(screen.getByText('No recommendations were generated.')).toBeInTheDocument();
    expect(screen.getByText('No residual risks were recorded.')).toBeInTheDocument();
    expect(screen.queryByText('primary layer: Deployment')).not.toBeInTheDocument();
  });

  it('shows a failure state instead of a report when the API errors', async () => {
    auditReport.mockRejectedValue(new Error('Report unavailable for this organization.'));
    renderPage();

    await waitFor(() =>
      expect(screen.getByText('Report could not be generated')).toBeInTheDocument(),
    );

    expect(screen.getByText('Report unavailable for this organization.')).toBeInTheDocument();
    expect(screen.queryByText('Download report.md')).not.toBeInTheDocument();
    expect(screen.queryByText('Copy Markdown')).not.toBeInTheDocument();
  });

  it('re-queries the scoped report when the target repository changes', async () => {
    auditReport.mockResolvedValue(report());
    renderPage();

    await waitFor(() => expect(auditReport).toHaveBeenCalledWith(REPO_ID));
    await screen.findByRole('option', { name: 'acme/payments-api' });

    const select = screen.getByRole('combobox');
    fireEvent.change(select, { target: { value: OTHER_REPO_ID } });

    await waitFor(() => expect(auditReport).toHaveBeenCalledWith(OTHER_REPO_ID));
    const options = screen.getAllByRole('option');
    expect(options[0]).toHaveTextContent('All repositories in organization');
    expect(options[1]).toHaveTextContent('acme/web-app');
    expect(options[2]).toHaveTextContent('acme/payments-api');
  });
});
