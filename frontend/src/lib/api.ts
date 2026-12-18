/**
 * Thin, typed HTTP layer.
 *
 * Every request goes through one function so that authentication and the error
 * envelope behave identically everywhere. The backend never relies on the
 * frontend for authorization, so nothing here decides access: it only presents
 * server responses faithfully.
 */

import type {
  AuditEvent,
  AuditSummary,
  LLMUsage,
  Page,
  TokenResponse,
  UsageSummary,
  UserSummary,
} from './types';

import type {
  AuditModule,
  AuditReportResponse,
  CodeAuditEvent,
  CodeCapabilities,
  CodeInvestigation,
  CodeInvestigationSummary,
  CodeSettings,
  CodeSummary,
  CodeTrend,
  DeveloperPromptResponse,
  FindingDetail,
  FindingSummary,
  FixProposalRequest,
  GithubConnectionTestResponse,
  GithubDiscovery,
  GithubInstallation,
  GithubStatus,
  PatchDetail,
  PatchSummary,
  PullRequestRecord,
  RepositoryDetail,
  RepositorySummary,
  ScanJobDetail,
  ScanJobSummary,
  ScanTriggerResponse,
  ScannerSpec,
  SourceVerificationCreate,
  SourceVerificationResponse,
  WebsiteTestRequest,
  WebsiteTestResponse,
} from './codeTypes';

export const API_BASE: string = import.meta.env.VITE_API_BASE_URL ?? '/api/v1';

const TOKEN_KEY = 'agentops.token';

export const tokenStore = {
  read: (): string | null => {
    try {
      return window.localStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  },
  write: (token: string): void => {
    try {
      window.localStorage.setItem(TOKEN_KEY, token);
    } catch {
      /* private mode — the session simply will not survive a reload */
    }
  },
  clear: (): void => {
    try {
      window.localStorage.removeItem(TOKEN_KEY);
    } catch {
      /* ignore */
    }
  },
};

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;
  readonly requestId: string;

  constructor(message: string, status: number, code: string, details: unknown, requestId: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
  }
}

type Query = Record<string, unknown>;

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
  body?: unknown;
  form?: FormData;
  query?: Query;
  signal?: AbortSignal;
}

function buildQuery(query?: Query): string {
  if (!query) return '';
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue;
    if (Array.isArray(value)) {
      value.forEach((item) => params.append(key, String(item)));
    } else if (typeof value === 'boolean') {
      params.append(key, value ? 'true' : 'false');
    } else {
      params.append(key, String(value));
    }
  }
  const serialised = params.toString();
  return serialised ? `?${serialised}` : '';
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, form, query, signal } = options;
  const headers: Record<string, string> = { Accept: 'application/json' };
  const token = tokenStore.read();
  if (token) headers.Authorization = `Bearer ${token}`;

  let payload: BodyInit | undefined;
  if (form) {
    payload = form;
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }

  const response = await fetch(`${API_BASE}${path}${buildQuery(query)}`, {
    method,
    headers,
    body: payload,
    signal,
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get('content-type') ?? '';
  const isJson = contentType.includes('application/json');
  const data = isJson ? await response.json() : await response.text();

  if (!response.ok) {
    const envelope =
      isJson && data && typeof data === 'object' && 'error' in data
        ? (data as { error: { code?: string; message?: string; details?: unknown; request_id?: string } })
            .error
        : undefined;
    throw new ApiError(
      envelope?.message ?? `Request failed with status ${response.status}.`,
      response.status,
      envelope?.code ?? 'request_failed',
      envelope?.details,
      envelope?.request_id ?? '',
    );
  }

  return data as T;
}

export const api = {
  auth: {
    login: (email: string, password: string, organization?: string) => {
      const slug = organization?.trim();
      return request<TokenResponse>('/auth/login', {
        method: 'POST',
        body: slug ? { email, password, organization: slug } : { email, password },
      });
    },
    me: () => request<UserSummary>('/auth/me'),
    logout: () => request<{ message: string }>('/auth/logout', { method: 'POST' }),
    changePassword: (current_password: string, new_password: string) =>
      request<TokenResponse>('/auth/change-password', {
        method: 'POST',
        body: { current_password, new_password },
      }),
  },

  users: {
    list: (query: Query = {}) => request<Page<UserSummary>>('/users', { query }),
    assignable: () => request<UserSummary[]>('/users/assignable'),
    create: (body: {
      email: string;
      full_name: string;
      password: string;
      role: 'admin' | 'engineer';
    }) => request<UserSummary>('/users', { method: 'POST', body }),
    updateRole: (id: string, role: string) =>
      request<UserSummary>(`/users/${id}/role`, { method: 'PATCH', body: { role } }),
    setActive: (id: string, is_active: boolean) =>
      request<UserSummary>(`/users/${id}/active`, { method: 'PATCH', body: { is_active } }),
  },

  audit: {
    events: (query: Query = {}) => request<Page<AuditEvent>>('/audit', { query }),
    summary: () => request<AuditSummary>('/audit/summary'),
    usage: (query: Query = {}) => request<Page<LLMUsage>>('/audit/usage', { query }),
    usageSummary: () => request<UsageSummary>('/audit/usage/summary'),
  },

  /**
   * Code Intelligence. Read calls are available to every role; the server
   * rejects mutations a role may not perform, and the UI mirrors that.
   */
  code: {
    summary: () => request<CodeSummary>('/code/summary'),
    trend: (days = 14) => request<CodeTrend>('/code/trend', { query: { days } }),
    capabilities: () => request<CodeCapabilities>('/code/capabilities'),
    scanners: () => request<ScannerSpec[]>('/code/scanners'),
    settings: () => request<CodeSettings>('/code/settings'),
    auditModules: () => request<AuditModule[]>('/code/audit-modules'),
    websiteTest: (body: WebsiteTestRequest) =>
      request<WebsiteTestResponse>('/code/website-test', { method: 'POST', body }),
    auditReport: (repositoryId?: string) =>
      request<AuditReportResponse>('/code/reports/audit', {
        query: { repository_id: repositoryId || undefined },
      }),

    repositories: {
      list: (query: Query = {}) => request<Page<RepositorySummary>>('/code/repositories', { query }),
      get: (id: string) => request<RepositoryDetail>(`/code/repositories/${id}`),
      create: (body: Record<string, unknown>) =>
        request<RepositoryDetail>('/code/repositories', { method: 'POST', body }),
      update: (id: string, body: Record<string, unknown>) =>
        request<RepositoryDetail>(`/code/repositories/${id}`, { method: 'PATCH', body }),
      disconnect: (id: string) =>
        request<RepositoryDetail>(`/code/repositories/${id}/disconnect`, { method: 'POST' }),
    },

    scans: {
      trigger: (repositoryId: string, body: Record<string, unknown>) =>
        request<ScanTriggerResponse>(`/code/repositories/${repositoryId}/scans`, {
          method: 'POST',
          body,
        }),
      list: (query: Query = {}) => request<Page<ScanJobSummary>>('/code/scans', { query }),
      forRepository: (repositoryId: string, query: Query = {}) =>
        request<Page<ScanJobSummary>>(`/code/repositories/${repositoryId}/scans`, { query }),
      get: (id: string) => request<ScanJobDetail>(`/code/scans/${id}`),
      cancel: (id: string) => request<ScanJobDetail>(`/code/scans/${id}/cancel`, { method: 'POST' }),
    },

    findings: {
      list: (query: Query = {}) => request<Page<FindingSummary>>('/code/findings', { query }),
      get: (id: string) => request<FindingDetail>(`/code/findings/${id}`),
      update: (id: string, body: Record<string, unknown>) =>
        request<FindingDetail>(`/code/findings/${id}`, { method: 'PATCH', body }),
      bulk: (body: Record<string, unknown>) =>
        request<{ updated: number; skipped: number }>('/code/findings/bulk', {
          method: 'POST',
          body,
        }),
      comment: (id: string, body: string) =>
        request<{ id: string; body: string }>(`/code/findings/${id}/comments`, {
          method: 'POST',
          body: { body },
        }),
      investigate: (id: string, focus?: string) =>
        request<CodeInvestigation>(`/code/findings/${id}/investigate`, {
          method: 'POST',
          body: { focus: focus || null },
        }),
      createPatch: (id: string, body: Record<string, unknown>) =>
        request<PatchDetail>(`/code/findings/${id}/patches`, { method: 'POST', body }),
      fixProposal: (id: string, body: FixProposalRequest) =>
        request<PatchDetail>(`/code/findings/${id}/fix-proposals`, { method: 'POST', body }),
      developerPrompt: (id: string) =>
        request<DeveloperPromptResponse>(`/code/findings/${id}/developer-prompt`, {
          method: 'POST',
        }),
      sourceVerification: (id: string, body: SourceVerificationCreate) =>
        request<SourceVerificationResponse>(`/code/findings/${id}/source-verification`, {
          method: 'POST',
          body,
        }),
    },

    patches: {
      list: (query: Query = {}) => request<Page<PatchSummary>>('/code/patches', { query }),
      get: (id: string) => request<PatchDetail>(`/code/patches/${id}`),
      validate: (id: string) =>
        request<PatchDetail>(`/code/patches/${id}/validate`, { method: 'POST' }),
      decide: (id: string, body: Record<string, unknown>) =>
        request<PatchDetail>(`/code/patches/${id}/decision`, { method: 'POST', body }),
      pullRequest: (id: string, body: Record<string, unknown> = {}) =>
        request<PullRequestRecord>(`/code/patches/${id}/pull-request`, { method: 'POST', body }),
    },

    investigations: {
      list: (query: Query = {}) =>
        request<Page<CodeInvestigationSummary>>('/code/investigations', { query }),
    },

    pullRequests: {
      list: (query: Query = {}) =>
        request<Page<PullRequestRecord>>('/code/pull-requests', { query }),
      get: (id: string) => request<PullRequestRecord>(`/code/pull-requests/${id}`),
    },

    audit: (query: Query = {}) => request<Page<CodeAuditEvent>>('/code/audit', { query }),

    github: {
      status: () => request<GithubStatus>('/code/github/status'),
      installations: () => request<GithubInstallation[]>('/code/github/installations'),
      connect: (installationId: number) =>
        request<GithubInstallation>('/code/github/installations', {
          method: 'POST',
          body: { installation_id: installationId },
        }),
      disconnect: (installationId: number) =>
        request<GithubInstallation>(`/code/github/installations/${installationId}`, {
          method: 'DELETE',
        }),
      discover: (installationId: number) =>
        request<GithubDiscovery>(`/code/github/installations/${installationId}/repositories`),
      sync: (installationId: number, repoIds?: number[]) =>
        request<{ added: number; updated: number; total: number }>(
          `/code/github/installations/${installationId}/sync`,
          { method: 'POST', body: { github_repo_ids: repoIds ?? null } },
        ),
      test: (installationId: number) =>
        request<GithubConnectionTestResponse>(
          `/code/github/installations/${installationId}/test`,
          { method: 'POST' },
        ),
    },
  },
};
