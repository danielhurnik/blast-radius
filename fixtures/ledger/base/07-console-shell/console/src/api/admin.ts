import { http } from "./client";
import type { Locale, Notification, Session, User } from "./types";

export function signIn(email: string, password: string): Promise<Session> {
  return http.post("/api/session", { email, password });
}

export function signOut(): Promise<void> {
  return http.del("/api/session");
}

export function fetchMe(): Promise<User> {
  return http.get("/api/me");
}

export function updateMe(body: { name?: string; locale?: Locale }): Promise<User> {
  return http.patch("/api/me", body);
}

export function listNotifications(): Promise<{ items: Notification[] }> {
  return http.get("/api/notifications");
}

export function markRead(id: string): Promise<void> {
  return http.post(`/api/notifications/${id}/read`);
}
