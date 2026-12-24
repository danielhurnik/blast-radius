import { http, query } from "./client";
import type {
  Locale,
  Notification,
  Page,
  Role,
  Session,
  User,
  WebhookDelivery,
  WebhookEndpoint,
} from "./types";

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

export type NewUser = {
  email: string;
  name: string;
  role: Role;
  password: string;
  locale?: Locale;
};
export type UserChange = { name?: string; role?: Role; active?: boolean };

export function listUsers(): Promise<{ items: User[] }> {
  return http.get("/api/users");
}

export function createUser(body: NewUser): Promise<User> {
  return http.post("/api/users", body);
}

export function updateUser(id: string, body: UserChange): Promise<User> {
  return http.patch(`/api/users/${id}`, body);
}

export type NewWebhook = { url: string; events: string[]; account_id?: string };

export function listWebhooks(): Promise<{ items: WebhookEndpoint[] }> {
  return http.get("/api/webhooks");
}

export function addWebhook(body: NewWebhook): Promise<WebhookEndpoint> {
  return http.post("/api/webhooks", body);
}

export function removeWebhook(id: string): Promise<void> {
  return http.del(`/api/webhooks/${id}`);
}

export function listDeliveries(
  id: string,
  filter: { limit?: number; offset?: number } = {},
): Promise<Page<WebhookDelivery>> {
  return http.get(`/api/webhooks/${id}/deliveries${query(filter)}`);
}

export function retryDelivery(id: string): Promise<WebhookDelivery> {
  return http.post(`/api/webhooks/deliveries/${id}/retry`);
}
