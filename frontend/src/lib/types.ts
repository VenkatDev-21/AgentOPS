/** Shared API types. Mirrors the FastAPI response models in `backend/app/schemas`. */

export type Role = 'admin' | 'engineer' | 'viewer';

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

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_at: string;
  user: UserSummary;
}

export interface UserRef {
  id: string;
  full_name: string;
  email: string;
}

export interface ServiceRef {
  id: string;
  name: string;
  slug: string;
  status: string;
  environment: string;
}

/* ------------------------------------------------------------------ incidents */

export type Severity = 'critical' | 'high' | 'medium' | 'low' | 'info';

export interface IncidentListItem {
  id: string;
  reference: string;
  title: string;
  severity: string;
  status: string;
  source: string;
  service: ServiceRef | null;
  assigned_to: UserRef | null;
  detected_at: string;
  resolved_at: string | null;
  is_sample: boolean;
  tags: string[];
  created_at: string;
}

export interface TimelineEntry {
  id: string;
  event_type: string;
  message: string;
  actor_type: string;
  actor: UserRef | null;
  data: Record<string, unknown>;
  created_at: string;
}

export interface Alert {
  id: string;
  name: string;
  description: string;
  severity: string;
  status: string;
  source: string;
  service: ServiceRef | null;
  fingerprint: string;
  triggered_at: string;
  resolved_at: string | null;
  labels: Record<string, unknown>;
  is_sample: boolean;
}

export interface IncidentDetail extends IncidentListItem {
  description: string;
  created_by: UserRef | null;
  acknowledged_at: string | null;
  closed_at: string | null;
  impact_summary: string;
  root_cause_summary: string | null;
  root_cause_confidence: number | null;
  updated_at: string;
  timeline: TimelineEntry[];
  alerts: Alert[];
  latest_agent_run_id: string | null;
  latest_report_id: string | null;
  latest_plan_id: string | null;
}

/* ------------------------------------------------------------------- services */

export interface Service {
  id: string;
  name: string;
  slug: string;
  description: string;
  environment: string;
  endpoint: string | null;
  health_check_path: string;
  owner_email: string | null;
  team: string | null;
  status: string;
  last_health_check_at: string | null;
  response_time_ms: number | null;
  error_rate: number | null;
  uptime_percentage: number | null;
  health_check_enabled: boolean;
  check_interval_seconds: number;
  is_simulated: boolean;
  tags: string[];
  open_incident_count: number;
  created_at: string;
  updated_at: string;
}

export interface GraphNode {
  id: string;
  name: string;
  slug: string;
  status: string;
  environment: string;
  team: string | null;
  open_incident_count: number;
  response_time_ms: number | null;
  error_rate: number | null;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  dependency_type: string;
  is_critical: boolean;
}

export interface ServiceGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  cycles: string[][];
  generated_at: string;
}

export interface Dependency {
  id: string;
  upstream: ServiceRef;
  downstream: ServiceRef;
  dependency_type: string;
  is_critical: boolean;
  description: string;
}

export interface ImpactAnalysis {
  service: ServiceRef;
  dependents: ServiceRef[];
  dependencies: ServiceRef[];
  dependent_hops: Record<string, number>;
  dependency_hops: Record<string, number>;
  affected_incident_count: number;
}

export interface HealthCheckResult {
  service_id: string;
  service_name: string;
  status: string;
  checked_at: string;
  latency_ms: number | null;
  simulated: boolean;
  message: string;
}

/* ----------------------------------------------------------------------- logs */

export interface LogSource {
  id: string;
  name: string;
  source_type: string;
  original_filename: string | null;
  file_format: string;
  size_bytes: number;
  checksum: string | null;
  status: string;
  event_count: number;
  parsed_count: number;
  skipped_count: number;
  error_message: string | null;
  is_sample: boolean;
  created_at: string;
}

export interface LogEvent {
  id: string;
  log_source_id: string | null;
  incident_id: string | null;
  timestamp: string;
  level: string;
  service_name: string | null;
  hostname: string | null;
  source: string;
  message: string;
  correlation_id: string | null;
  request_id: string | null;
  fingerprint: string;
  extra: Record<string, unknown>;
  is_sample: boolean;
}

export interface LogUploadSummary {
  source: LogSource;
  redaction_counts: Record<string, number>;
  truncated: boolean;
  filename: string;
}

export interface LogStats {
  total_events: number;
  by_level: Record<string, number>;
  top_services: { service_name?: string; count?: number; [key: string]: unknown }[];
  top_patterns: { pattern?: string; count?: number; [key: string]: unknown }[];
}
/* ------------------------------------------------------------------ dashboard */

export interface DashboardSummary {
  generated_at: string;
  window_days: number;
  active_incidents: number;
  critical_active_incidents: number;
  unassigned_active_incidents: number;
  incidents_created: number;
  incidents_resolved: number;
  open_alerts: number;
  pending_approvals: number;
  services_total: number;
  services_impacted: number;
  mtta_minutes: number | null;
  mttr_minutes: number | null;
  log_events_window: number;
  error_events_window: number;
  agent_runs_window: number;
  agent_success_rate: number | null;
  tokens_used_window: number;
  estimated_cost_window: number;
  service_health: Record<string, number>;
  deltas: Record<string, number | null>;
}

export interface TrendPoint {
  date: string;
  created: number;
  resolved: number;
  severity_weight: number;
}

export interface TrendResponse {
  days: number;
  points: TrendPoint[];
}

export interface BreakdownItem {
  key: string;
  label: string;
  count: number;
}

export interface BreakdownResponse {
  severity: BreakdownItem[];
  status: BreakdownItem[];
  services: BreakdownItem[];
  log_levels: BreakdownItem[];
}

export interface AgentPerformanceRow {
  agent_name: string;
  steps: number;
  avg_duration_ms: number | null;
  total_tokens: number;
  failed_steps: number;
  last_run_at: string | null;
}

export interface AgentPerformanceResponse {
  window_days: number;
  runs: number;
  completed_runs: number;
  failed_runs: number;
  avg_run_seconds: number | null;
  total_tokens: number;
  estimated_cost_usd: number;
  rows: AgentPerformanceRow[];
}

export interface LogOverview {
  window_hours: number;
  total_events: number;
  error_events: number;
  distinct_services: number;
  by_level: BreakdownItem[];
  top_error_services: BreakdownItem[];
}

/* --------------------------------------------------------------- knowledge */

export interface KnowledgeDocument {
  id: string;
  title: string;
  filename: string;
  doc_type: string;
  description: string;
  tags: string[];
  size_bytes: number;
  checksum: string;
  status: string;
  chunk_count: number;
  error_message: string | null;
  is_sample: boolean;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeChunk {
  id: string;
  chunk_index: number;
  content: string;
  section_title: string | null;
  page_number: number | null;
  char_count: number;
  token_estimate: number;
  quality_score: number | null;
}

export interface KnowledgeStats {
  documents: number;
  chunks: number;
  total_chars: number;
  by_status: Record<string, number>;
  by_type: Record<string, number>;
  top_tags: { tag?: string; count?: number; [key: string]: unknown }[];
}

export interface KnowledgeHit {
  document_id: string;
  document_title: string;
  chunk_id: string;
  chunk_index: number;
  section_title: string | null;
  page_number: number | null;
  content: string;
  score: number;
  vector_score: number;
  keyword_score: number;
}

export interface KnowledgeSearchResponse {
  query: string;
  took_ms: number;
  hits: KnowledgeHit[];
}

/* ------------------------------------------------------------- investigations */

export interface AgentInfo {
  name: string;
  title: string;
  order: number;
  description: string;
}

export interface AgentCatalog {
  agents: AgentInfo[];
  provider: { provider: string; model: string; live: boolean; configured: boolean };
}

export interface AgentStep {
  id: string;
  sequence: number;
  agent_name: string;
  status: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  input_summary: string;
  output: Record<string, unknown>;
  evidence_ids: string[];
  tools_used: string[];
  tokens_used: number;
  model: string | null;
  retry_count: number;
  error_message: string | null;
}

export interface Evidence {
  id: string;
  kind: string;
  title: string;
  description: string;
  source_type: string;
  source_id: string | null;
  source_ref: Record<string, unknown>;
  relevance: number;
  observed_at: string | null;
  sequence: number;
}

export interface AgentRunListItem {
  id: string;
  incident_id: string;
  status: string;
  current_agent: string | null;
  verification_outcome: string | null;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  llm_provider: string | null;
  total_tokens: number;
  estimated_cost_usd: number;
  created_at: string;
}

export interface AgentRun extends AgentRunListItem {
  workflow_version: string;
  scope: Record<string, unknown>;
  resume_count: number;
  error_message: string | null;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  plan_id: string | null;
  report_id: string | null;
  steps: AgentStep[];
  evidence: Evidence[];
}

/* ---------------------------------------------------------------- remediation */

export interface Approval {
  id: string;
  incident_id: string;
  plan_id: string;
  action_id: string | null;
  requested_by_agent: string;
  reason: string;
  evidence_summary: unknown[];
  risks: string[];
  expected_result: string;
  rollback_procedure: string;
  required_role: string;
  status: string;
  decided_by_id: string | null;
  decided_at: string | null;
  decision_comment: string | null;
  expires_at: string | null;
  consumed_at: string | null;
  created_at: string;
}

export interface ApprovalListItem extends Approval {
  incident_reference: string | null;
  incident_title: string | null;
  incident_severity: string | null;
  plan_title: string | null;
  action_title: string | null;
  action_type: string | null;
  is_expired: boolean;
}

export interface ApprovalDecisionResult {
  approval: Approval;
  plan_status: string | null;
  pending_approvals: number;
  resumed_run_id: string | null;
  run_status: string | null;
  resume_error: string | null;
}

export interface ApprovalQueue {
  pending: number;
  overdue: number;
}

export interface RemediationAction {
  id: string;
  sequence: number;
  action_type: string;
  title: string;
  description: string;
  parameters: Record<string, unknown>;
  risk_level: string;
  requires_approval: boolean;
  status: string;
  target_service_id: string | null;
  expected_result: string;
  rollback_guidance: string | null;
  execution_count: number;
  last_execution_status: string | null;
}

export interface RemediationPlan {
  id: string;
  incident_id: string;
  agent_run_id: string | null;
  title: string;
  summary: string;
  status: string;
  risk_level: string;
  requires_approval: boolean;
  created_by_agent: string;
  root_cause_reference: string | null;
  rollback_steps: string[];
  verification_criteria: string[];
  runbook_references: string[];
  estimated_duration_seconds: number | null;
  created_at: string;
  updated_at: string;
  actions: RemediationAction[];
  approvals: Approval[];
}

export interface RemediationPlanSummary {
  id: string;
  incident_id: string;
  agent_run_id: string | null;
  title: string;
  status: string;
  risk_level: string;
  requires_approval: boolean;
  action_count: number;
  pending_approvals: number;
  estimated_duration_seconds: number | null;
  created_at: string;
}

export interface ActionExecution {
  id: string;
  action_id: string;
  plan_id: string;
  incident_id: string;
  status: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  output: string;
  result: Record<string, unknown>;
  error_message: string | null;
  is_simulated: boolean;
  metrics_before: Record<string, unknown>;
  metrics_after: Record<string, unknown>;
}

/* -------------------------------------------------------------------- reports */

export interface ReportListItem {
  id: string;
  incident_id: string;
  agent_run_id: string | null;
  report_type: string;
  status: string;
  title: string;
  summary: string;
  version: number;
  generated_by_agent: string;
  is_sample: boolean;
  created_at: string;
}

export interface IncidentReport extends ReportListItem {
  content: Record<string, unknown>;
  content_markdown: string;
  generated_by_id: string | null;
  updated_at: string;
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
  by_agent: { agent_name: string; calls: number; total_tokens: number; estimated_cost_usd: number }[];
}
