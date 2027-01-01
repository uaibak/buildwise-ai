export type AIMode = "BYOAI" | "MANAGED";
export type ProviderType =
  | "openai"
  | "anthropic"
  | "gemini"
  | "ollama"
  | "lm_studio"
  | "custom_openai";
export type EstimateClassification = "PRELIMINARY" | "DETAILED" | "PROFESSIONALLY_REVIEWED";

export interface ApiErrorBody {
  code: string;
  message: string;
  recovery_action: string;
  details: Record<string, unknown>;
}

export interface ApiEnvelope<T> {
  data: T;
  meta: { request_id: string };
  error: ApiErrorBody | null;
}

export interface TokenData {
  access_token: string;
  token_type: string;
  expires_in: number;
  organization_id: string;
}

export interface AIPreferences {
  scope: "USER" | "ORGANIZATION" | "PROJECT";
  mode: AIMode;
  allowed_modes: AIMode[];
  provider_type: ProviderType;
  provider_connection_id: string | null;
  model_id: string | null;
  require_mode_switch_confirmation: boolean;
  third_party_disclosure_ack: boolean;
}

export interface ProviderConnection {
  id: string;
  provider_type: ProviderType;
  display_name: string;
  endpoint_url: string | null;
  is_custom_endpoint: boolean;
  masked_credential_hint: string;
  status: string;
  last_tested_at: string | null;
  last_error_code: string | null;
  is_managed: boolean;
  is_revoked: boolean;
}

export interface AIModelInfo {
  id: string;
  model_id: string;
  display_name: string;
  provider_type: ProviderType;
  is_enabled: boolean;
  is_managed_available: boolean;
  health_status: string;
  input_cost_per_1m_usd: number;
  output_cost_per_1m_usd: number;
}

export interface UsageRow {
  provider_type: ProviderType;
  model_id: string;
  ai_mode: AIMode;
  requests: number;
  total_tokens: number;
  estimated_cost_usd: string;
  task_type?: string;
}

export interface ManagedQuota {
  quota_id: string;
  plan_name?: string;
  credits_remaining_usd: string;
  credits_used_usd?: string;
  credit_limit_usd?: string;
  tokens_remaining: number;
  tokens_used?: number;
  token_limit?: number;
  period_end?: string;
}

export interface AIRequestResponse {
  id?: string;
  status: string;
  mode: AIMode;
  provider_type: ProviderType;
  model_id: string;
  content: string;
  classification: EstimateClassification;
  estimate_disclaimer: string;
  third_party_disclosed: boolean;
  requires_confirmation?: boolean;
  pending_confirmation_id?: string | null;
  tool_results?: unknown;
  usage?: { prompt_tokens: number; completion_tokens: number; total_tokens: number };
}

export interface ToolSpec {
  name: string;
  purpose: string;
  state_changing: boolean;
  required_permission: string;
  input_schema: Record<string, unknown>;
}

export interface AdminHealth {
  cache_backend: string;
  rate_limit_requests_per_minute: number;
  health_failure_threshold: number;
  health_cooldown_seconds: number;
  models: Array<{
    model_id: string;
    health_status: string;
    circuit_state: string;
    consecutive_failures: number;
    last_error_code: string | null;
  }>;
  recent_events: Array<{
    provider_type: string;
    model_id: string | null;
    previous_status: string;
    new_status: string;
    previous_circuit_state: string;
    new_circuit_state: string;
    error_code: string | null;
    reason: string | null;
    occurred_at: string;
  }>;
}
