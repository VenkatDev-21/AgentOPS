import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '@/app/AuthProvider';
import { tokenStore } from '@/lib/api';
import { LoginPage } from '@/pages/LoginPage';
import { SettingsPage } from '@/pages/SettingsPage';

const USER = {
  id: 'user-1',
  email: 'engineer@agentops.dev',
  full_name: 'Test Engineer',
  roles: ['engineer'],
  is_active: true,
  organization_id: 'org-1',
  created_at: '2026-01-01T00:00:00Z',
  last_login_at: null,
};

const ORG_A = { id: 'org-1', name: 'AgentOps', slug: 'agentops' };
const ORG_B = { id: 'org-2', name: 'Northwind Robotics', slug: 'northwind-robotics' };

const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
  tokenStore.clear();
});

afterEach(() => {
  cleanup();
  tokenStore.clear();
  vi.unstubAllGlobals();
});

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function tokenResponse(accessToken: string, organization = ORG_A) {
  return {
    access_token: accessToken,
    token_type: 'bearer',
    expires_at: '2026-12-18T12:00:00Z',
    user: USER,
    organization,
  };
}

function renderSettings() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <MemoryRouter initialEntries={['/settings']}>
          <SettingsPage />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

function renderLogin() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <MemoryRouter initialEntries={['/login']}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/" element={<p>Dashboard home</p>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

function fillLogin(
  container: HTMLElement,
  values: { email: string; password: string; organization?: string },
) {
  fireEvent.change(screen.getByPlaceholderText('you@company.com'), {
    target: { value: values.email },
  });
  fireEvent.change(container.querySelector('input[type="password"]')!, {
    target: { value: values.password },
  });
  if (values.organization !== undefined) {
    fireEvent.change(screen.getByPlaceholderText('organization-slug'), {
      target: { value: values.organization },
    });
  }
}

function loginCallBodies() {
  return fetchMock.mock.calls
    .filter(([url]) => String(url).endsWith('/auth/login'))
    .map(([, init]) => JSON.parse(String((init as RequestInit).body)));
}

describe('password change session handling', () => {
  it('persists the fresh token after success and stays signed in', async () => {
    tokenStore.write('old-token');
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/auth/me')) return jsonResponse(200, USER);
      if (url.endsWith('/auth/change-password')) {
        const body = JSON.parse(String(init?.body ?? '{}'));
        if (body.current_password === 'OldPassword123' && body.new_password === 'NewPassword123') {
          return jsonResponse(200, tokenResponse('new-token'));
        }
        return jsonResponse(422, {
          error: {
            code: 'validation_error',
            message: 'Request validation failed.',
            details: null,
            request_id: 'req-1',
          },
        });
      }
      throw new Error(`Unexpected request: ${url}`);
    });

    const { container } = renderSettings();
    expect(await screen.findByText('Test Engineer')).toBeInTheDocument();

    const inputs = container.querySelectorAll<HTMLInputElement>('input[type="password"]');
    fireEvent.change(inputs[0], { target: { value: 'OldPassword123' } });
    fireEvent.change(inputs[1], { target: { value: 'NewPassword123' } });
    fireEvent.change(inputs[2], { target: { value: 'NewPassword123' } });
    fireEvent.click(screen.getByRole('button', { name: /Update password/i }));

    expect(await screen.findByText('Password updated.')).toBeInTheDocument();
    expect(tokenStore.read()).toBe('new-token');
    expect(screen.getByText('Test Engineer')).toBeInTheDocument();

    const changeCall = fetchMock.mock.calls.find(([url]) =>
      String(url).endsWith('/auth/change-password'),
    );
    const headers = (changeCall?.[1] as RequestInit).headers as Record<string, string>;
    expect(headers.Authorization).toBe('Bearer old-token');
  });

  it('keeps the existing session intact when the password change fails', async () => {
    tokenStore.write('old-token');
    fetchMock.mockImplementation(async (url: string) => {
      if (url.endsWith('/auth/me')) return jsonResponse(200, USER);
      if (url.endsWith('/auth/change-password')) {
        return jsonResponse(401, {
          error: {
            code: 'authentication_failed',
            message: 'Current password is incorrect.',
            details: null,
            request_id: 'req-2',
          },
        });
      }
      throw new Error(`Unexpected request: ${url}`);
    });

    const { container } = renderSettings();
    expect(await screen.findByText('Test Engineer')).toBeInTheDocument();

    const inputs = container.querySelectorAll<HTMLInputElement>('input[type="password"]');
    fireEvent.change(inputs[0], { target: { value: 'WrongPassword123' } });
    fireEvent.change(inputs[1], { target: { value: 'NewPassword123' } });
    fireEvent.change(inputs[2], { target: { value: 'NewPassword123' } });
    fireEvent.click(screen.getByRole('button', { name: /Update password/i }));

    expect(await screen.findByText('Current password is incorrect.')).toBeInTheDocument();
    expect(tokenStore.read()).toBe('old-token');
    expect(screen.getByText('Test Engineer')).toBeInTheDocument();
    expect(screen.queryByText('Password updated.')).not.toBeInTheDocument();
  });
});

describe('multi-organization login', () => {
  it('preserves single-organization sign-in without sending an organization', async () => {
    fetchMock.mockImplementation(async (url: string) => {
      if (url.endsWith('/auth/login')) return jsonResponse(200, tokenResponse('single-token'));
      throw new Error(`Unexpected request: ${url}`);
    });

    const { container } = renderLogin();
    fillLogin(container, { email: 'engineer@agentops.dev', password: 'Engineer@12345' });
    fireEvent.click(screen.getByRole('button', { name: /Sign in/i }));

    expect(await screen.findByText('Dashboard home')).toBeInTheDocument();
    expect(tokenStore.read()).toBe('single-token');
    expect(loginCallBodies()).toEqual([
      { email: 'engineer@agentops.dev', password: 'Engineer@12345' },
    ]);
  });

  it('sends an explicit organization slug from the login form', async () => {
    fetchMock.mockImplementation(async (url: string) => {
      if (url.endsWith('/auth/login')) {
        return jsonResponse(200, tokenResponse('org-b-token', ORG_B));
      }
      throw new Error(`Unexpected request: ${url}`);
    });

    const { container } = renderLogin();
    fillLogin(container, {
      email: 'engineer@agentops.dev',
      password: 'Engineer@12345',
      organization: '  northwind-robotics  ',
    });
    fireEvent.click(screen.getByRole('button', { name: /Sign in/i }));

    expect(await screen.findByText('Dashboard home')).toBeInTheDocument();
    expect(tokenStore.read()).toBe('org-b-token');
    expect(loginCallBodies()).toEqual([
      {
        email: 'engineer@agentops.dev',
        password: 'Engineer@12345',
        organization: 'northwind-robotics',
      },
    ]);
  });

  it('shows organization options on a 409 and completes sign-in after selection', async () => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (!url.endsWith('/auth/login')) throw new Error(`Unexpected request: ${url}`);
      const body = JSON.parse(String(init?.body ?? '{}'));
      if (body.organization === ORG_B.slug) {
        return jsonResponse(200, tokenResponse('org-b-token', ORG_B));
      }
      return jsonResponse(409, {
        error: {
          code: 'conflict',
          message:
            "This email is a member of more than one organization. Repeat the sign-in with the 'organization' field set to one of the listed slugs.",
          details: {
            organizations: [
              { slug: ORG_A.slug, name: ORG_A.name },
              { slug: ORG_B.slug, name: ORG_B.name },
            ],
          },
          request_id: 'req-409',
        },
      });
    });

    const { container } = renderLogin();
    fillLogin(container, { email: 'engineer@agentops.dev', password: 'Engineer@12345' });
    fireEvent.click(screen.getByRole('button', { name: /Sign in/i }));

    expect(
      await screen.findByText(/member of more than one organization/i),
    ).toBeInTheDocument();
    const orgBButton = await screen.findByRole('button', { name: /Northwind Robotics/ });
    expect(screen.getByRole('button', { name: /AgentOps/ })).toBeInTheDocument();

    fireEvent.click(orgBButton);
    const orgInput = screen.getByPlaceholderText('organization-slug') as HTMLInputElement;
    expect(orgInput.value).toBe('northwind-robotics');

    fireEvent.click(screen.getByRole('button', { name: /Sign in/i }));

    expect(await screen.findByText('Dashboard home')).toBeInTheDocument();
    expect(tokenStore.read()).toBe('org-b-token');
    expect(loginCallBodies()).toEqual([
      { email: 'engineer@agentops.dev', password: 'Engineer@12345' },
      {
        email: 'engineer@agentops.dev',
        password: 'Engineer@12345',
        organization: 'northwind-robotics',
      },
    ]);
  });
});
