const API_URL = (
  process.env.NEXT_PUBLIC_API_URL ||
  "http://localhost:8000"
).replace(/\/$/, "");

export interface HealthStatus {
  status: string;
  llm_provider: string;
  llm_model: string;
  llm_is_mock: boolean;
  data_mode: string;
  gcp_configured: boolean;
  mode_banner: string;
  advisory_only: boolean;
  notes: string[];
}

export interface Scenario {
  scenario_id: string;
  title: string;
  description: string;
}

export interface InvestigationSummary {
  id?: string;
  investigation_id?: string;
  title?: string;
  outcome?: string;
  status?: string;
  [key: string]: unknown;
}

export interface Investigation {
  investigation_id?: string;
  id?: string;
  signal?: Record<string, unknown>;
  graph?: {
    nodes?: Array<Record<string, unknown>>;
    edges?: Array<Record<string, unknown>>;
    suspected_origin?: string;
    affected_components?: string[];
    propagation_paths?: unknown[];
  };
  hypotheses?: Array<Record<string, unknown>>;
  challenge?: Record<string, unknown>;
  report?: Record<string, unknown>;
  remediation?: Array<Record<string, unknown>>;
  approval_package?: Record<string, unknown>;
  trace?: Array<Record<string, unknown>>;
  timeline?: Array<Record<string, unknown>>;
  evidence?: Array<Record<string, unknown>>;
  metadata?: Record<string, unknown>;
  errors?: string[];
  [key: string]: unknown;
}

async function request<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...options.headers,
    },
    cache: "no-store",
  });

  if (!response.ok) {
    const message = await response.text();
    throw new Error(
      `API error ${response.status}: ${message || response.statusText}`
    );
  }

  return response.json() as Promise<T>;
}

export const api = {
  health: () =>
    request<HealthStatus>("/api/health"),

  scenarios: () =>
    request<Scenario[]>("/api/scenarios"),

  investigations: () =>
    request<InvestigationSummary[]>("/api/investigations"),

  investigation: (id: string) =>
    request<Investigation>(`/api/investigations/${encodeURIComponent(id)}`),

  investigateScenario: (scenarioId: string) =>
    request<Investigation>(
      `/api/investigations/scenario/${encodeURIComponent(scenarioId)}`,
      { method: "POST" }
    ),

  investigateCustom: (
    signal: Record<string, unknown>,
    files?: Record<string, string>
  ) =>
    request<Investigation>("/api/investigations", {
      method: "POST",
      body: JSON.stringify({ signal, files }),
    }),

  audit: (id: string) =>
    request<Array<Record<string, unknown>>>(
      `/api/investigations/${encodeURIComponent(id)}/audit`
    ),

  decide: (
    id: string,
    passportId: string,
    status: "approved" | "rejected",
    actor: string,
    note: string
  ) =>
    request<Record<string, unknown>>(
      `/api/investigations/${encodeURIComponent(id)}/approvals/${encodeURIComponent(passportId)}`,
      {
        method: "POST",
        body: JSON.stringify({ status, actor, note }),
      }
    ),

  exportJson: (id: string) =>
    request<Record<string, unknown>>(
      `/api/investigations/${encodeURIComponent(id)}/export.json`
    ),

  exportHtmlUrl: (id: string) =>
    `${API_URL}/api/investigations/${encodeURIComponent(id)}/export.html`,
};


