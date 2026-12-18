import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, api, tokenStore } from '@/lib/api';

/**
 * The request layer is the contract every page depends on: bearer token
 * attached when present, repeated query params for array filters, and the
 * backend's error envelope turned into an ApiError carrying the request id.
 */
const fetchMock = vi.fn();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
  tokenStore.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function jsonResponse(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

describe('request layer', () => {
  it('attaches the stored bearer token to authenticated calls', async () => {
    tokenStore.write('token-123');
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { repositories: 0 }));

    await api.code.summary();

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/code/summary');
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer token-123');
  });

  it('serialises array filters as repeated query parameters', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(200, { items: [], total: 0, page: 1, page_size: 25, pages: 0 }),
    );

    await api.code.findings.list({ severity: ['critical', 'high'], open_only: true, q: '' });

    const [url] = fetchMock.mock.calls[0] as [string, RequestInit];
    const query = url.slice(url.indexOf('?'));
    expect(query).toContain('severity=critical');
    expect(query).toContain('severity=high');
    expect(query).toContain('open_only=true');
    // Empty strings must be dropped, not sent as empty filters.
    expect(query).not.toContain('q=');
  });

  it('turns the error envelope into an ApiError with the request id', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(403, {
        error: {
          code: 'permission_denied',
          message: 'Operators only.',
          details: null,
          request_id: 'req-42',
        },
      }),
    );

    const error = await api.code.github.status().catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(403);
    expect(apiError.code).toBe('permission_denied');
    expect(apiError.requestId).toBe('req-42');
    expect(apiError.message).toBe('Operators only.');
  });

  it('sends a JSON body with the content type for mutations', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(202, {
        job: {},
        deduplicated: false,
        capabilities: {},
      }),
    );

    await api.code.scans.trigger('repo-1', { mode: 'demo_fixture' });

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/code/repositories/repo-1/scans');
    expect(init.method).toBe('POST');
    expect((init.headers as Record<string, string>)['Content-Type']).toBe('application/json');
    expect(String(init.body)).toBe('{"mode":"demo_fixture"}');
  });

  it('calls every GitHub connection endpoint with the expected verb and payload', async () => {
    fetchMock.mockImplementation(() => Promise.resolve(jsonResponse(200, {})));

    await api.code.github.status();
    await api.code.github.installations();
    await api.code.github.connect(4242);
    await api.code.github.disconnect(4242);
    await api.code.github.discover(4242);
    await api.code.github.sync(4242, [101, 102]);
    await api.code.github.sync(4242);

    const calls = fetchMock.mock.calls.map(([url, init]) => ({
      url: String(url),
      method: (init as RequestInit | undefined)?.method ?? 'GET',
      body: (init as RequestInit | undefined)?.body,
    }));

    expect(calls).toEqual([
      { url: expect.stringContaining('/code/github/status'), method: 'GET', body: undefined },
      { url: expect.stringContaining('/code/github/installations'), method: 'GET', body: undefined },
      {
        url: expect.stringContaining('/code/github/installations'),
        method: 'POST',
        body: '{"installation_id":4242}',
      },
      {
        url: expect.stringContaining('/code/github/installations/4242'),
        method: 'DELETE',
        body: undefined,
      },
      {
        url: expect.stringContaining('/code/github/installations/4242/repositories'),
        method: 'GET',
        body: undefined,
      },
      {
        url: expect.stringContaining('/code/github/installations/4242/sync'),
        method: 'POST',
        body: '{"github_repo_ids":[101,102]}',
      },
      {
        url: expect.stringContaining('/code/github/installations/4242/sync'),
        method: 'POST',
        body: '{"github_repo_ids":null}',
      },
    ]);
  });

  it('returns the rotated TokenResponse from a password change', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(200, {
        access_token: 'rotated-token',
        token_type: 'bearer',
        expires_at: '2026-12-18T12:00:00Z',
        user: { id: 'user-1', email: 'engineer@agentops.dev' },
        organization: { id: 'org-1', name: 'AgentOps', slug: 'agentops' },
      }),
    );

    const result = await api.auth.changePassword('OldPassword123', 'NewPassword123');

    expect(result.access_token).toBe('rotated-token');
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain('/auth/change-password');
    expect(init.method).toBe('POST');
    expect(String(init.body)).toBe(
      '{"current_password":"OldPassword123","new_password":"NewPassword123"}',
    );
  });

  it('omits empty organizations and sends an explicit organization slug on login', async () => {
    fetchMock.mockImplementation(() =>
      Promise.resolve(
        jsonResponse(200, {
          access_token: 'token',
          token_type: 'bearer',
          expires_at: '2026-12-18T12:00:00Z',
          user: { id: 'user-1', email: 'user@example.com' },
        }),
      ),
    );

    await api.auth.login('user@example.com', 'Secret123');
    await api.auth.login('user@example.com', 'Secret123', '   ');
    await api.auth.login('user@example.com', 'Secret123', 'northwind-robotics');

    const bodies = fetchMock.mock.calls.map(([, init]) =>
      JSON.parse(String((init as RequestInit).body)),
    );
    expect(bodies[0]).toEqual({ email: 'user@example.com', password: 'Secret123' });
    expect(bodies[1]).toEqual({ email: 'user@example.com', password: 'Secret123' });
    expect(bodies[2]).toEqual({
      email: 'user@example.com',
      password: 'Secret123',
      organization: 'northwind-robotics',
    });
  });
});
