import { apiFetch } from "./client";
import {
  clearAccessToken,
  isAndroidApp,
  saveAccessToken,
} from "../platform/mobile";

export type UserRole = "teacher" | "student";

export interface User {
  id: string;
  email: string;
  username: string;
  role: UserRole;
  display_name: string;
  grade: string | null;
  learning_level: string | null;
  subject: string | null;
  teaching_grade: string | null;
  teaching_style: string | null;
}

export interface LoginRequest {
  login: string;
  password: string;
}

export interface RegistrationRequest {
  email: string;
  username: string;
  password: string;
  role: UserRole;
  display_name: string;
  grade?: string;
  learning_level?: string;
  subject?: string;
  teaching_grade?: string;
  teaching_style?: string;
}

export function getSession(): Promise<User> {
  return apiFetch<User>("/auth/me");
}

interface MobileLoginResponse {
  access_token: string;
  token_type: "bearer";
  user: User;
}

export async function login(request: LoginRequest): Promise<void> {
  if (isAndroidApp) {
    const response = await apiFetch<MobileLoginResponse>("/auth/mobile/login", {
      method: "POST",
      body: JSON.stringify(request),
    });
    await saveAccessToken(response.access_token);
    return;
  }
  await apiFetch<void>("/auth/login", {
    method: "POST",
    body: JSON.stringify(request),
  });
}

export function register(request: RegistrationRequest): Promise<User> {
  return apiFetch<User>("/auth/register", {
    method: "POST",
    body: JSON.stringify(request),
  });
}

export async function logout(): Promise<void> {
  if (isAndroidApp) {
    await clearAccessToken();
    return;
  }
  await apiFetch<void>("/auth/logout", { method: "POST" });
}
