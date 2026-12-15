import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { IncidentsPage } from '@/pages/IncidentsPage';

const mocks = vi.hoisted(() => ({
  can: vi.fn<(role: string) => boolean>(),
  list: vi.fn(),
  services: vi.fn(),
  assignable: vi.fn(),
  start: vi.fn(),
}));

vi.mock('@/app/AuthProvider', () => ({
  useAuth: () => ({ can: mocks.can, user: { id: 'user-1', roles: [] } }),
}));

vi.mock('@/lib/api', () => ({
  api: {
    incidents: { list: mocks.list, create: vi.fn() },
    services: { list: mocks.services },
    users: { assignable: mocks.assignable },
    investigations: { start: mocks.start },
  },
}));

const INCIDENT = {
  id: '11111111-1111-1111-1111-111111111111',
  reference: 'INC-2026-9001',
  title: 'Synthetic gating probe',
  description: '',
  severity: 'high',
  status: 'open',
  source: 'manual',
  detected_at: '2026-12-12T10:00:00Z',
  created_at: '2026-12-12T10:00:00Z',
  updated_at: '2026-12-12T10:00:00Z',
  assigned_to: null,
  service: null,
};

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <IncidentsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('IncidentsPage role gating', () => {
  beforeEach(() => {
    mocks.list.mockResolvedValue({ items: [INCIDENT], total: 1, page: 1, page_size: 20, pages: 1 });
    mocks.services.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20, pages: 0 });
    mocks.assignable.mockResolvedValue([]);
  });

  it('does not offer write actions to a viewer', async () => {
    mocks.can.mockImplementation(() => false);
    renderPage();

    expect(await screen.findByText('INC-2026-9001')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /investigate/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /declare incident/i })).not.toBeInTheDocument();
    expect(screen.getByText('Read-only')).toBeInTheDocument();
  });

  it('offers investigation to an engineer', async () => {
    mocks.can.mockImplementation((role: string) => role === 'engineer');
    renderPage();

    expect(await screen.findByRole('button', { name: /investigate/i })).toBeInTheDocument();
  });
});
