import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScanJobDetail } from '@/lib/codeTypes';

const scansGet = vi.fn();

vi.mock('@/lib/api', () => ({
  api: {
    code: {
      scans: {
        get: (...args: unknown[]) => scansGet(...args),
        cancel: vi.fn(),
      },
    },
  },
}));

vi.mock('@/app/AuthProvider', () => ({
  useAuth: () => ({ can: () => true, status: 'authenticated', user: null }),
}));

import { CodeScanDetailPage } from '@/pages/CodeScanDetailPage';

function blockedJob(): ScanJobDetail {
  return {
    id: '11111111-1111-1111-1111-111111111111',
    repository_id: '22222222-2222-2222-2222-222222222222',
    repository_full_name: 'acme/payments-api',
    status: 'blocked',
    trigger: 'manual',
    execution_mode: 'sandbox',
    branch: 'main',
    commit_sha: null,
    requested_scanners: ['ruff'],
    progress: 0,
    attempts: 1,
    queued_at: new Date(Date.now() - 60_000).toISOString(),
    started_at: null,
    finished_at: null,
    blocked_reason: 'sandbox_not_configured',
    error: null,
    summary: {},
    is_demo: false,
    created_at: new Date(Date.now() - 60_000).toISOString(),
    requested_by: { id: 'u1', full_name: 'Ada Engineer', email: 'ada@example.com' },
    executions: [],
    findings_created: 0,
    findings_updated: 0,
  };
}

function runningJob(): ScanJobDetail {
  const job = blockedJob();
  return {
    ...job,
    status: 'running',
    blocked_reason: null,
    progress: 40,
    executions: [
      {
        id: 'e1',
        scanner: 'ruff',
        status: 'succeeded',
        exit_code: 0,
        duration_ms: 812,
        result_count: 4,
        error: null,
      },
    ],
  };
}

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/code/scans/${blockedJob().id}`]}>
        <Routes>
          <Route path="/code/scans/:scanId" element={<CodeScanDetailPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('CodeScanDetailPage', () => {
  beforeEach(() => {
    scansGet.mockReset();
  });

  it('shows a blocked scan as blocked, never as a fabricated success', async () => {
    scansGet.mockResolvedValue(blockedJob());
    renderPage();

    await waitFor(() => expect(screen.getByText(/Blocked: sandbox not configured/i)).toBeInTheDocument());
    expect(
      screen.getByText(/The job never ran; nothing was recorded as a scan result\./i),
    ).toBeInTheDocument();
    // No executions are claimed for a job that never started.
    expect(screen.getByText('No executions recorded')).toBeInTheDocument();
  });

  it('lists the executions the worker actually recorded', async () => {
    scansGet.mockResolvedValue(runningJob());
    renderPage();

    await waitFor(() => expect(screen.getAllByText('ruff').length).toBeGreaterThan(0));
    expect(screen.getByText('succeeded')).toBeInTheDocument();
    expect(screen.getByText('4')).toBeInTheDocument(); // result_count in the table
  });

  it('keeps the "waiting for a worker" notice for queued jobs only', async () => {
    const queued = { ...blockedJob(), status: 'queued', blocked_reason: null };
    scansGet.mockResolvedValue(queued);
    renderPage();

    await waitFor(() =>
      expect(screen.getByText(/waiting for a worker/i)).toBeInTheDocument(),
    );
    expect(screen.queryByText(/Blocked:/i)).not.toBeInTheDocument();
  });

  it('shows the cross-tenant empty state when the job cannot be read', async () => {
    scansGet.mockRejectedValue(new Error('Not found.'));
    renderPage();

    await waitFor(() => expect(screen.getByText('Scan unavailable')).toBeInTheDocument());
    expect(screen.getByText(/another organization/i)).toBeInTheDocument();
  });
});
