import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppShell } from '@/app/AppShell';

const mocks = vi.hoisted(() => ({
  can: vi.fn<(role: string) => boolean>(),
  queue: vi.fn(),
}));

vi.mock('@/app/AuthProvider', () => ({
  useAuth: () => ({
    can: mocks.can,
    signOut: vi.fn(),
    user: { id: 'user-1', full_name: 'Test Person', roles: ['viewer'] },
  }),
}));

vi.mock('@/lib/api', () => ({ api: { approvals: { queue: mocks.queue } } }));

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
 * The sidebar is the contract: five modules, one place each. This test fails
 * loudly if a future change re-introduces a second "Investigations" or drops
 * a module, which is exactly how the navigation drifted the first time.
 */
describe('primary navigation', () => {
  beforeEach(() => {
    mocks.queue.mockResolvedValue({ pending: 0 });
  });

  it('shows exactly the five modules, with Advanced collapsed', () => {
    mocks.can.mockImplementation(() => false);
    renderShell();

    for (const label of [
      /security overview/i,
      /^incidents$/i,
      /ai investigation/i,
      /remediation & approval/i,
      /reports & audit/i,
    ]) {
      expect(screen.getByRole('link', { name: label })).toBeInTheDocument();
    }

    // Advanced is a disclosure, so its links stay out of the tab order until asked for.
    expect(screen.queryByRole('link', { name: /code overview/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /advanced/i }));
    expect(screen.getByRole('link', { name: /code overview/i })).toBeInTheDocument();
  });

  it('reserves administration and the audit trail for administrators', () => {
    mocks.can.mockImplementation((role: string) => role === 'admin');
    renderShell();

    expect(screen.getByRole('link', { name: /people & roles/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /audit trail/i })).toBeInTheDocument();
  });

  it('hides administration from a viewer', () => {
    mocks.can.mockImplementation(() => false);
    renderShell();

    expect(screen.queryByRole('link', { name: /people & roles/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /audit trail/i })).not.toBeInTheDocument();
  });
});
