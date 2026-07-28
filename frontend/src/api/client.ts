import {
  apiUrl,
  clearAccessToken,
  getAccessToken,
  isAndroidApp,
} from "../platform/mobile";

export interface ProblemDetails {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  instance?: string;
  code?: string;
  [key: string]: unknown;
}

export class ApiProblem extends Error {
  readonly type?: string;
  readonly title: string;
  readonly status: number;
  readonly detail?: string;
  readonly instance?: string;
  readonly code?: string;

  constructor(problem: ProblemDetails, fallbackStatus: number) {
    const status = problem.status ?? fallbackStatus;
    const title = problem.title ?? `Request failed (${status})`;
    super(problem.detail ?? title);
    this.name = "ApiProblem";
    this.type = problem.type;
    this.title = title;
    this.status = status;
    this.detail = problem.detail;
    this.instance = problem.instance;
    this.code = problem.code;
  }

  static async fromResponse(response: Response): Promise<ApiProblem> {
    let problem: ProblemDetails = {};
    const contentType = response.headers.get("Content-Type") ?? "";

    if (contentType.includes("json")) {
      const body: unknown = await response.json().catch(() => undefined);
      if (isRecord(body)) {
        problem = body;
        if (
          typeof body.detail !== "string" &&
          typeof body.message === "string"
        ) {
          problem.detail = body.message;
        }
      }
    } else {
      const detail = await response.text().catch(() => "");
      if (detail) problem.detail = detail;
    }

    return new ApiProblem(problem, response.status);
  }
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  const isFormData = init.body instanceof FormData;
  if (init.body != null && !isFormData && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const csrfToken = readCookie("csrf_token");
  if (csrfToken && isUnsafeMethod(init.method)) {
    headers.set("X-CSRF-Token", csrfToken);
  }

  const accessToken = await getAccessToken();
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);

  const response = await fetch(apiUrl(path), {
    ...init,
    credentials: isAndroidApp ? "omit" : "include",
    headers,
  });
  if (!response.ok) {
    if (response.status === 401) await clearAccessToken();
    throw await ApiProblem.fromResponse(response);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function isUnsafeMethod(method = "GET"): boolean {
  return !["GET", "HEAD", "OPTIONS"].includes(method.toUpperCase());
}

function readCookie(name: string): string | undefined {
  if (typeof document === "undefined") return undefined;
  const prefix = `${encodeURIComponent(name)}=`;
  const item = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(prefix));
  return item ? decodeURIComponent(item.slice(prefix.length)) : undefined;
}

function isRecord(value: unknown): value is ProblemDetails {
  return typeof value === "object" && value !== null;
}
