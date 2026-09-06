export interface ProblemDetails { title?: string; status?: number; detail?: string; code?: string }
export class ApiProblem extends Error {
  readonly title: string; readonly status: number; readonly detail?: string; readonly code?: string;
  constructor(problem: ProblemDetails, fallbackStatus: number) {
    const status = problem.status ?? fallbackStatus;
    const title = problem.title ?? `请求失败 (${status})`;
    super(problem.detail ?? title);
    this.name = "ApiProblem"; this.status = status; this.title = title;
    this.detail = problem.detail; this.code = problem.code;
  }
  static async fromResponse(response: Response) {
    const isJson = (response.headers.get("content-type") ?? "").includes("json");
    const body = isJson ? await response.json().catch(() => ({})) : { detail: await response.text().catch(() => "") };
    return new ApiProblem(typeof body === "object" && body !== null ? body as ProblemDetails : {}, response.status);
  }
}
export const apiBase = (import.meta.env.VITE_API_BASE_URL ?? "/api").replace(/\/$/, "");
const csrfMethods = new Set(["POST", "PUT", "PATCH", "DELETE"]);

function readCookie(name: string): string | undefined {
  if (typeof document === "undefined") return undefined;
  const prefix = `${encodeURIComponent(name)}=`;
  const match = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(prefix));
  return match ? decodeURIComponent(match.slice(prefix.length)) : undefined;
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body != null && !(init.body instanceof FormData) && !headers.has("content-type")) headers.set("content-type", "application/json");
  const method = (init.method ?? "GET").toUpperCase();
  if (csrfMethods.has(method) && !headers.has("X-CSRF-Token")) {
    const csrfToken = readCookie("csrf_token");
    if (csrfToken) headers.set("X-CSRF-Token", csrfToken);
  }
  const response = await fetch(`${apiBase}${path}`, { ...init, headers, credentials: "include" });
  if (!response.ok) throw await ApiProblem.fromResponse(response);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}
export function idempotencyKey() { return globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`; }
