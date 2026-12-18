/** Shared API types. Mirrors the FastAPI response models in `backend/app/schemas`. */

export type Role = 'admin' | 'engineer';

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface UserSummary {
  id: string;
  email: string;
  full_name: string;
  roles: string[];
  is_active: boolean;
  organization_id: string;
  created_at: string;
  last_login_at: string | null;
}

export interface OrganizationSummary {
  id: string;
  name: string;
  slug: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_at: string;
  user: UserSummary;
  organization?: OrganizationSummary | null;
}

/* ---------------------------------------------------------------------- audit */

export interface AuditEvent {
  id: string;
  actor_type: string;
  actor_user_id: string | null;
  actor_label: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  description: string;
  ip_address: string | null;
  request_id: string | null;
  data: Record<string, unknown>;
  created_at: string;
}

export interface AuditSummary {
  total_events: number;
  top_actions: { action: string; count: number }[];
  available_actions: string[];
}

export type PricingStatus = 'priced' | 'unpriced' | 'zero_usage' | 'usage_unknown';

export interface LLMUsage {
  id: string;
  agent_run_id: string | null;
  agent_name: string | null;
  provider: string;
  model: string;
  operation: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  latency_ms: number;
  estimated_cost_usd: number;
  pricing_status?: PricingStatus;
  success: boolean;
  error_message: string | null;
  created_at: string;
}

export interface UsageSummary {
  calls: number;
  total_tokens: number;
  estimated_cost_usd: number;
  average_latency_ms: number;
  failures: number;
  unpriced_calls?: number;
  priced_calls?: number;
  zero_usage_calls?: number;
  usage_unknown_calls?: number;
  cost_complete?: boolean;
  by_agent: {
    agent_name: string;
    calls: number;
    total_tokens: number;
    estimated_cost_usd: number;
    unpriced_calls?: number;
    priced_calls?: number;
    zero_usage_calls?: number;
    usage_unknown_calls?: number;
    cost_complete?: boolean;
  }[];
}
