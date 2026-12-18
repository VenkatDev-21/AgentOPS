import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppShell } from '@/app/AppShell';

const mocks = vi.hoisted(() => ({
  can: vi.fn<(role: string) => boolean>(),
  summary: vi.fn(),
}));

vi.mock('@/app/AuthProvider', () => ({
  useAuth: () => ({
    can: mocks.can,
    signOut: vi.fn(),
    user: { id: 'user-1', full_name: 'Test Person', roles: ['engineer'] },
  }),
}));

vi.mock('@/lib/api', () => ({
  api: { code: { summary: mocks.summary } },
}));

function renderShell() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route element={<AppShell />}>
            <Route path="/" element={<p>home</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/*
 * The sidebar is the contract: six destinations, one per product job. This test
 * fails loudly if a future change re-introduces an "Advanced" drawer, a second
 * dashboard or a standalone reporting module.
 */
describe('primary navigation', () => {
  beforeEach(() => {
    mocks.can.mockImplementation((role: string) => role === 'engineer' || role === 'admin');
    mocks.summary.mockResolvedValue({ patches_pending_approval: 0 });
  });

  it('shows exactly the six product destinations', () => {
    renderShell();

    const nav = screen.getByRole('navigation');
    const expected: [RegExp, string][] = [
      [/^dashboard$/i, '/'],
      [/^projects$/i, '/code/repositories'],
      [/^analysis$/i, '/code/audit'],
      [/^findings & fixes$/i, '/code/findings'],
      [/^integrations$/i, '/code/connections'],
      [/^settings$/i, '/settings'],
    ];

    const links = within(nav).getAllByRole('link');
    expect(links).toHaveLength(expected.length);
    expected.forEach(([label, href], index) => {
      const link = within(nav).getByRole('link', { name: label });
      expect(link).toHaveAttribute('href', href);
      expect(links[index]).toBe(link);
    });
  });

  it('does not render an Advanced section, legacy demo page or standalone Reports link', () => {
    renderShell();

    expect(screen.queryByRole('button', { name: /advanced/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /demo/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /^reports/i })).not.toBeInTheDocument();
  });

  it('shows the pending approval count and links the bell to the approval queue', async () => {
    mocks.summary.mockResolvedValue({ patches_pending_approval: 3 });
    renderShell();

    const nav = screen.getByRole('navigation');
    expect(await within(nav).findByText('3')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /3 approvals waiting/i })).toHaveAttribute(
      'href',
      '/code/approvals',
    );
  });
});
