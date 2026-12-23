export type Role = "owner" | "manager" | "agent";
export type Agency = { id: string; name: string; role: Role };
export type Member = { user_id: string; email: string | null; role: Role };

export const DEALS = ["sale", "rent"] as const;
export const KINDS = ["apartment", "house", "villa", "studio", "duplex", "land", "office", "shop"] as const;
export const STATUSES = ["draft", "available", "reserved", "rented", "sold", "withdrawn"] as const;
export const LANGUAGES = ["tn_derja", "fr", "ar", "en"] as const;
export const SCRIPTS = ["arabic", "latin"] as const;

export type Deal = (typeof DEALS)[number];
export type Kind = (typeof KINDS)[number];
export type Status = (typeof STATUSES)[number];
export type Language = (typeof LANGUAGES)[number];
export type Script = (typeof SCRIPTS)[number];

export type PropertyFields = {
  reference: string;
  title: string;
  deal: Deal;
  kind: Kind;
  status: Status;
  price: string; // decimal string, 3 decimals
  city: string;
  area: string | null;
  address: string | null;
  rooms: number | null;
  bathrooms: number | null;
  surface_m2: number | null;
  floor: number | null;
  features: string[];
  description: string | null;
  agent_id: string | null;
  owner_id: string | null;
};
export type Property = PropertyFields & { id: string; created_at: string; updated_at: string };
export type PropertyFilters = {
  deal?: Deal | "";
  status?: Status | "";
  city?: string;
  max_price?: string;
  min_rooms?: string;
};

export type CustomerFields = {
  full_name: string;
  phone: string | null;
  email: string | null;
  language: Language | null;
  script: Script | null;
  source: string | null;
  notes: string | null;
  marketing_consent_at: string | null;
};
export type Customer = CustomerFields & { id: string; created_at: string; updated_at: string };

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly requestId: string | null,
  ) {
    super(message);
  }
}

/** The sentence to show for a failed response: FastAPI's `detail`, as a string or a list of field errors. */
export function errorMessage(body: unknown, status: number): string {
  const detail = body && typeof body === "object" && "detail" in body ? body.detail : null;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((item: { loc?: unknown[]; msg?: string }) => {
        const field = item.loc?.filter((part) => part !== "body").join(".");
        return field ? `${field}: ${item.msg}` : (item.msg ?? "");
      })
      .join("; ");
  }
  return `Request failed (${status}).`;
}

/** Seconds since the epoch at which a JWT expires, read without checking it (the API checks it). */
export function tokenExpiry(token: string): number {
  const payload = token.split(".")[1] ?? "";
  try {
    const claims = JSON.parse(atob(payload.replace(/-/g, "+").replace(/_/g, "/"))) as { exp?: unknown };
    return typeof claims.exp === "number" ? claims.exp : 0;
  } catch {
    return 0;
  }
}

/** The query string for the properties list, leaving out filters that are not set. */
export function propertyQuery(filters: PropertyFilters): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    const text = typeof value === "string" ? value.trim() : "";
    if (text) params.set(key, text);
  }
  const query = params.toString();
  return query ? `?${query}` : "";
}

/** The development user id the API accepts: [A-Za-z0-9_-], at most 64 characters. */
export function devUserId(name: string): string {
  return name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 64);
}

export type Credentials =
  | { mode: "auth"; fetchToken: () => Promise<string | null> }
  | { mode: "dev"; userId: string };

// The browser goes through this app's /api rewrite to API_URL (see next.config.ts).
const BASE = "/api";
const REFRESH_EARLY_S = 60; // a token about to expire may die on its way to the API

let credentials: Credentials | null = null;
let agencyId: string | null = null;
let onSignedOut: () => void = () => {};
let token: { value: string; expires: number } | null = null;

/** Called by the session gate once it knows who is signed in. */
export function configureApi(options: { credentials: Credentials | null; onSignedOut: () => void }) {
  if (credentials?.mode !== options.credentials?.mode) token = null;
  credentials = options.credentials;
  onSignedOut = options.onSignedOut;
}

export function setAgency(id: string | null) {
  agencyId = id;
}

export function forgetToken() {
  token = null;
}

async function authHeaders(): Promise<Record<string, string>> {
  if (!credentials) return {};
  if (credentials.mode === "dev") return { "X-User-Id": credentials.userId };
  if (!token || token.expires - REFRESH_EARLY_S < Date.now() / 1000) {
    const value = await credentials.fetchToken();
    if (!value) {
      onSignedOut();
      throw new ApiError("Your session has ended. Sign in again.", 401, null);
    }
    token = { value, expires: tokenExpiry(value) };
  }
  return { Authorization: `Bearer ${token.value}` };
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...(await authHeaders()) };
  if (agencyId) headers["X-Agency-Id"] = agencyId;
  if (init.body) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError("Dar could not be reached. Check your connection and try again.", 0, null);
  }
  if (response.ok) return (await response.json()) as T;
  if (response.status === 401) onSignedOut();
  const body: unknown = await response.json().catch(() => null);
  throw new ApiError(errorMessage(body, response.status), response.status, response.headers.get("X-Request-ID"));
}

const send = (method: "POST" | "PATCH", body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const listAgencies = () => request<Agency[]>("/me/agencies");
export const createAgency = (name: string) => request<Agency>("/agencies", send("POST", { name }));
export const listMembers = () => request<Member[]>("/members");

export const listProperties = (filters: PropertyFilters) => request<Property[]>(`/properties${propertyQuery(filters)}`);
export const createProperty = (fields: PropertyFields) => request<Property>("/properties", send("POST", fields));
export const changeProperty = (id: string, changes: Partial<PropertyFields>) =>
  request<Property>(`/properties/${id}`, send("PATCH", changes));

export const listCustomers = (q: string) =>
  request<Customer[]>(`/customers${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`);
export const createCustomer = (fields: CustomerFields) => request<Customer>("/customers", send("POST", fields));
export const changeCustomer = (id: string, changes: Partial<CustomerFields>) =>
  request<Customer>(`/customers/${id}`, send("PATCH", changes));

/** The fields of `after` that differ from `before`, so a change sends (and audits) only what moved. */
export function changedFields<T extends object>(before: T, after: T): Partial<T> {
  const changes: Partial<T> = {};
  for (const key of Object.keys(after) as (keyof T)[]) {
    if (JSON.stringify(before[key]) !== JSON.stringify(after[key])) changes[key] = after[key];
  }
  return changes;
}
