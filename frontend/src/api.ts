export const STRATEGIES = {
  bm25: "BM25 keyword", dense: "Dense vector", hybrid: "Hybrid RRF",
  rerank: "Hybrid + reranker", rewrite: "Hybrid + query rewrite",
} as const;
export type Strategy = keyof typeof STRATEGIES;
export type Role = "admin" | "engineer" | "maintenance" | "viewer";
export type Identity = { sub: string; role: Role; iat: number; exp: number };
export type Query = { query: string; strategy: Strategy; top_k?: number; document_id?: string; version?: string };
export type Citation = {
  source_id: string; document_id: string; document_name: string; filename: string;
  version: string; page_number: number; chunk_id: string; excerpts: string[];
};
export type Answer = {
  answer: string; status: "answered" | "abstained" | "conflict"; reason: string | null;
  citations: Citation[]; model: string; evidence_count: number;
  conflicts: { kind: string; machine_id: string; values: string[]; citation_ids: string[] }[];
  attempts: { wall_ms: number; input_tokens: number | null; output_tokens: number | null }[];
};
export type DocumentRecord = {
  artifact_id: string; document_id: string; file: string; title: string; document_type: string;
  machine_id: string; version: string; department: string; classification: string; effective_date: string;
  authorized_roles: string[]; status: "current" | "issued" | "superseded"; page_count: number; sha256: string;
};
export const CORPUS_ROLES = [
  "Simulation Technician", "Training Engineer", "Maintenance Planner", "Quality Reviewer",
  "Simulation Operator", "Shift Coach", "Incident Reviewer",
] as const;
export type UploadMetadata = {
  document_id: string; version: string; title: string; document_type: string; machine_id: string;
  department: string; effective_date: string; authorized_roles: (typeof CORPUS_ROLES)[number][];
  synthetic: true; supersedes?: string;
};
export type Job = {
  job_id: string; artifact_id: string; operation: "upload" | "delete";
  status: "queued" | "running" | "succeeded" | "failed"; error_code: string | null; updated_at: string;
};
export type Readiness = { status: "ready" | "degraded"; dependencies: Record<string, boolean> };
export type Metric = { family: string; metric: string; mean: number; n: number };
export type Quality = {
  strategy: Strategy; split: string; category: string; questions: number; requests_with_errors: number;
  statuses: Record<string, number>; errors: Record<string, number>; missing: Record<string, number>; metrics: Metric[];
};
export type Benchmark = {
  experiment: { corpus_version?: string; config?: { top_k?: number; split?: string } };
  quality: Quality[];
};
export type Monitoring = {
  scope: "current_process"; started_at: string; requests: number; client_errors: number; server_errors: number;
  latency_sample_count: number; p50_ms: number | null; p95_ms: number | null;
  endpoints: { endpoint: string; requests: number; errors: number }[];
  recent: { observed_at: string; duration_ms: number; status: number }[];
  generation_attempts: number; generation_errors: number;
  input_tokens: number | null; output_tokens: number | null; last_model: string | null;
};
type ErrorPayload = { error?: { code: string; message: string; request_id: string } };

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public requestId?: string) {
    super(message);
  }
}

export function messageFor(error: unknown): string {
  if (error instanceof ApiError) return error.requestId ? `${error.message} Request ID ${error.requestId}.` : error.message;
  return "Could not reach the local service. Check that the backend is running.";
}

function toError(response: Response, body: ErrorPayload = {}): ApiError {
  return new ApiError(
    response.status, body.error?.code ?? "request_failed", body.error?.message ?? `Request failed (${response.status}).`,
    body.error?.request_id ?? response.headers.get("X-Request-ID") ?? undefined,
  );
}

export async function* readEvents(stream: ReadableStream<Uint8Array>) {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      for (let delimiter = /\r?\n\r?\n/.exec(buffer); delimiter; delimiter = /\r?\n\r?\n/.exec(buffer)) {
        const lines = buffer.slice(0, delimiter.index).split(/\r?\n/);
        buffer = buffer.slice(delimiter.index + delimiter[0].length);
        const event = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
        const data = lines.filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trimStart()).join("\n");
        if (event && data) yield { event, data };
      }
      if (done) return;
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

export class Api {
  constructor(private token = "", private onExpired?: () => void) {}

  private async request(path: string, init?: RequestInit): Promise<Response> {
    const headers = new Headers(init?.headers);
    if (this.token) headers.set("Authorization", `Bearer ${this.token}`);
    const response = await fetch(`/api/v1${path}`, { ...init, headers });
    if (response.status === 401 && this.token) this.onExpired?.();
    if (!response.ok) {
      const body = await response.json().catch(() => ({})) as ErrorPayload;
      throw toError(response, body);
    }
    return response;
  }

  private async json<T>(path: string, init?: RequestInit): Promise<T> {
    return await (await this.request(path, init)).json() as T;
  }

  session(signal?: AbortSignal) { return this.json<Identity>("/session", { signal }); }
  live(signal?: AbortSignal) { return this.json<{ status: "ok" }>("/health/live", { signal }); }
  async readiness(signal?: AbortSignal): Promise<Readiness> {
    const response = await fetch("/api/v1/health/ready", { signal });
    const data = await response.json() as Readiness & ErrorPayload;
    if ((response.ok || response.status === 503) && (data.status === "ready" || data.status === "degraded")) return data;
    throw toError(response, data);
  }

  async documents(signal?: AbortSignal): Promise<DocumentRecord[]> {
    const all: DocumentRecord[] = [];
    while (true) {
      const result = await this.json<{ documents: DocumentRecord[]; total: number }>(
        `/documents?offset=${all.length}&limit=100`, { signal },
      );
      all.push(...result.documents);
      if (all.length >= result.total || !result.documents.length) return all;
    }
  }
  upload(pdf: File, metadata: UploadMetadata) {
    const data = new FormData();
    data.append("file", pdf);
    data.append("metadata", JSON.stringify(metadata));
    return this.json<Job>("/documents", { method: "POST", body: data });
  }
  job(id: string, signal?: AbortSignal) { return this.json<Job>(`/jobs/${encodeURIComponent(id)}`, { signal }); }
  remove(id: string) { return this.json<Job>(`/documents/${encodeURIComponent(id)}`, { method: "DELETE" }); }
  async pdf(id: string, signal: AbortSignal) {
    return (await this.request(`/documents/${encodeURIComponent(id)}/pdf`, { signal })).blob();
  }
  benchmark(mode: "retrieval" | "full", signal: AbortSignal) { return this.json<Benchmark>(`/evaluation/${mode}`, { signal }); }
  monitoring(signal: AbortSignal) { return this.json<Monitoring>("/monitoring", { signal }); }

  async answer(query: Query, status: () => void, signal: AbortSignal): Promise<Answer> {
    const response = await this.request("/chat/stream", {
      method: "POST", headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(query), signal,
    });
    if (!response.body) throw new ApiError(502, "stream_unavailable", "The answer stream is unavailable.");
    for await (const { event, data } of readEvents(response.body)) {
      if (event === "progress") status();
      if (event === "error") throw toError(response, JSON.parse(data) as ErrorPayload);
      if (event === "final") return JSON.parse(data) as Answer;
    }
    throw new ApiError(502, "stream_incomplete", "The stream ended before a validated answer arrived.");
  }
}

export const percent = (value: number) => `${(value * 100).toFixed(1)}%`;
export const label = (value: string) => value.replaceAll("_", " ");
