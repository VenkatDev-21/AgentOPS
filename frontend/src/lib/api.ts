/**
 * Thin, typed HTTP layer.
 *
 * Every request goes through one function so that authentication, the error
 * envelope, and file downloads behave identically everywhere. The backend never
 * relies on the frontend for authorization, so nothing here decides access:
 * it only presents server responses faithfully.
 */

import type {
  AgentCatalog,
  AgentRun,
  AgentRunListItem,
  AgentPerformanceResponse,
  AuditEvent,
  AuditSummary,
  BreakdownResponse,
  DashboardSummary,
  Dependency,
  HealthCheckResult,
  ImpactAnalysis,
  IncidentDetail,
  IncidentListItem,
  IncidentReport,
  KnowledgeChunk,
  KnowledgeDocument,
  KnowledgeSearchResponse,
  KnowledgeStats,
  LLMUsage,
  LogEvent,
  LogOverview,
  LogSource,
  LogStats,
  LogUploadSummary,
  Page,
  ApprovalDecisionResult,
  ApprovalListItem,
  ApprovalQueue,
  ActionExecution,
  RemediationPlan,
  RemediationPlanSummary,
  ReportListItem,
  Service,
  ServiceGraph,
  TokenResponse,
  TrendResponse,
  UsageSummary,
  UserSummary,
} from './types';

import type {
  CodeAuditEvent,
  CodeCapabilities,
  CodeInvestigation,
  CodeInvestigationSummary,
  CodeSettings,
  CodeSummary,
  CodeTrend,
  FindingDetail,
  FindingSummary,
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

/** Download a generated artefact with the auth header applied. */
export async function downloadFile(path: string, filename: string, query?: Query): Promise<void> {
  const token = tokenStore.read();
  const response = await fetch(`${API_BASE}${path}${buildQuery(query)}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  });
  if (!response.ok) {
    throw new ApiError('The file could not be downloaded.', response.status, 'download_failed', null, '');
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export const api = {
  auth: {
    login: (email: string, password: string) =>
      request<TokenResponse>('/auth/login', { method: 'POST', body: { email, password } }),
    me: () => request<UserSummary>('/auth/me'),
    logout: () => request<{ message: string }>('/auth/logout', { method: 'POST' }),
    changePassword: (current_password: string, new_password: string) =>
      request<{ message: string }>('/auth/change-password', {
        method: 'POST',
        body: { current_password, new_password },
      }),
  },

  dashboard: {
    summary: (windowDays = 30) =>
      request<DashboardSummary>('/dashboard/summary', { query: { window_days: windowDays } }),
    trend: (days = 14) => request<TrendResponse>('/dashboard/trend', { query: { days } }),
    breakdowns: (days = 30) => request<BreakdownResponse>('/dashboard/breakdowns', { query: { days } }),
    agents: (days = 30) =>
      request<AgentPerformanceResponse>('/dashboard/agents', { query: { days } }),
    logs: (hours = 24) => request<LogOverview>('/dashboard/logs', { query: { hours } }),
  },

  incidents: {
    list: (query: Query) => request<Page<IncidentListItem>>('/incidents', { query }),
    get: (id: string) => request<IncidentDetail>(`/incidents/${id}`),
    create: (body: Record<string, unknown>) =>
      request<IncidentDetail>('/incidents', { method: 'POST', body }),
    update: (id: string, body: Record<string, unknown>) =>
      request<IncidentDetail>(`/incidents/${id}`, { method: 'PATCH', body }),
    acknowledge: (id: string) =>
      request<IncidentDetail>(`/incidents/${id}/acknowledge`, { method: 'POST' }),
    investigate: (id: string) =>
      request<IncidentDetail>(`/incidents/${id}/investigate`, { method: 'POST' }),
    resolve: (id: string, resolution_note: string, confirmed_root_cause?: string) =>
      request<IncidentDetail>(`/incidents/${id}/resolve`, {
        method: 'POST',
        body: { resolution_note, confirmed_root_cause },
      }),
    close: (id: string) => request<IncidentDetail>(`/incidents/${id}/close`, { method: 'POST' }),
    reopen: (id: string, reason: string) =>
      request<IncidentDetail>(`/incidents/${id}/reopen`, { method: 'POST', body: { reason } }),
    note: (id: string, message: string) =>
      request<unknown>(`/incidents/${id}/notes`, { method: 'POST', body: { message } }),
    timeline: (id: string) => request<unknown[]>(`/incidents/${id}/timeline`),
  },

  services: {
    list: (query: Query = {}) => request<Page<Service>>('/services', { query }),
    get: (id: string) => request<Service>(`/services/${id}`),
    create: (body: Record<string, unknown>) => request<Service>('/services', { method: 'POST', body }),
    update: (id: string, body: Record<string, unknown>) =>
      request<Service>(`/services/${id}`, { method: 'PATCH', body }),
    remove: (id: string) => request<void>(`/services/${id}`, { method: 'DELETE' }),
    graph: () => request<ServiceGraph>('/services/graph'),
    dependencies: () => request<Dependency[]>('/services/dependencies'),
    addDependency: (body: Record<string, unknown>) =>
      request<Dependency>('/services/dependencies', { method: 'POST', body }),
    removeDependency: (id: string) =>
      request<void>(`/services/dependencies/${id}`, { method: 'DELETE' }),
    healthCheck: (id: string) =>
      request<HealthCheckResult>(`/services/${id}/health-check`, { method: 'POST' }),
    impact: (id: string) => request<ImpactAnalysis>(`/services/${id}/impact`),
  },

  logs: {
    upload: (
      file: File,
      options: { name?: string; serviceName?: string; incidentId?: string } = {},
    ) => {
      const form = new FormData();
      form.append('file', file);
      if (options.name) form.append('name', options.name);
      if (options.serviceName) form.append('service_name', options.serviceName);
      if (options.incidentId) form.append('incident_id', options.incidentId);
      return request<LogUploadSummary>('/logs/upload', { method: 'POST', form });
    },
    sources: (query: Query = {}) => request<Page<LogSource>>('/logs/sources', { query }),
    removeSource: (id: string) => request<void>(`/logs/sources/${id}`, { method: 'DELETE' }),
    events: (query: Query) => request<Page<LogEvent>>('/logs/events', { query }),
    stats: () => request<LogStats>('/logs/stats'),
    services: () => request<string[]>('/logs/services'),
  },

  knowledge: {
    stats: () => request<KnowledgeStats>('/knowledge/stats'),
    documents: (query: Query = {}) => request<Page<KnowledgeDocument>>('/knowledge/documents', { query }),
    upload: (file: File, meta: { title?: string; description?: string; tags?: string }) => {
      const form = new FormData();
      form.append('file', file);
      if (meta.title) form.append('title', meta.title);
      if (meta.description) form.append('description', meta.description);
      if (meta.tags) form.append('tags', meta.tags);
      return request<{
        document: KnowledgeDocument;
        chunks_created: number;
        redactions: number;
        extraction_note: string | null;
      }>('/knowledge/documents', { method: 'POST', form });
    },
    remove: (id: string) => request<void>(`/knowledge/documents/${id}`, { method: 'DELETE' }),
    chunks: (id: string) => request<Page<KnowledgeChunk>>(`/knowledge/documents/${id}/chunks`),
    search: (query: string, topK = 6) =>
      request<KnowledgeSearchResponse>('/knowledge/search', {
        method: 'POST',
        body: { query, top_k: topK },
      }),
  },

  investigations: {
    catalog: () => request<AgentCatalog>('/investigations/catalog'),
    list: (query: Query = {}) => request<Page<AgentRunListItem>>('/investigations', { query }),
    get: (id: string) => request<AgentRun>(`/investigations/${id}`),
    start: (incident_id: string, focus?: string, auto_resolve = true) =>
      request<AgentRun>('/investigations', {
        method: 'POST',
        body: { incident_id, focus: focus || null, auto_resolve },
      }),
    resume: (id: string) => request<AgentRun>(`/investigations/${id}/resume`, { method: 'POST' }),
    cancel: (id: string) => request<AgentRun>(`/investigations/${id}/cancel`, { method: 'POST' }),
  },

  approvals: {
    queue: () => request<ApprovalQueue>('/approvals/queue'),
    list: (query: Query = {}) => request<Page<ApprovalListItem>>('/approvals', { query }),
    get: (id: string) => request<ApprovalListItem>(`/approvals/${id}`),
    decide: (id: string, decision: 'approved' | 'rejected' | 'changes_requested', comment?: string) =>
      request<ApprovalDecisionResult>(`/approvals/${id}/decide`, {
        method: 'POST',
        body: { decision, comment, auto_resume: true },
      }),
  },

  remediation: {
    plans: (query: Query = {}) => request<Page<RemediationPlanSummary>>('/remediation/plans', { query }),
    plan: (id: string) => request<RemediationPlan>(`/remediation/plans/${id}`),
    execute: (planId: string, actionId: string) =>
      request<ActionExecution>(`/remediation/plans/${planId}/actions/${actionId}/execute`, {
        method: 'POST',
      }),
    cancelPlan: (planId: string) =>
      request<RemediationPlan>(`/remediation/plans/${planId}/cancel`, { method: 'POST' }),
    executions: (query: Query = {}) => request<Page<ActionExecution>>('/remediation/executions', { query }),
  },

  reports: {
    list: (query: Query = {}) => request<Page<ReportListItem>>('/reports', { query }),
    get: (id: string) => request<IncidentReport>(`/reports/${id}`),
    latest: (incidentId: string) =>
      request<IncidentReport>('/reports/latest', { query: { incident_id: incidentId } }),
    generate: (incidentId: string, title?: string) =>
      request<IncidentReport>('/reports', {
        method: 'POST',
        body: { incident_id: incidentId, title },
      }),
    download: (id: string, format: 'md' | 'csv' | 'pdf', incidentReference: string) =>
      downloadFile(`/reports/${id}/download`, `${incidentReference}-report.${format}`, { format }),
  },

  users: {
    list: (query: Query = {}) => request<Page<UserSummary>>('/users', { query }),
    assignable: () => request<UserSummary[]>('/users/assignable'),
    create: (body: {
      email: string;
      full_name: string;
      password: string;
      role: 'admin' | 'engineer' | 'viewer';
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
    },
  },
};
