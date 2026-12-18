import type { ReactElement } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { pricingStatusLabel } from '@/lib/format';
import type { AuditSummary, LLMUsage, UsageSummary } from '@/lib/types';

const mocks = vi.hoisted(() => ({
  summary: vi.fn(),
  usageSummary: vi.fn(),
  events: vi.fn(),
  usage: vi.fn(),
  can: vi.fn<(role: string) => boolean>(),
}));

vi.mock('@/app/AuthProvider', () => ({
  useAuth: () => ({ can: mocks.can, user: { id: 'user-1', roles: ['admin'] } }),
}));

vi.mock('@/lib/api', () => ({
  api: {
    audit: {
      summary: mocks.summary,
      usageSummary: mocks.usageSummary,
      events: mocks.events,
      usage: mocks.usage,
    },
  },
}));

import { AuditPage } from '@/pages/AuditPage';

const AUDIT_SUMMARY: AuditSummary = {
  total_events: 2,
  top_actions: [{ action: 'investigation.started', count: 2 }],
  available_actions: ['investigation.started'],
};

const USAGE_SUMMARY: UsageSummary = {
  calls: 4,
  total_tokens: 1_000_550,
  estimated_cost_usd: 0.75,
  average_latency_ms: 80,
  failures: 2,
  priced_calls: 1,
  zero_usage_calls: 1,
  unpriced_calls: 1,
  usage_unknown_calls: 1,
  cost_complete: false,
  by_agent: [
    {
      agent_name: 'intake',
      calls: 2,
      total_tokens: 1_000_000,
      estimated_cost_usd: 0.75,
      priced_calls: 1,
      zero_usage_calls: 0,
      unpriced_calls: 0,
      usage_unknown_calls: 1,
      cost_complete: false,
    },
    {
      agent_name: 'root_cause',
      calls: 1,
      total_tokens: 550,
      estimated_cost_usd: 0,
      priced_calls: 0,
      zero_usage_calls: 0,
      unpriced_calls: 1,
      usage_unknown_calls: 0,
      cost_complete: false,
    },
    {
      agent_name: 'verification',
      calls: 1,
      total_tokens: 0,
      estimated_cost_usd: 0,
      priced_calls: 0,
      zero_usage_calls: 1,
      unpriced_calls: 0,
      usage_unknown_calls: 0,
      cost_complete: true,
    },
  ],
};

function usageItem(overrides: Partial<LLMUsage>): LLMUsage {
  return {
    id: 'usage-1',
    agent_run_id: null,
    agent_name: 'intake',
    provider: 'gemini',
    model: 'gemini-3.8-flash',
    operation: 'analysis',
    prompt_tokens: 0,
    completion_tokens: 0,
    total_tokens: 0,
    latency_ms: 50,
    estimated_cost_usd: 0,
    pricing_status: 'priced',
    success: true,
    error_message: null,
    created_at: '2026-12-15T10:00:00Z',
    ...overrides,
  };
}

const USAGE_ITEMS: LLMUsage[] = [
  usageItem({
    id: 'u-priced',
    prompt_tokens: 1_000_000,
    total_tokens: 1_000_000,
    estimated_cost_usd: 0.75,
    pricing_status: 'priced',
  }),
  usageItem({
    id: 'u-zero',
    agent_name: 'verification',
    operation: 'verify',
    pricing_status: 'zero_usage',
  }),
  usageItem({
    id: 'u-unpriced',
    agent_name: 'root_cause',
    provider: 'openai',
    model: 'unlisted-model',
    prompt_tokens: 550,
    total_tokens: 550,
    pricing_status: 'unpriced',
  }),
  usageItem({
    id: 'u-unknown',
    pricing_status: 'usage_unknown',
    success: false,
    error_message: 'Gemini request timed out after 30s.',
  }),
];

function renderWithProviders(ui: ReactElement, initialEntries: string[] = ['/']) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={initialEntries}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('cost accounting display', () => {
  beforeEach(() => {
    for (const mock of Object.values(mocks)) {
      mock.mockReset();
    }
    mocks.can.mockImplementation((role: string) => role === 'engineer' || role === 'admin');
  });

  afterEach(() => {
    cleanup();
  });

  it('maps every usage state to an explicit label', () => {
    expect(pricingStatusLabel('priced')).toBe('Priced');
    expect(pricingStatusLabel('unpriced')).toBe('Unpriced');
    expect(pricingStatusLabel('zero_usage')).toBe('Zero usage');
    expect(pricingStatusLabel('usage_unknown')).toBe('Usage unknown');
    expect(pricingStatusLabel(undefined)).toBe('—');
  });

  it('AuditPage marks incomplete spend and distinguishes unknown, unpriced and zero usage', async () => {
    mocks.summary.mockResolvedValue(AUDIT_SUMMARY);
    mocks.usageSummary.mockResolvedValue(USAGE_SUMMARY);
    mocks.events.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 30, pages: 0 });
    mocks.usage.mockResolvedValue({
      items: USAGE_ITEMS,
      total: 4,
      page: 1,
      page_size: 30,
      pages: 1,
    });

    renderWithProviders(<AuditPage />);

    expect(
      await screen.findByText('cost incomplete · 1 unpriced, 1 unknown-usage calls excluded'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('1,000,550 known tokens · 1 unknown-usage calls excluded'),
    ).toBeInTheDocument();
    expect(screen.getAllByText('· incomplete')).toHaveLength(2);
    expect(screen.getByText(/1 calls · 550 tokens · 1 unpriced/)).toBeInTheDocument();
    expect(screen.getByText(/2 calls · 1,000,000 known tokens · 1 unknown usage/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Model usage/ }));

    // Scope ledger assertions to the table: the sidebar also shows $0.0000 for the
    // complete zero-usage verification agent.
    const ledger = within(await screen.findByRole('table'));
    expect(ledger.getByText('Unpriced')).toBeInTheDocument();
    // The unknown-usage row labels both its tokens and its cost as Unknown.
    expect(ledger.getAllByText('Unknown')).toHaveLength(2);
    // Only the provider-confirmed zero row renders a numeric $0.0000 cost.
    expect(ledger.getByText('$0.0000')).toBeInTheDocument();
    expect(ledger.getByText('$0.7500')).toBeInTheDocument();
  });
});
