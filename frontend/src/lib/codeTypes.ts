/**
 * Types for the Code Intelligence domain.
 *
 * These mirror the backend schemas exactly. Optional capability flags are
 * surfaced on every screen so the UI can never claim a capability the server
 * has not confirmed.
 */

import type { Page } from './types';

export type { Page };

export interface CodeCapabilities {
  sandbox_execution: boolean;
  sandbox_reason: string;
  demo_scans: boolean;
  github_configured: boolean;
  github_missing_settings: string[];
  ai_investigation: boolean;
  ai_provider: string;
  ai_note: string;
  pull_requests: boolean;
  pull_request_reason: string;
  artifact_storage?: boolean;
  /** Optional deployment capability flags; older servers omit these. */
  website_scanning?: boolean;
  website_scanning_note?: string;
}

export interface CodeSummary {
  repositories: number;
  repositories_active: number;
  repositories_demo: number;
  repositories_by_language: Record<string, number>;
  scans_24h: number;
  scans_queued: number;
  scans_failed_24h: number;
  last_scan_at: string | null;
  findings_open: number;
  findings_critical: number;
  findings_high: number;
  findings_by_severity: Record<string, number>;
  findings_by_status: Record<string, number>;
  findings_by_scanner: Record<string, number>;
  patches_pending_approval: number;
  patches_total: number;
  pull_requests_open: number;
  installations: number;
  capabilities: CodeCapabilities;
}

export interface CodeTrendPoint {
  day: string;
  opened: number;
  fixed: number;
}

export interface CodeTrend {
  window_days: number;
  points: CodeTrendPoint[];
}

export type RepositoryLanguage = 'python' | 'javascript' | 'typescript' | 'java' | 'unknown';

export interface RepositorySummary {
  id: string;
  full_name: string;
  name: string;
  owner: string;
  description: string;
  default_branch: string;
  language: string;
  status: string;
  scan_enabled: boolean;
  is_private: boolean;
  is_demo: boolean;
  detected_manifests?: string[];
  html_url: string | null;
  last_scan_at: string | null;
  website_url?: string | null;
  last_website_scan_at?: string | null;
  created_at: string;
  open_findings: number;
  critical_findings: number;
  scans_7d: number;
  last_scan_status: string | null;
}

export interface RepositoryDetail extends RepositorySummary {
  scanners: string[];
  scan_config: Record<string, unknown>;
  installation_id: string | null;
  github_linked: boolean;
  website_authorized?: boolean;
  website_scan_status?: string | null;
  findings_total: number;
  patches_awaiting_approval: number;
  capabilities: CodeCapabilities;
}

export interface ScanExecution {
  id: string;
  scanner: string;
  status: string;
  exit_code: number | null;
  duration_ms: number | null;
  result_count: number;
  error: string | null;
}

export interface ScanJobSummary {
  id: string;
  repository_id: string;
  repository_full_name: string;
  status: string;
  trigger: string;
  execution_mode: string;
  branch: string;
  commit_sha: string | null;
  requested_scanners: string[];
  progress: number;
  attempts: number;
  queued_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  blocked_reason: string | null;
  error: string | null;
  summary: Record<string, unknown>;
  is_demo: boolean;
  created_at: string;
  /** Audit module keys requested for this scan; older servers omit this. */
  audit_modules?: string[];
}

export interface ScanBlockedCheck {
  scanner: string;
  status: string;
  reason: string;
}

export interface ScanJobDetail extends ScanJobSummary {
  requested_by: ActorRef | null;
  executions: ScanExecution[];
  findings_created: number;
  findings_updated: number;
  stage?: string;
  checks_total?: number;
  checks_completed?: number;
  blocked_checks?: ScanBlockedCheck[];
}

export interface ScanTriggerResponse {
  job: ScanJobSummary;
  deduplicated: boolean;
  capabilities: CodeCapabilities;
}

export interface ActorRef {
  id: string;
  full_name: string;
  email: string;
}

export interface FindingSummary {
  id: string;
  repository_id: string;
  repository_full_name: string;
  rule_id: string;
  title: string;
  category: string;
  severity: string;
  confidence: number;
  kind: string;
  status: string;
  scanner: string;
  file_path: string;
  start_line: number | null;
  end_line: number | null;
  occurrence_count: number;
  first_seen_at: string;
  last_seen_at: string;
  assigned_to: ActorRef | null;
  is_demo: boolean;
  affected_layers?: string[];
  primary_layer?: string;
  business_impact?: string;
  false_positive_considerations?: string[];
  detection_source?: string;
}

export interface FindingOccurrence {
  id: string;
  scan_job_id: string | null;
  commit_sha: string | null;
  branch: string;
  file_path: string;
  start_line: number | null;
  snippet: string;
  detected_at: string;
  is_demo: boolean;
}

export interface FindingEvent {
  id: string;
  event_type: string;
  message: string;
  actor: ActorRef | null;
  data: Record<string, unknown>;
  created_at: string;
}

export interface FindingComment {
  id: string;
  body: string;
  author: ActorRef | null;
  created_at: string;
}

export interface PatchSummary {
  id: string;
  repository_id: string;
  repository_full_name: string;
  finding_id: string;
  finding_title: string;
  status: string;
  title: string;
  summary: string;
  branch_name: string;
  base_commit_sha: string | null;
  risk_level: string;
  files_changed: number;
  additions: number;
  deletions: number;
  generated_by: string;
  provider: string;
  validation_status: string | null;
  validation_blocked?: boolean;
  created_at: string;
}

export interface PatchFile {
  id: string;
  path: string;
  change_type: string;
  additions: number;
  deletions: number;
  diff: string;
}

export interface PatchValidation {
  id: string;
  status: string;
  mode: string;
  checks: { name: string; status: string; detail: string }[];
  tests_status: string;
  tests_run: number;
  tests_failed: number;
  output: string;
  sandbox_runner: string | null;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
}

export interface PatchApproval {
  id: string;
  status: string;
  comment: string;
  acknowledged_tests_not_run: boolean;
  requested_by: ActorRef | null;
  decided_by: ActorRef | null;
  decided_at: string | null;
  created_at: string;
}

export interface CodeInvestigation {
  id: string;
  finding_id: string;
  status: string;
  provider: string;
  model: string;
  summary: string;
  root_cause: string;
  reasoning: string;
  confidence: number;
  evidence: Record<string, unknown>[];
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  created_at: string;
  ai_generated: boolean;
  affected_component?: string;
  business_impact?: string;
  recommended_remediation?: string;
  validation_steps?: string[];
  auto_remediation_safe?: boolean;
  requires_manual_investigation?: boolean;
  affected_layers?: string[];
  analysis_mode?: string;
  issue?: string;
  why_happening?: string;
  technical_root_cause?: string;
  where_exactly?: string;
  supporting_evidence?: string[];
  security_impact?: string;
  confidence_analysis?: string;
  developer_action?: string[];
}

export interface CodeInvestigationSummary extends CodeInvestigation {
  finding_title: string;
  repository_id: string | null;
  repository_full_name: string;
}

export interface PullRequestRecord {
  id: string;
  repository_id: string;
  patch_id: string;
  finding_id: string;
  status: string;
  number: number | null;
  url: string | null;
  head_branch: string;
  base_branch: string;
  title: string;
  body: string;
  blocked_reason: string | null;
  error: string | null;
  created_at: string;
  last_synced_at: string | null;
}

export interface SourceVerificationCreate {
  file_path: string;
  start_line: number;
  end_line?: number | null;
  commit_sha?: string;
  repository_url?: string;
  affected_directives?: string[];
  token?: string;
  script_execution_relaxed?: boolean | null;
  verification_method?: string;
  notes?: string;
  current_line?: string;
  recommended_line?: string;
  suggested_diff?: string;
}

export interface SourceVerificationResponse {
  verified: boolean;
  file_path: string;
  start_line: number;
  end_line?: number | null;
  commit_sha: string;
  repository_url: string;
  affected_directives: string[];
  token: string;
  script_execution_relaxed?: boolean | null;
  verification_method: string;
  notes: string;
  current_line: string;
  recommended_line: string;
  suggested_diff: string;
  verified_by: ActorRef | null;
  verified_at: string | null;
  event_id: string | null;
}

export interface FindingDetail extends FindingSummary {
  description: string;
  snippet: string;
  evidence: Record<string, unknown>;
  remediation_hint: string;
  branch: string;
  commit_sha: string | null;
  repository: RepositorySummary | null;
  occurrences: FindingOccurrence[];
  events: FindingEvent[];
  comments: FindingComment[];
  patches: PatchSummary[];
  investigations: CodeInvestigation[];
  source_verification?: SourceVerificationResponse | null;
}

export interface PatchDetail extends PatchSummary {
  diff: string;
  rationale: string;
  validation_summary?: Record<string, unknown>;
  files: PatchFile[];
  validations: PatchValidation[];
  approvals: PatchApproval[];
  pull_request: PullRequestRecord | null;
  capabilities: CodeCapabilities | null;
}

export interface GithubStatus {
  configured: boolean;
  missing_settings: string[];
  app_slug: string | null;
  install_url: string | null;
  webhook_path: string;
  installations: number;
  repositories: number;
  docs: string;
  note: string;
}

export interface GithubInstallation {
  id: string;
  installation_id: number;
  account_login: string;
  account_type: string;
  status: string;
  repository_selection: string;
  permissions: Record<string, unknown>;
  suspended_at: string | null;
  last_synced_at: string | null;
  created_at: string;
}

export interface GithubRepoSelection {
  github_repo_id: number;
  full_name: string;
  default_branch: string;
  private: boolean;
  language: string | null;
  html_url: string | null;
  clone_url: string | null;
  description: string;
  archived: boolean;
}

export interface GithubDiscovery {
  installation_id: number;
  account_login: string;
  total: number;
  repositories: GithubRepoSelection[];
  note: string;
}

export interface FixProposalRequest {
  instructions?: string;
  file_content?: string;
  base_commit_sha?: string;
}

export type AuditModuleStatus =
  | 'supported'
  | 'partial'
  | 'requires_configuration'
  | 'unsupported';

export interface AuditCheck {
  key: string;
  name: string;
  status: 'supported' | 'requires_configuration' | 'unsupported';
  mode: string;
  note: string;
}

export interface AuditModule {
  key: string;
  name: string;
  description: string;
  layer: string;
  status: AuditModuleStatus;
  checks: AuditCheck[];
  scanners: string[];
  requirements: string[];
  notes: string;
}

export interface WebsiteTestRequest {
  url: string;
  authorized: boolean;
}

export interface WebsiteTestResponse {
  valid: boolean;
  normalized_url: string | null;
  host: string | null;
  authorization_confirmed: boolean;
  connection_test: string;
  reachability: string;
  eligible_for_website_audit: boolean;
  limitations: string[];
  note: string;
  error: string | null;
}

export interface GithubConnectionTestResponse {
  configured: boolean;
  verified: boolean;
  installation_id: number;
  account_login: string | null;
  account_type: string | null;
  permissions: Record<string, unknown>;
  repository_selection: string | null;
  status: string;
  last_synced_at: string | null;
  message: string;
}

export interface DeveloperPromptResponse {
  finding_id: string;
  rule_id: string;
  title: string;
  severity: string;
  confidence: number;
  category: string;
  affected_layers: string[];
  primary_layer: string;
  analysis_mode: string;
  provider: string;
  ai_generated: boolean;
  recommended_solution: string;
  location_verified: boolean;
  location: string;
  implementation_explanation: string;
  developer_prompt: string;
  patch_available: boolean;
  suggested_patch: string | null;
  patch_id: string | null;
  test_cases: string[];
  validation_instructions: string[];
  regression_risk: string;
  limitations: string[];
  source_verification?: SourceVerificationResponse | null;
}

export interface AuditReportFinding {
  finding_id: string;
  rule_id: string;
  title: string;
  severity: string;
  confidence: number;
  category: string;
  status: string;
  scanner: string;
  kind: string;
  repository_full_name: string;
  affected_layers: string[];
  primary_layer: string;
  location: string;
  file_path: string;
  start_line: number | null;
  end_line: number | null;
  evidence: Record<string, unknown>;
  description: string;
  business_impact: string;
  false_positive_considerations: string[];
  detection_source: string;
  root_cause: string;
  developer_instructions: string[];
  recommended_remediation: string;
  suggested_fix: string | null;
  validation_status: string;
  last_seen_at: string | null;
}

export interface AuditReportValidation {
  sandbox_available: boolean;
  sandbox_note: string;
  static_only_note: string;
  patches_total: number;
  patches_blocked: number;
  patches_passed: number;
  patches_pending: number;
}

export interface AuditReportResponse {
  generated_at: string;
  generated_by: string;
  scope_repository_id: string | null;
  scope_repository_full_name: string;
  targets: string[];
  executive_summary: string;
  counts_by_severity: Record<string, number>;
  counts_by_layer: Record<string, number>;
  counts_by_status: Record<string, number>;
  findings: AuditReportFinding[];
  modules: AuditModule[];
  unsupported_checks: string[];
  validation: AuditReportValidation;
  recommendations: string[];
  residual_risks: string[];
  markdown: string;
}

export interface CodeAuditEvent {
  id: string;
  repository_id: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  description: string;
  actor_label: string;
  data: Record<string, unknown>;
  created_at: string;
}

export interface ScannerSpec {
  key: string;
  name: string;
  languages: string[];
  category: string;
  command: string[];
  config_files: string[];
  produces: string;
  requires_network: boolean;
  notes: string;
}

export interface CodeSettings {
  capabilities: CodeCapabilities;
  scanners: ScannerSpec[];
  limits: {
    scan_lease_seconds: number;
    scan_max_attempts: number;
    worker_poll_seconds: number;
    demo_scans_enabled: boolean;
    artifact_dir: string;
  };
  sandbox: {
    execution_enabled: boolean;
    available: boolean;
    image: string;
    timeout_seconds: number;
    memory_mb: number;
    cpu_limit: number;
    network_disabled: boolean;
  };
  github: {
    configured: boolean;
    missing_settings: string[];
    webhook_path: string;
  };
}
