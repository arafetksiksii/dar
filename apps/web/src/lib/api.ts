export type Role = "owner" | "manager" | "agent";
export type Agency = { id: string; name: string; role: Role };
export type Member = { user_id: string; email: string | null; role: Role; compliance_officer?: boolean };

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
export type Customer = CustomerFields & { id: string; created_at: string; updated_at: string; erased_at?: string | null };

export type ConversationStatus = "open" | "closed";
export type Direction = "in" | "out";
export type MessageKind = "text" | "image" | "audio" | "video" | "document" | "location" | "template" | "other";
export type MessageStatus = "queued" | "unknown" | "sent" | "delivered" | "read" | "failed" | "received";

export type Conversation = {
  id: string;
  customer_id: string;
  connection_id: string;
  channel: "whatsapp";
  status: ConversationStatus;
  assigned_to: string | null;
  last_message_at: string | null;
  last_inbound_at: string | null;
  last_outbound_at: string | null;
  created_at: string;
};
export type ConversationFilters = { open?: boolean; mine?: boolean; unanswered?: boolean; limit?: number };
export type Message = {
  id: string;
  direction: Direction;
  kind: MessageKind;
  body: string | null;
  media: Record<string, unknown> | null;
  status: MessageStatus;
  error: string | null;
  author_id: string | null;
  sent_at: string | null;
  created_at: string;
};
export type Connection = {
  id: string;
  channel: "whatsapp";
  phone_number_id: string;
  display_phone: string;
  waba_id: string;
  webhook_status: "pending" | "active";
  created_at: string;
};
export type NewWhatsAppNumber = { phone_number_id: string; waba_id: string; display_phone: string; access_token: string };

export type AuthorKind = "member" | "agent";
export type MemoryDocument = {
  id: string;
  path: string;
  version: number;
  body: string;
  author_kind: AuthorKind;
  author_id: string | null;
  reason: string;
  created_at: string;
};
export type SubjectKind = "customer" | "property" | "agency";
export type Fact = {
  id: string;
  subject_kind: SubjectKind;
  subject_id: string;
  predicate: string;
  value: unknown;
  confidence: number;
  source_kind: string;
  source_id: string | null;
  author_kind: AuthorKind;
  author_id: string | null;
  valid_from: string;
  valid_to: string | null;
  recorded_at: string;
  pinned: boolean;
};
export type Correction = { decision: "add" | "supersede" | "ignore"; fact: Fact | null };
export type Hit = {
  chunk_id: string;
  body: string;
  occurred_at: string;
  source_kind: string;
  source_id: string | null;
  score: number;
};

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

/** A query string from filters, leaving out those that are not set. */
export function queryString(filters: Record<string, string | undefined>): string {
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
  const response = await call(path, init);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

/** A successful response as it came, for the few calls that are not JSON (a CSV, an empty 204). */
async function call(path: string, init: RequestInit = {}): Promise<Response> {
  const headers: Record<string, string> = { ...(await authHeaders()) };
  if (agencyId) headers["X-Agency-Id"] = agencyId;
  // A FormData body (a photo upload) sets its own multipart type and boundary.
  if (typeof init.body === "string") headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError("Dar could not be reached. Check your connection and try again.", 0, null);
  }
  if (response.ok) return response;
  if (response.status === 401) onSignedOut();
  const body: unknown = await response.json().catch(() => null);
  throw new ApiError(errorMessage(body, response.status), response.status, response.headers.get("X-Request-ID"));
}

const send = (method: "POST" | "PATCH" | "PUT", body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const listAgencies = () => request<Agency[]>("/me/agencies");
export const createAgency = (name: string) => request<Agency>("/agencies", send("POST", { name }));
export const listMembers = () => request<Member[]>("/members");

export const listProperties = (filters: PropertyFilters) => request<Property[]>(`/properties${queryString(filters)}`);
export const createProperty = (fields: PropertyFields) => request<Property>("/properties", send("POST", fields));
export const changeProperty = (id: string, changes: Partial<PropertyFields>) =>
  request<Property>(`/properties/${id}`, send("PATCH", changes));

export const listCustomers = (q: string) =>
  request<Customer[]>(`/customers${q.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`);
export const createCustomer = (fields: CustomerFields) => request<Customer>("/customers", send("POST", fields));
export const changeCustomer = (id: string, changes: Partial<CustomerFields>) =>
  request<Customer>(`/customers/${id}`, send("PATCH", changes));

/** The query string for the conversation list: only the filters that are on. */
export function conversationQuery(filters: ConversationFilters): string {
  const params = new URLSearchParams();
  if (filters.open !== undefined) params.set("open", String(filters.open));
  if (filters.mine) params.set("mine", "true");
  if (filters.unanswered) params.set("unanswered", "true");
  if (filters.limit) params.set("limit", String(filters.limit));
  const query = params.toString();
  return query ? `?${query}` : "";
}

export const getCustomer = (id: string) => request<Customer>(`/customers/${id}`);

export const listChannels = () => request<Connection[]>("/channels");
export const connectWhatsApp = (fields: NewWhatsAppNumber) =>
  request<Connection>("/channels/whatsapp", send("POST", fields));

export const listConversations = (filters: ConversationFilters) =>
  request<Conversation[]>(`/conversations${conversationQuery(filters)}`);
export const listMessages = (conversationId: string, limit?: number) =>
  request<Message[]>(`/conversations/${conversationId}/messages${limit ? `?limit=${limit}` : ""}`);
export const sendReply = (conversationId: string, idempotencyKey: string, text: string) =>
  request<Message>(`/conversations/${conversationId}/messages`, send("POST", { idempotency_key: idempotencyKey, text }));
export const changeConversation = (id: string, changes: { status?: ConversationStatus; assigned_to?: string | null }) =>
  request<Conversation>(`/conversations/${id}`, send("PATCH", changes));

/** The document's current version, or null when nobody has written it yet. */
export async function getDocument(path: string): Promise<MemoryDocument | null> {
  try {
    return await request<MemoryDocument>(`/memory/document?path=${encodeURIComponent(path)}`);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}
export const listVersions = (path: string) =>
  request<MemoryDocument[]>(`/memory/document/versions?path=${encodeURIComponent(path)}`);
// Both answer null when the body is unchanged, so no empty version is written.
export const writeDocument = (path: string, body: string, reason?: string) =>
  request<MemoryDocument | null>("/memory/document", send("PUT", reason ? { path, body, reason } : { path, body }));
export const revertDocument = (path: string, version: number) =>
  request<MemoryDocument | null>("/memory/document/revert", send("POST", { path, version }));

export const listFacts = (subjectKind: SubjectKind, subjectId: string, history = false) =>
  request<Fact[]>(`/memory/facts?subject_kind=${subjectKind}&subject_id=${subjectId}${history ? "&history=true" : ""}`);
export const correctFact = (subjectKind: SubjectKind, subjectId: string, predicate: string, value: unknown) =>
  request<Correction>("/memory/facts", send("POST", { subject_kind: subjectKind, subject_id: subjectId, predicate, value }));
export const pinFact = (id: string) => request<Fact>(`/memory/facts/${id}/pin`, { method: "POST" });
export const searchMemory = (q: string) => request<Hit[]>(`/memory/search?q=${encodeURIComponent(q.trim())}`);

/** The fields of `after` that differ from `before`, so a change sends (and audits) only what moved. */
export function changedFields<T extends object>(before: T, after: T): Partial<T> {
  const changes: Partial<T> = {};
  for (const key of Object.keys(after) as (keyof T)[]) {
    if (JSON.stringify(before[key]) !== JSON.stringify(after[key])) changes[key] = after[key];
  }
  return changes;
}

export const getProperty = (id: string) => request<Property>(`/properties/${id}`);

// The agent: drafts waiting for a person, the rules that decide when it may act, and its spend.
export const AUTONOMY = ["act", "ask", "human"] as const;
export const ACTIONS = ["reply", "unsourced_fact", "commitment", "outside_window"] as const;
export type Autonomy = (typeof AUTONOMY)[number];
export type ActionType = (typeof ACTIONS)[number];
export type ApprovalStatus = "pending" | "approved" | "edited" | "rejected";
export type Approval = {
  id: string;
  conversation_id: string;
  turn_id: string | null;
  level: Autonomy;
  reason: string;
  payload: { text?: string; sent_text?: string } & Record<string, unknown>;
  status: ApprovalStatus;
  decided_by: string | null;
  decided_at: string | null;
  sent_message_id: string | null;
  created_at: string;
};
export type Policy = { action: ActionType; level: Autonomy };
export type Usage = {
  purpose: "operator" | "derja" | "extract_facts";
  runs: number;
  errors: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: string;
};

export const listApprovals = (status: ApprovalStatus | null = "pending") =>
  request<Approval[]>(`/approvals${status ? `?status=${status}` : ""}`);
export const decideApproval = (id: string, decision: "approve" | "reject", text?: string) =>
  request<Approval>(`/approvals/${id}/decision`, send("POST", text === undefined ? { decision } : { decision, text }));
export const listPolicies = () => request<Policy[]>("/policies");
export const setPolicy = (action: ActionType, level: Autonomy) =>
  request<Policy>(`/policies/${action}`, send("PUT", { level }));
export const aiUsage = (days: number) => request<Usage[]>(`/ai-runs/usage?days=${days}`);

export type Weekday = "mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun";
export type Week = Partial<Record<Weekday, [string, string][]>>;
export type AgencySettings = {
  time_zone: string;
  // "default" for everyone, a member's user id for their own week.
  working_hours: Record<string, Week>;
  seller_fee_rate: string;
  buyer_fee_rate: string;
  management_fee_rate: string;
};
export const getSettings = () => request<AgencySettings>("/settings");
export const changeSettings = (changes: Partial<AgencySettings>) => request<AgencySettings>("/settings", send("PATCH", changes));

export const VIEWING_STATUSES = ["scheduled", "confirmed", "done", "cancelled", "no_show"] as const;
export const OUTCOMES = ["interested", "not_interested", "offer"] as const;
export type ViewingStatus = (typeof VIEWING_STATUSES)[number];
export type Outcome = (typeof OUTCOMES)[number];
export type Viewing = {
  id: string;
  property_id: string;
  customer_id: string;
  agent_id: string;
  starts_at: string;
  ends_at: string;
  status: ViewingStatus;
  outcome: Outcome | null;
  feedback: string | null;
  created_at: string;
  updated_at: string;
};
export type Times = { starts_at: string; ends_at: string; outside_hours?: boolean };
export type NewViewing = Times & { property_id: string; customer_id: string; agent_id: string };

export const listViewings = (filters: { day?: string; agent_id?: string; customer_id?: string; property_id?: string }) =>
  request<Viewing[]>(`/viewings${queryString(filters)}`);
export const freeSlots = (agentId: string, day: string, minutes: number) =>
  request<string[]>(`/viewings/slots?agent_id=${encodeURIComponent(agentId)}&day=${day}&minutes=${minutes}`);
export const bookViewing = (fields: NewViewing) => request<Viewing>("/viewings", send("POST", fields));
export const rescheduleViewing = (id: string, times: Times) =>
  request<Viewing>(`/viewings/${id}/reschedule`, send("POST", times));
export const moveViewing = (id: string, to: "confirm" | "cancel" | "no-show") =>
  request<Viewing>(`/viewings/${id}/${to}`, { method: "POST" });
export const viewingFeedback = (id: string, fields: { outcome: Outcome; feedback: string | null; rejected_features: string[] }) =>
  request<Viewing>(`/viewings/${id}/feedback`, send("POST", fields));

export const LEASE_STATUSES = ["draft", "active", "ending", "ended", "renewed"] as const;
export const METHODS = ["cash", "cheque", "transfer", "flouci", "konnect", "d17"] as const;
export const PURPOSES = ["rent", "deposit", "deposit_return", "fee", "sale", "other"] as const;
export type LeaseStatus = (typeof LEASE_STATUSES)[number];
export type PaymentMethod = (typeof METHODS)[number];
export type PaymentPurpose = (typeof PURPOSES)[number];
export type LeaseTerms = { starts_on: string; ends_on: string; monthly_rent: string; deposit: string; payment_day: number };
export type NewLease = LeaseTerms & {
  property_id: string;
  tenant_id: string;
  owner_id: string | null;
  management_fee_rate: string | null;
};
export type Lease = LeaseTerms & {
  id: string;
  property_id: string;
  tenant_id: string;
  owner_id: string;
  management_fee_rate: string;
  status: LeaseStatus;
  notice_on: string | null;
  renews_id: string | null;
  created_at: string;
  updated_at: string;
};
export type LeaseDetail = Lease & { deposit_held: string };
export type Due = {
  id: string;
  period_start: string;
  period_end: string;
  due_on: string;
  amount: string;
  paid: string;
  outstanding: string;
  overdue: boolean;
};
export type NewPayment = {
  purpose: PaymentPurpose;
  amount: string;
  method: PaymentMethod;
  paid_at: string;
  reference: string | null;
  lease_id?: string | null;
  rent_due_id?: string | null;
  sale_id?: string | null;
  payer_id?: string | null;
  payer_name: string | null;
  payer_document: string | null;
  note: string | null;
};
export type Payment = NewPayment & { id: string; recorded_by: string; cash_over_limit: boolean; created_at: string };

export const listLeases = (status: LeaseStatus | "") => request<Lease[]>(`/leases${status ? `?status=${status}` : ""}`);
export const getLease = (id: string) => request<LeaseDetail>(`/leases/${id}`);
export const writeLease = (fields: NewLease) => request<Lease>("/leases", send("POST", fields));
export const changeLease = (id: string, terms: LeaseTerms) => request<Lease>(`/leases/${id}`, send("PATCH", terms));
export const activateLease = (id: string) => request<Lease>(`/leases/${id}/activate`, { method: "POST" });
export const giveNotice = (id: string, noticeOn: string) =>
  request<Lease>(`/leases/${id}/notice`, send("POST", { notice_on: noticeOn }));
export const endLease = (id: string) => request<Lease>(`/leases/${id}/end`, { method: "POST" });
export const renewLease = (id: string, endsOn: string, monthlyRent: string | null) =>
  request<Lease>(`/leases/${id}/renew`, send("POST", monthlyRent ? { ends_on: endsOn, monthly_rent: monthlyRent } : { ends_on: endsOn }));
export const leaseSchedule = (id: string) => request<Due[]>(`/leases/${id}/schedule`);
export const listPayments = (filters: { lease_id?: string; sale_id?: string }) =>
  request<Payment[]>(`/payments${queryString(filters)}`);
export const recordPayment = (fields: NewPayment) => request<Payment>("/payments", send("POST", fields));

export const STAGES = ["offer", "promise", "deed", "closed", "fallen_through"] as const;
export type Stage = (typeof STAGES)[number];
export type Fee = {
  id: string;
  sale_id: string | null;
  lease_id: string | null;
  payer: "seller" | "buyer" | "owner" | "tenant";
  basis: "percent" | "fixed";
  rate: string | null;
  amount: string;
  due_on: string;
  label: string | null;
};
export type Sale = {
  id: string;
  property_id: string;
  buyer_id: string;
  seller_id: string;
  agreed_price: string;
  stage: Stage;
  stage_changed_at: string;
  created_at: string;
};
export type SaleDetail = Sale & { fees: Fee[] };
export type NewSale = {
  property_id: string;
  buyer_id: string;
  seller_id: string | null;
  agreed_price: string;
  seller_fee_rate: string | null;
  buyer_fee_rate: string | null;
};
export const listSales = () => request<Sale[]>("/sales?limit=500");
export const getSale = (id: string) => request<SaleDetail>(`/sales/${id}`);
export const openSale = (fields: NewSale) => request<SaleDetail>("/sales", send("POST", fields));
export const changeSalePrice = (id: string, price: string) =>
  request<SaleDetail>(`/sales/${id}`, send("PATCH", { agreed_price: price }));
export const moveSale = (id: string, stage: Stage) => request<SaleDetail>(`/sales/${id}/stage`, send("POST", { stage }));

export type NewExpense = {
  category: string;
  amount: string;
  spent_on: string;
  method: PaymentMethod;
  property_id: string | null;
  charged_to_owner: boolean;
  description: string | null;
};
export type Expense = NewExpense & { id: string; recorded_by: string; created_at: string };
export const listExpenses = () => request<Expense[]>("/expenses?limit=500");
export const recordExpense = (fields: NewExpense) => request<Expense>("/expenses", send("POST", fields));

type Sums = { rent_collected: string; management_fee: string; fees: string; expenses: string };
export type StatementFigures = {
  month: string;
  properties: (Sums & { property_id: string; reference: string; net: string })[];
  totals: Sums;
  net_due: string;
};
export type Statement = {
  id: string;
  owner_id: string;
  month: string;
  figures: StatementFigures;
  net_due: string;
  issued_at: string;
  issued_by: string;
};
export const previewStatement = (ownerId: string, month: string) =>
  request<StatementFigures>(`/owner-statements/preview?owner_id=${ownerId}&month=${month}`);
export const issueStatement = (ownerId: string, month: string) =>
  request<Statement>("/owner-statements", send("POST", { owner_id: ownerId, month }));
export const listStatements = () => request<Statement[]>("/owner-statements");
export const getStatement = (id: string) => request<Statement>(`/owner-statements/${id}`);

type Totals = { income: string; expenses: string; net: string };
export type Revenue = Totals & {
  period: string;
  income_by_kind: Record<string, string>;
  expenses_by_category: Record<string, string>;
  months?: (Totals & { month: number })[];
};
export const revenueReport = (year: number) => request<Revenue>(`/reports/revenue?year=${year}`);

export type OverdueRent = {
  rent_due_id: string;
  lease_id: string;
  property_id: string;
  tenant_id: string;
  due_on: string;
  amount: string;
  paid: string;
  outstanding: string;
  days_late: number;
};
export const overdueRent = () => request<OverdueRent[]>("/alerts/overdue-rent");
export const leasesEnding = (days = 60) => request<Lease[]>(`/alerts/leases-ending?days=${days}`);
export const viewingsTomorrow = () => request<Viewing[]>("/alerts/viewings-tomorrow");
export const stuckDeals = (days = 30) => request<Sale[]>(`/alerts/stuck-deals?days=${days}`);

// Compliance: the consent ledger, erasure, AML on sales and the register of foreign providers.
export const CONSENT_PURPOSES = ["marketing", "service"] as const;
export const CONSENT_CHANNELS = ["whatsapp", "email", "phone", "form", "in_person", "staff"] as const;
export const IDENTITY_DOCUMENTS = ["cin", "passport", "residence_permit", "company_registration"] as const;
export const SUSPICION_STATUSES = ["open", "reported", "dismissed"] as const;
export type ConsentPurpose = (typeof CONSENT_PURPOSES)[number];
export type ConsentAction = "granted" | "withdrawn";
export type ConsentChannel = (typeof CONSENT_CHANNELS)[number];
export type IdentityDocument = (typeof IDENTITY_DOCUMENTS)[number];
export type SuspicionStatus = (typeof SUSPICION_STATUSES)[number];
export type NewConsent = {
  purpose: ConsentPurpose;
  action: ConsentAction;
  channel: ConsentChannel;
  evidence: string;
  at: string;
  wording_shown: string | null;
};
export type ConsentEvent = Omit<NewConsent, "channel"> & {
  id: string;
  channel: string;
  message_id: string | null;
  recorded_by: string | null;
  created_at: string;
};
export type Erasure = { delete: Record<string, number>; redact: Record<string, number>; keep: Record<string, string>; erased: boolean };
export type BeneficialOwner = {
  full_name: string;
  nationality: string;
  document_type: IdentityDocument;
  document_number: string;
  share_percent: number;
};
export type NewKyc = {
  sale_id: string;
  customer_id: string;
  party: "buyer" | "seller";
  document_type: IdentityDocument;
  document_number: string;
  nationality: string;
  address: string;
  is_company: boolean;
  company_name: string | null;
  beneficial_owners: BeneficialOwner[];
  pep: boolean;
};
export type Screening = {
  id: string;
  provider: string;
  lists: string[];
  names: string[];
  hit: boolean;
  matches: { name?: string; list?: string }[];
  screened_by: string;
  created_at: string;
};
export type Kyc = NewKyc & { id: string; recorded_by: string; retain_until: string; created_at: string; screenings: Screening[] };
export type NewSuspicion = { sale_id: string | null; customer_id: string | null; reason: string };
export type Suspicion = NewSuspicion & {
  id: string;
  raised_by: string;
  status: SuspicionStatus;
  reviewed_by: string | null;
  reported_to_ctaf_at: string | null;
  created_at: string;
  updated_at: string;
};
export type ProcessorFields = {
  name: string;
  country: string;
  purpose: string;
  data_sent: string;
  inpdp_authorisation_ref: string | null;
  inpdp_authorised_on: string | null;
};
export type Processor = ProcessorFields & { id: string; updated_at: string };

export const listConsents = (customerId: string) => request<ConsentEvent[]>(`/customers/${customerId}/consents`);
export const recordConsent = (customerId: string, fields: NewConsent) =>
  request<ConsentEvent>(`/customers/${customerId}/consents`, send("POST", fields));
export const previewErasure = (customerId: string) => request<Erasure>(`/customers/${customerId}/erasure`);
export const eraseCustomer = (customerId: string) => request<Erasure>(`/customers/${customerId}/erasure`, { method: "POST" });

export const listKyc = (filters: { sale_id?: string; customer_id?: string }) =>
  request<Kyc[]>(`/aml/kyc${queryString({ ...filters, limit: "200" })}`);
export const recordKyc = (fields: NewKyc) => request<Kyc>("/aml/kyc", send("POST", fields));
export const rescreen = (kycId: string) => request<Screening>(`/aml/kyc/${kycId}/screenings`, { method: "POST" });
export const raiseSuspicion = (fields: NewSuspicion) => request<{ id: string }>("/aml/suspicions", send("POST", fields));
export const listSuspicions = (status: SuspicionStatus | "") =>
  request<Suspicion[]>(`/aml/suspicions${queryString({ status, limit: "200" })}`);
export const reviewSuspicion = (id: string, changes: { status?: SuspicionStatus; reported_to_ctaf_at?: string | null }) =>
  request<Suspicion>(`/aml/suspicions/${id}`, send("PATCH", changes));

export const listProcessors = () => request<Processor[]>("/compliance/processors");
export const exportProcessors = async () => (await call("/compliance/processors/export")).text();
export const addProcessor = (fields: ProcessorFields) => request<Processor>("/compliance/processors", send("POST", fields));
export const changeProcessor = (id: string, changes: Partial<Omit<ProcessorFields, "name">>) =>
  request<Processor>(`/compliance/processors/${id}`, send("PATCH", changes));
export const removeProcessor = (id: string) => request<undefined>(`/compliance/processors/${id}`, { method: "DELETE" });
// Automation: what Dar tells staff, and when its jobs run on their own.
export type Notification = {
  id: string;
  user_id: string | null;
  kind: string;
  title: string;
  body: string;
  link: string | null;
  read_at: string | null;
  created_at: string;
};
export const listNotifications = (unread = false, limit = 50) =>
  request<Notification[]>(`/notifications?limit=${limit}${unread ? "&unread=true" : ""}`);
export const markNotificationRead = (id: string) => request<Notification>(`/notifications/${id}/read`, { method: "POST" });
export const markAllNotificationsRead = () => request<{ read: number }>("/notifications/read", { method: "POST" });

export type AutomationSettings = {
  rent_reminder_days_before: number;
  rent_overdue_days: number[];
  viewing_confirm_hours: number;
  renewal_lead_days: number;
  unanswered_minutes: number;
  stale_listing_days: number;
  lead_recovery_limit: number;
  auto_rent_reminders: boolean;
  auto_viewing_reminders: boolean;
  auto_renewals: boolean;
  auto_lead_recovery: boolean;
  auto_unanswered_alerts: boolean;
  auto_stale_listings: boolean;
};
// The same /settings row as getSettings, read and written for its automation fields only.
export const getAutomation = () => request<AutomationSettings>("/settings");
export const changeAutomation = (changes: Partial<AutomationSettings>) =>
  request<AutomationSettings>("/settings", send("PATCH", changes));

// Listings: photos, where each property is published, the copy written for it and the posting calendar.
export const DESTINATIONS = [
  "tayara",
  "mubawab",
  "website",
  "facebook",
  "instagram",
  "tunisie_annonce",
  "menzili",
  "afariat",
  "facebook_groups",
] as const;
export const PUBLICATION_STATUSES = ["draft", "queued", "published", "failed", "withdrawn", "manual_required"] as const;
export type Destination = (typeof DESTINATIONS)[number];
export type PublicationStatus = (typeof PUBLICATION_STATUSES)[number];
export type Photo = {
  id: string;
  property_id: string;
  position: number;
  width: number;
  height: number;
  caption: string | null;
  urls: Record<"large" | "medium" | "thumb" | "social" | "original", string>;
  created_at: string;
};
export type ManualTask = { kind: "post" | "update" | "withdraw"; text: string; checklist: string[]; photos: string[] };
export type Publication = {
  id: string;
  property_id: string;
  destination: Destination;
  status: PublicationStatus;
  external_id: string | null;
  external_url: string | null;
  last_synced_at: string | null;
  error: string | null;
  manual_task: ManualTask | null;
  updated_at: string;
};
export type SyncOutcome = { destination: Destination; step: string; status: PublicationStatus };
export type Resolution = { status: "published" | "withdrawn" | "failed"; external_url: string | null; external_id: string | null };
export type ContentStatus = "pending" | "approved" | "rejected";
export type ListingContent = {
  id: string;
  property_id: string;
  destination: Destination;
  language: string;
  script: string | null;
  body: string;
  draft: string | null;
  status: ContentStatus;
  level: Autonomy;
  checks: { problems?: string[]; unsourced?: unknown[]; derja?: string } & Record<string, unknown>;
  decided_by: string | null;
  decided_at: string | null;
  created_at: string;
};
export type PostStatus = "scheduled" | "done" | "failed" | "cancelled";
export type NewPost = { property_id: string; destination: Destination; content_id: string | null; run_at: string };
export type ScheduledPost = NewPost & { id: string; status: PostStatus; error: string | null; created_by: string };
export type PublishingConnection = {
  destination: Destination;
  account_id: string | null;
  connected: boolean;
  settings: Record<string, unknown>;
  feed_url?: string | null;
};

export const listPhotos = (propertyId: string) => request<Photo[]>(`/properties/${propertyId}/photos`);
export function uploadPhoto(propertyId: string, file: File, caption: string | null) {
  const body = new FormData();
  body.append("file", file);
  if (caption) body.append("caption", caption);
  return request<Photo>(`/properties/${propertyId}/photos`, { method: "POST", body });
}
export const changePhoto = (propertyId: string, id: string, caption: string | null) =>
  request<Photo>(`/properties/${propertyId}/photos/${id}`, send("PATCH", { caption }));
export const orderPhotos = (propertyId: string, photoIds: string[]) =>
  request<Photo[]>(`/properties/${propertyId}/photos/order`, send("PUT", { photo_ids: photoIds }));
export const deletePhoto = (propertyId: string, id: string) =>
  request<void>(`/properties/${propertyId}/photos/${id}`, { method: "DELETE" });

export const propertyPublications = (propertyId: string) => request<Publication[]>(`/properties/${propertyId}/publications`);
export const listPublications = (filters: { destination?: Destination | ""; status?: PublicationStatus | "" }) =>
  request<Publication[]>(`/publications${queryString({ ...filters, limit: "500" })}`);
export const publish = (propertyId: string, destination: Destination) =>
  request<Publication>(`/properties/${propertyId}/publications/${destination}`, { method: "POST" });
export const withdraw = (propertyId: string, destination: Destination) =>
  request<Publication>(`/properties/${propertyId}/publications/${destination}/withdraw`, { method: "POST" });
export const syncProperty = (propertyId: string) =>
  request<SyncOutcome[]>(`/properties/${propertyId}/publications/sync`, { method: "POST" });
export const syncAll = () => request<SyncOutcome[]>("/publications/sync", { method: "POST" });
export const resolvePublication = (id: string, resolution: Resolution) =>
  request<Publication>(`/publications/${id}/resolve`, send("POST", resolution));

export const generateContent = (propertyId: string, destinations: Destination[]) =>
  request<ListingContent[]>(`/properties/${propertyId}/content`, send("POST", { destinations }));
export const listContent = (propertyId: string, filters: { destination?: Destination; status?: ContentStatus } = {}) =>
  request<ListingContent[]>(`/properties/${propertyId}/content${queryString(filters)}`);
export const decideContent = (id: string, decision: "approve" | "reject", text?: string) =>
  request<ListingContent>(`/listing-content/${id}/decision`, send("POST", text === undefined ? { decision } : { decision, text }));

export const listCalendar = (start: string, end: string) =>
  request<ScheduledPost[]>(`/calendar?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`);
export const schedulePost = (fields: NewPost) => request<ScheduledPost>("/calendar", send("POST", fields));
export const cancelPost = (id: string) => request<ScheduledPost>(`/calendar/${id}/cancel`, { method: "POST" });
export const runDuePosts = () =>
  request<{ post_id: string; status: PostStatus; error: string | null }[]>("/calendar/run-due", { method: "POST" });

export const listPublishingConnections = () => request<PublishingConnection[]>("/publishing/connections");
export const connectDestination = (
  destination: Destination,
  fields: { account_id: string | null; token: string | null; settings: Record<string, unknown> },
) => request<PublishingConnection>(`/publishing/connections/${destination}`, send("PUT", fields));
export const disconnectDestination = (destination: Destination) =>
  request<void>(`/publishing/connections/${destination}`, { method: "DELETE" });
