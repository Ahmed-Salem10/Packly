/**
 * Typed calls to the Packly API. Same-origin only (the dev server proxies
 * /v1). Unsafe requests under /v1/auth carry X-Packly-CSRF (design 6.4).
 */
import type { RefreshResult } from "../auth/session";
import { CSRF_HEADER, REQUEST_DEFAULTS, session } from "../auth/session";
import { trackRequest } from "../lib/analytics";
import type { components } from "./schema";

export type Schemas = components["schemas"];
export type Me = Schemas["MeResponse"];
export type AccessToken = Schemas["AccessTokenResponse"];
export type Organization = Schemas["OrganizationRead"];
export type OrganizationDetail = Schemas["OrganizationDetail"];
export type OrganizationCreate = Schemas["OrganizationCreate"];
export type OrganizationUpdate = Schemas["OrganizationUpdate"];
export type Role = Schemas["MembershipType"];
export type OrgType = Schemas["OrgType"];
export type Member = Schemas["MemberRead"];
export type MemberPage = Schemas["Page_MemberRead_"];
export type OwnershipTransfer = Schemas["OwnershipTransferCreate"];
export type OwnershipTransferResult = Schemas["OwnershipTransferResult"];
export type PreviousOwner = OwnershipTransfer["previous_owner"];
export type Invitation = Schemas["InvitationRead"];
export type InvitationPage = Schemas["Page_InvitationRead_"];
export type InvitationCreate = Schemas["InvitationCreate"];
export type MyInvitation = Schemas["MyInvitationRead"];
export type MyInvitationAccepted = Schemas["MyInvitationAccepted"];
export type AdminOrganization = Schemas["AdminOrganizationRead"];
export type AdminOrganizationPage = Schemas["Page_AdminOrganizationRead_"];
export type AdminOrganizationDetail = Schemas["AdminOrganizationDetail"];
export type AccountControls = Schemas["AccountControls"];
export type ControlFilter = "suspended" | "rfq_blocked" | "subscription_ending" | "subscription_ended" | "subscription_none";
export type FactorySubscription = Schemas["FactorySubscription"];
export type SubscriptionPeriod = Schemas["SubscriptionRead"]["period"];
export type AuditEvent = Schemas["AuditEventRead"];
export type AuditEventPage = Schemas["Page_AuditEventRead_"];
export type AppNotification = Schemas["NotificationRead"];
export type NotificationPage = Schemas["NotificationPage"];
export type EmailPreference = Schemas["EmailPreference"];
export type Operation = Schemas["OperationRead"];
// Phase 4: factory self-service, files, vocabulary and verification.
export type FactoryProfile = Schemas["ProfileRead"];
export type FactoryProfileWrite = Schemas["ProfileWrite"];
export type FactoryOverview = Schemas["Overview"];
export type Capability = Schemas["CapabilityRead"];
export type CapabilityWrite = Schemas["CapabilityWrite"];
export type CapabilityPatch = Schemas["CapabilityPatch"];
export type CapabilityPage = Schemas["Page_CapabilityRead_"];
export type Gallery = Schemas["GalleryRead"];
export type StoredFile = Schemas["FileRead"];
export type Vocabulary = Schemas["VocabularyRead"];
export type VocabularyItem = Schemas["VocabularyItem"];
export type AdminVocabularyItem = Schemas["AdminVocabularyItem"];
export type AdminVocabularyPage = Schemas["AdminVocabularyPage"];
export type VocabularyCreate = Schemas["VocabularyCreate"];
export type VocabularyUpdate = Schemas["VocabularyUpdate"];
export type UnmappedPage = Schemas["UnmappedPage"];
export type UnmappedItem = Schemas["UnmappedItem"];
export type Verification = Schemas["VerificationRead"];
export type VerificationRequestView = Schemas["RequestRead"];
export type DocumentWrite = Schemas["DocumentWrite"];
export type StaffRequest = Schemas["StaffRequest"];
export type StaffQueue = Schemas["Queue"];
export type StaffOrganizationVerification = Schemas["StaffOrganizationVerification"];
export type NewOrganization = Schemas["NewOrganization"];
export type FilePurpose = "general" | "gallery" | "verification" | "rfq" | "quotation" | "logo";
// Phase 5: RFQs (Step 5.1)
export type Rfq = Schemas["RfqRead"];
export type RfqWrite = Schemas["RfqWrite"];
export type RfqItemWrite = Schemas["RfqItemWrite"];
export type RfqSummary = Schemas["RfqSummary"];
export type RfqPage = Schemas["RfqPage"];
export type RfqStatus = Rfq["status"];
export type RfqCancelReason = Schemas["CancelWrite"]["reason"];
// Phase 5, Step 5.2: directory, invitations, quotations
export type DirectoryEntry = Schemas["DirectoryEntry"];
export type DirectoryFactory = Schemas["DirectoryFactory"];
export type Design = Schemas["DesignRead"];
export type DesignDocument = Schemas["DesignDocument"];
export type DesignPage = Schemas["DesignPage"];
export type DesignKind = Schemas["DesignCreate"]["kind"];
export type DesignVersion = Schemas["VersionRead"];
export type DesignVersionSummary = Schemas["VersionSummary"];
export type DesignStats = Schemas["DesignStats"];
export type BrandKit = Schemas["BrandKitRead"];
export type BrandKitContent = Schemas["BrandKitContent"];
export type StoredFilePage = Schemas["FilePage"];
export type BuyerDashboard = Schemas["BuyerDashboard"];
export type DirectoryPage = Schemas["DirectoryPage"];
// Phase 6A.6: factory suggestions (read-only; inviting stays separate).
export type SuggestionPage = Schemas["SuggestionPage"];
export type Suggestion = Schemas["Suggestion"];
export type SuggestionItem = Schemas["SuggestionItem"];
export type BuyerInvitation = Schemas["BuyerInvitationRead"];
export type RevokeReason = Schemas["RevokeWrite"]["reason"];
export type DeclineReason = Schemas["DeclineWrite"]["reason"];
export type WithdrawReason = Schemas["QuotationWithdrawWrite"]["reason"];
export type RfqInvitationSummary = Schemas["InvitationSummary"];
export type RfqInvitationPage = Schemas["InvitationPage"];
export type RfqInvitationStatusFilter = "pending" | "accepted" | "declined" | "expired";
export type FactoryInvitation = Schemas["FactoryInvitationRead"];
export type FactoryQuotation = Schemas["FactoryQuotationRead"];
export type QuotationRevision = Schemas["RevisionRead"];
export type QuotationDraftWrite = Schemas["QuotationDraftWrite"];
export type QuotationLineWrite = Schemas["LineWrite"];
export type QuotationChargeWrite = Schemas["ChargeWrite"];
export type Listing = Schemas["ListingRead"];
// Step 5.3: buyer reads, comparison, award and orders.
export type BuyerQuotationSummary = Schemas["BuyerQuotationSummary"];
export type BuyerQuotation = Schemas["BuyerQuotationRead"];
export type Comparison = Schemas["Comparison"];
export type ComparisonColumn = Schemas["ComparisonColumn"];
export type AwardResult = Schemas["AwardRead"];
export type Order = Schemas["OrderRead"];
// Step 5.5: audited, read-only staff support (E44–E48; PD5-14, PD5-56).
export type StaffSearchResult = Schemas["StaffSearchResult"];
export type StaffRfq = Schemas["StaffRfqRead"];
export type StaffQuotation = Schemas["StaffQuotationRead"];
export type StaffOrder = Schemas["StaffOrderRead"];
export type OrderMessage = Schemas["OrderMessageRead"];
export type OrderMessagePage = Schemas["OrderMessagePage"];
// The Packly owner follows the work on the platform (staff owners only).
export type OwnerOverview = Schemas["OwnerOverview"];
export type OwnerPeriod = OwnerOverview["period"];
export type OwnerOrderRow = Schemas["OwnerOrderRow"];
export type OwnerOrder = Schemas["OwnerOrderRead"];
export type OwnerActivity = Schemas["OwnerActivity"];
export type SupportReason = "customer_request" | "incident" | "abuse_review" | "other";
export type OrderSummary = Schemas["OrderSummary"];
export type OrderPage = Schemas["OrderPage"];
export type OrderStatus = Order["status"];
// Step 5.4: order transitions.
export type OrderAction = Order["actions"][number];
export type OrderTransition = Schemas["OrderTransition"];
export type OrderReason = NonNullable<OrderTransition["reason"]>;

interface ErrorBody {
  code?: unknown;
  message?: unknown;
  request_id?: unknown;
  details?: unknown;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly requestId: string | null,
    readonly retryAfter: number | null,
    readonly details: unknown = null,
  ) {
    super(code);
    this.name = "ApiError";
  }
}

/** No valid session (refresh said signed out) or the session state is unknown. */
export class SessionError extends Error {
  constructor(readonly result: Exclude<RefreshResult, { kind: "ok" }>) {
    super(result.kind);
    this.name = "SessionError";
  }
}

function headersFor(path: string, method: string, json: boolean): Record<string, string> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (json) headers["Content-Type"] = "application/json";
  if (method !== "GET" && method !== "HEAD" && path.startsWith("/v1/auth")) {
    headers[CSRF_HEADER] = "1";
  }
  return headers;
}

export async function toApiError(response: Response): Promise<ApiError> {
  let body: ErrorBody = {};
  try {
    body = (await response.json()) as ErrorBody;
  } catch {
    /* non-JSON error (proxy, network appliance) */
  }
  const retry = Number(response.headers.get("Retry-After"));
  return new ApiError(
    response.status,
    typeof body.code === "string" ? body.code : "http_error",
    typeof body.request_id === "string" ? body.request_id : response.headers.get("X-Request-ID"),
    Number.isFinite(retry) && retry > 0 ? retry : null,
    body.details ?? null,
  );
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) throw await toApiError(response);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** The answer of a request that changes something, also reported by name (lib/analytics.ts). */
async function readAnswer<T>(method: string, path: string, body: unknown, response: Response): Promise<T> {
  try {
    const answer = await readJson<T>(response);
    trackRequest(method, path, body);
    return answer;
  } catch (error) {
    if (error instanceof ApiError) trackRequest(method, path, body, error.code);
    throw error;
  }
}

/** A request without a bearer token (sign-in endpoints). */
export async function publicRequest<T>(
  method: "GET" | "POST",
  path: string,
  body?: unknown,
): Promise<T> {
  const response = await fetch(path, {
    ...REQUEST_DEFAULTS,
    method,
    headers: headersFor(path, method, body !== undefined),
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
  return readAnswer<T>(method, path, body, response);
}

/** A request with the access token; refreshes and retries once (design 8.3). */
export async function authRequest<T>(
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
  extraHeaders?: Record<string, string>,
): Promise<T> {
  const result = await session.authorized((token) =>
    fetch(path, {
      ...REQUEST_DEFAULTS,
      method,
      headers: {
        ...headersFor(path, method, body !== undefined),
        ...extraHeaders,
        Authorization: `Bearer ${token}`,
      },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    }),
  );
  if (!(result instanceof Response)) throw new SessionError(result);
  return readAnswer<T>(method, path, body, result);
}

/** A binary upload (files API): the raw bytes, the name and the purpose in headers. */
export async function authUpload<T>(path: string, file: File, purpose: FilePurpose): Promise<T> {
  const result = await session.authorized((token) =>
    fetch(path, {
      ...REQUEST_DEFAULTS,
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/octet-stream",
        "X-File-Name": encodeURIComponent(file.name),
        "X-File-Purpose": purpose,
        Authorization: `Bearer ${token}`,
      },
      body: file,
    }),
  );
  if (!(result instanceof Response)) throw new SessionError(result);
  return readAnswer<T>("POST", path, undefined, result);
}

/** A protected download as a Blob (the files API needs the bearer token). */
export async function authDownload(path: string, extraHeaders?: Record<string, string>): Promise<Blob> {
  const result = await session.authorized((token) =>
    fetch(path, { ...REQUEST_DEFAULTS, headers: { ...extraHeaders, Authorization: `Bearer ${token}` } }),
  );
  if (!(result instanceof Response)) throw new SessionError(result);
  if (!result.ok) throw await toApiError(result);
  return result.blob();
}

const org = (orgId: string) => `/v1/organizations/${encodeURIComponent(orgId)}`;
const enc = encodeURIComponent;

// ───────────── endpoints ─────────────
export const api = {
  requestCode: (email: string) =>
    publicRequest<Schemas["OTPRequestResponse"]>("POST", "/v1/auth/email/otp/request", { email }),

  async login(email: string, password: string): Promise<void> {
    session.accept(await publicRequest<AccessToken>("POST", "/v1/auth/login", { email, password }));
  },

  /** With an emailed code; every other session of the account ends. */
  async resetPassword(email: string, code: string, password: string): Promise<void> {
    session.accept(
      await publicRequest<AccessToken>("POST", "/v1/auth/password/reset", { email, code, password }),
    );
  },

  async register(input: {
    email: string;
    code: string;
    name: string;
    password: string;
    phone?: string;
    organization?: NewOrganization;
  }) {
    session.accept(await publicRequest<AccessToken>("POST", "/v1/auth/register", input));
  },

  signInOptions: () => publicRequest<Schemas["SignInOptions"]>("GET", "/v1/auth/options"),
  googlePending: () => publicRequest<Schemas["GooglePending"]>("GET", "/v1/auth/google/pending"),

  async googleRegister(input: { name: string; phone?: string; organization?: NewOrganization }) {
    session.accept(await publicRequest<AccessToken>("POST", "/v1/auth/google/register", input));
  },

  me: () => authRequest<Me>("GET", "/v1/me"),

  organizations: {
    create: (input: OrganizationCreate) =>
      authRequest<OrganizationDetail>("POST", "/v1/organizations", input),
    get: (orgId: string) =>
      authRequest<OrganizationDetail>("GET", `/v1/organizations/${encodeURIComponent(orgId)}`),
    update: (orgId: string, input: OrganizationUpdate) =>
      authRequest<OrganizationDetail>(
        "PATCH",
        `/v1/organizations/${encodeURIComponent(orgId)}`,
        input,
      ),
    setLogo: (orgId: string, fileId: string | null) =>
      authRequest<Schemas["LogoRead"]>("PUT", `${org(orgId)}/logo`, { file_id: fileId }),
  },

  members: {
    list: (orgId: string, after: string | null, limit = 50) => {
      const query = new URLSearchParams({ limit: String(limit) });
      if (after) query.set("after", after);
      return authRequest<MemberPage>(
        "GET",
        `/v1/organizations/${encodeURIComponent(orgId)}/members?${query.toString()}`,
      );
    },
    changeRole: (orgId: string, userId: string, role: Role) =>
      authRequest<Member>(
        "PATCH",
        `/v1/organizations/${encodeURIComponent(orgId)}/members/${encodeURIComponent(userId)}`,
        { role },
      ),
    remove: (orgId: string, userId: string) =>
      authRequest<undefined>(
        "DELETE",
        `/v1/organizations/${encodeURIComponent(orgId)}/members/${encodeURIComponent(userId)}`,
      ),
    transfer: (orgId: string, input: OwnershipTransfer) =>
      authRequest<OwnershipTransferResult>(
        "POST",
        `/v1/organizations/${encodeURIComponent(orgId)}/ownership-transfers`,
        input,
      ),
  },

  invitations: {
    create: (orgId: string, input: InvitationCreate) =>
      authRequest<Invitation>(
        "POST",
        `/v1/organizations/${encodeURIComponent(orgId)}/invitations`,
        input,
      ),
    list: (orgId: string, after: string | null, limit = 50) => {
      const query = new URLSearchParams({ limit: String(limit) });
      if (after) query.set("after", after);
      return authRequest<InvitationPage>(
        "GET",
        `/v1/organizations/${encodeURIComponent(orgId)}/invitations?${query.toString()}`,
      );
    },
    cancel: (orgId: string, invitationId: string) =>
      authRequest<undefined>(
        "DELETE",
        `/v1/organizations/${encodeURIComponent(orgId)}/invitations/${encodeURIComponent(invitationId)}`,
      ),
  },

  /** Platform staff (Step 2.7): the server answers 403 to anyone else. */
  admin: {
    organizations: (filters: { type?: "buyer" | "factory" | undefined; verified?: boolean | undefined; control?: ControlFilter | undefined }, after: string | null, limit = 50) => {
      const query = new URLSearchParams({ limit: String(limit) });
      if (filters.type) query.set("type", filters.type);
      if (filters.verified !== undefined) query.set("verified", String(filters.verified));
      if (filters.control) query.set("control", filters.control);
      if (after) query.set("after", after);
      return authRequest<AdminOrganizationPage>("GET", `/v1/admin/organizations?${query.toString()}`);
    },
    organization: (orgId: string) =>
      authRequest<AdminOrganizationDetail>("GET", `/v1/admin/organizations/${encodeURIComponent(orgId)}`),
    members: (orgId: string, after: string | null, limit = 50) => {
      const query = new URLSearchParams({ limit: String(limit) });
      if (after) query.set("after", after);
      return authRequest<MemberPage>(
        "GET",
        `/v1/admin/organizations/${encodeURIComponent(orgId)}/members?${query.toString()}`,
      );
    },
    setVerification: (orgId: string, verified: boolean) =>
      authRequest<AdminOrganization>(
        "PUT",
        `/v1/admin/organizations/${encodeURIComponent(orgId)}/verification`,
        { verified },
      ),
    auditEvents: (organizationId: string | null, after: string | null, limit = 20) => {
      const query = new URLSearchParams({ limit: String(limit) });
      if (organizationId) query.set("organization_id", organizationId);
      if (after) query.set("after", after);
      return authRequest<AuditEventPage>("GET", `/v1/admin/audit-events?${query.toString()}`);
    },
  },

  /** Staff account controls, and a factory's own subscription. */
  accounts: {
    controls: (orgId: string) => authRequest<AccountControls>("GET", `/v1/admin/organizations/${enc(orgId)}/controls`),
    /** A reason suspends; null lifts the suspension. */
    setSuspension: (orgId: string, reason: string | null) =>
      authRequest<AccountControls>("PUT", `/v1/admin/organizations/${enc(orgId)}/suspension`, {
        suspended: reason !== null,
        reason,
      }),
    setRfqBlock: (orgId: string, reason: string | null) =>
      authRequest<AccountControls>("PUT", `/v1/admin/organizations/${enc(orgId)}/rfq-block`, {
        blocked: reason !== null,
        reason,
      }),
    activate: (orgId: string, body: Schemas["SubscriptionCreate"]) =>
      authRequest<AccountControls>("POST", `/v1/admin/organizations/${enc(orgId)}/subscriptions`, body),
    cancelSubscription: (orgId: string, id: string) =>
      authRequest<AccountControls>("POST", `/v1/admin/organizations/${enc(orgId)}/subscriptions/${enc(id)}/cancel`),
    /** `testAccount` also deletes its files, and its people who are in no other organization. */
    deleteOrganization: (orgId: string, testAccount = false) =>
      authRequest<undefined>("DELETE", `/v1/admin/organizations/${enc(orgId)}${testAccount ? "?test_account=true" : ""}`),
    subscription: (orgId: string) =>
      authRequest<FactorySubscription>("GET", `/v1/organizations/${enc(orgId)}/subscription`),
  },

  operations: {
    get: (id: string) => authRequest<Operation>("GET", `/v1/operations/${encodeURIComponent(id)}`),
    cancel: (id: string) =>
      authRequest<Operation>("POST", `/v1/operations/${encodeURIComponent(id)}/cancel`),
  },

  notifications: {
    list: (after: string | null, limit = 20) => {
      const query = new URLSearchParams({ limit: String(limit) });
      if (after) query.set("after", after);
      return authRequest<NotificationPage>("GET", `/v1/me/notifications?${query.toString()}`);
    },
    unreadCount: () =>
      authRequest<Schemas["UnreadCount"]>("GET", "/v1/me/notifications/unread-count"),
    read: (id: string) =>
      authRequest<undefined>("POST", `/v1/me/notifications/${encodeURIComponent(id)}/read`),
    readAll: () => authRequest<undefined>("POST", "/v1/me/notifications/read-all"),
    preferences: () => authRequest<EmailPreference[]>("GET", "/v1/me/notification-preferences"),
    setPreference: (category: "invitations" | "sourcing", emailEnabled: boolean) =>
      authRequest<EmailPreference[]>("PUT", "/v1/me/notification-preferences", {
        category,
        email_enabled: emailEnabled,
      }),
  },

  vocabulary: () => authRequest<Vocabulary>("GET", "/v1/vocabulary"),

  factory: {
    profile: (orgId: string) => authRequest<FactoryProfile>("GET", `${org(orgId)}/factory`),
    saveProfile: (orgId: string, input: FactoryProfileWrite) =>
      authRequest<FactoryProfile>("PUT", `${org(orgId)}/factory`, input),
    overview: (orgId: string) => authRequest<FactoryOverview>("GET", `${org(orgId)}/factory/overview`),
    capabilities: (orgId: string) =>
      authRequest<CapabilityPage>("GET", `${org(orgId)}/factory/capabilities?limit=100`),
    /** ``key`` is kept for one form submission so a retry cannot create twice. */
    addCapability: (orgId: string, input: CapabilityWrite, key: string) =>
      authRequest<Capability>("POST", `${org(orgId)}/factory/capabilities`, input, {
        "Idempotency-Key": key,
      }),
    updateCapability: (orgId: string, id: string, input: CapabilityPatch) =>
      authRequest<Capability>("PATCH", `${org(orgId)}/factory/capabilities/${enc(id)}`, input),
    deleteCapability: (orgId: string, id: string, version: number) =>
      authRequest<undefined>(
        "DELETE",
        `${org(orgId)}/factory/capabilities/${enc(id)}?version=${String(version)}`,
      ),
    gallery: (orgId: string) => authRequest<Gallery>("GET", `${org(orgId)}/factory/gallery`),
    saveGallery: (orgId: string, version: number, fileIds: string[]) =>
      authRequest<Gallery>("PUT", `${org(orgId)}/factory/gallery`, { version, file_ids: fileIds }),
  },

  // Phase 5, Step 5.1: the buyer's RFQs. Creates and duplicates carry an
  // Idempotency-Key the caller keeps for retries of the same action.
  rfqs: {
    list: (orgId: string, params: { status?: RfqStatus; q?: string; withQuotations?: boolean; after?: string } = {}) => {
      const query = new URLSearchParams({ limit: "20" });
      if (params.withQuotations) query.set("with_quotations", "true");
      if (params.status) query.set("status", params.status);
      if (params.q) query.set("q", params.q);
      if (params.after) query.set("after", params.after);
      return authRequest<RfqPage>("GET", `${org(orgId)}/rfqs?${query.toString()}`);
    },
    get: (orgId: string, id: string) => authRequest<Rfq>("GET", `${org(orgId)}/rfqs/${enc(id)}`),
    create: (orgId: string, input: RfqWrite, key: string) =>
      authRequest<Rfq>("POST", `${org(orgId)}/rfqs`, input, { "Idempotency-Key": key }),
    replace: (orgId: string, id: string, input: RfqWrite, version: number) =>
      authRequest<Rfq>("PUT", `${org(orgId)}/rfqs/${enc(id)}`, { ...input, version }),
    remove: (orgId: string, id: string, version: number) =>
      authRequest<undefined>("DELETE", `${org(orgId)}/rfqs/${enc(id)}?version=${String(version)}`),
    publish: (orgId: string, id: string, version: number) =>
      authRequest<Rfq>("POST", `${org(orgId)}/rfqs/${enc(id)}/publish`, { version }),
    extend: (orgId: string, id: string, version: number, quoteDeadline: string) =>
      authRequest<Rfq>("POST", `${org(orgId)}/rfqs/${enc(id)}/deadline`, {
        version,
        quote_deadline: quoteDeadline,
      }),
    close: (orgId: string, id: string, version: number) =>
      authRequest<Rfq>("POST", `${org(orgId)}/rfqs/${enc(id)}/close`, { version }),
    cancel: (orgId: string, id: string, version: number, reason: RfqCancelReason, note: string | null) =>
      authRequest<Rfq>("POST", `${org(orgId)}/rfqs/${enc(id)}/cancel`, {
        version,
        reason,
        ...(note ? { note } : {}),
      }),
    duplicate: (orgId: string, id: string, key: string) =>
      authRequest<Rfq>("POST", `${org(orgId)}/rfqs/${enc(id)}/duplicate`, {}, { "Idempotency-Key": key }),
    attachment: (orgId: string, id: string, fileId: string) =>
      authDownload(`${org(orgId)}/rfqs/${enc(id)}/attachments/${enc(fileId)}/content`),
    // Step 5.3: the buyer's quotations (E28–E32) and the award (E33).
    quotations: (orgId: string, id: string) =>
      authRequest<BuyerQuotationSummary[]>("GET", `${org(orgId)}/rfqs/${enc(id)}/quotations`),
    quotation: (orgId: string, id: string, quotationId: string) =>
      authRequest<BuyerQuotation>(
        "GET",
        `${org(orgId)}/rfqs/${enc(id)}/quotations/${enc(quotationId)}`,
      ),
    comparison: (orgId: string, id: string) =>
      authRequest<Comparison>("GET", `${org(orgId)}/rfqs/${enc(id)}/comparison`),
    quotationAttachment: (
      orgId: string,
      id: string,
      quotationId: string,
      revisionId: string,
      fileId: string,
    ) =>
      authDownload(
        `${org(orgId)}/rfqs/${enc(id)}/quotations/${enc(quotationId)}/revisions/${enc(revisionId)}/attachments/${enc(fileId)}/content`,
      ),
    award: (
      orgId: string,
      id: string,
      body: { quotation_id: string; revision_id: string; version: number; note?: string | null },
      key: string,
    ) =>
      authRequest<AwardResult>("POST", `${org(orgId)}/rfqs/${enc(id)}/award`, body, {
        "Idempotency-Key": key,
      }),
    // Phase 6A.5: ranked factory suggestions for an open RFQ (feature flag:
    // 404 when off). Read-only: inviting goes through `invite`.
    suggestions: (orgId: string, id: string) =>
      authRequest<SuggestionPage>("GET", `${org(orgId)}/rfqs/${enc(id)}/factory-suggestions`),
    // Step 5.2: invitations of one RFQ (E13–E15).
    invitations: (orgId: string, id: string) =>
      authRequest<BuyerInvitation[]>("GET", `${org(orgId)}/rfqs/${enc(id)}/invitations`),
    invite: (orgId: string, id: string, factoryOrgIds: string[], key: string) =>
      authRequest<BuyerInvitation[]>(
        "POST",
        `${org(orgId)}/rfqs/${enc(id)}/invitations`,
        { factory_org_ids: factoryOrgIds },
        { "Idempotency-Key": key },
      ),
    revoke: (
      orgId: string,
      id: string,
      invitationId: string,
      version: number,
      reason: RevokeReason,
      note: string | null,
    ) =>
      authRequest<BuyerInvitation>(
        "POST",
        `${org(orgId)}/rfqs/${enc(id)}/invitations/${enc(invitationId)}/revoke`,
        { version, reason, ...(note ? { note } : {}) },
      ),
  },

  designs: {
    list: (orgId: string, after = "", kind: DesignKind = "design") =>
      authRequest<DesignPage>("GET", `${org(orgId)}/designs?limit=12&kind=${kind}${after ? `&after=${enc(after)}` : ""}`),
    get: (orgId: string, id: string) => authRequest<Design>("GET", `${org(orgId)}/designs/${enc(id)}`),
    create: (orgId: string, name: string, document: DesignDocument, kind: DesignKind = "design") =>
      authRequest<Design>("POST", `${org(orgId)}/designs`, { name, document, kind }),
    replace: (orgId: string, id: string, version: number, name: string, document: DesignDocument) =>
      authRequest<Design>("PUT", `${org(orgId)}/designs/${enc(id)}`, { version, name, document }),
    remove: (orgId: string, id: string) => authRequest<undefined>("DELETE", `${org(orgId)}/designs/${enc(id)}`),
    stats: (orgId: string) => authRequest<DesignStats>("GET", `${org(orgId)}/designs/stats`),
    versions: (orgId: string, id: string) =>
      authRequest<Schemas["VersionList"]>("GET", `${org(orgId)}/designs/${enc(id)}/versions`),
    version: (orgId: string, versionId: string) =>
      authRequest<DesignVersion>("GET", `${org(orgId)}/designs/versions/${enc(versionId)}`),
    /** Freeze the saved design named by `version`. */
    freeze: (orgId: string, id: string, version: number, kind: "manual" | "submitted", label: string | null = null) =>
      authRequest<DesignVersionSummary>("POST", `${org(orgId)}/designs/${enc(id)}/versions`, { version, kind, label }),
    restore: (orgId: string, id: string, version: number, versionId: string) =>
      authRequest<Design>("POST", `${org(orgId)}/designs/${enc(id)}/restore`, { version, version_id: versionId }),
  },

  brandKit: {
    get: (orgId: string) => authRequest<BrandKit>("GET", `${org(orgId)}/brand-kit`),
    save: (orgId: string, version: number, kit: BrandKitContent) =>
      authRequest<BrandKit>("PUT", `${org(orgId)}/brand-kit`, { version, kit }),
  },

  buyerDashboard: (orgId: string) => authRequest<BuyerDashboard>("GET", `${org(orgId)}/buyer-dashboard`),

  // Step 5.2: the buyers' factory directory (E12, members).
  directory: (
    orgId: string,
    params: { q?: string; packagingTypeId?: string; governorateId?: string; verified?: boolean; after?: string } = {},
  ) => {
    const query = new URLSearchParams({ limit: "20" });
    if (params.verified !== undefined) query.set("verified", String(params.verified));
    if (params.q) query.set("q", params.q);
    if (params.packagingTypeId) query.set("packaging_type_id", params.packagingTypeId);
    if (params.governorateId) query.set("governorate_id", params.governorateId);
    if (params.after) query.set("after", params.after);
    return authRequest<DirectoryPage>("GET", `${org(orgId)}/factory-directory?${query.toString()}`);
  },

  /** One factory's page and its gallery's pictures (without their metadata). */
  directoryFactory: (orgId: string, factoryOrgId: string) =>
    authRequest<DirectoryFactory>("GET", `${org(orgId)}/factory-directory/${enc(factoryOrgId)}`),
  directoryPhoto: (orgId: string, factoryOrgId: string, fileId: string) =>
    authDownload(`${org(orgId)}/factory-directory/${enc(factoryOrgId)}/photos/${enc(fileId)}/content`),

  directoryLogo: (orgId: string, factoryOrgId: string, fileId: string) =>
    authDownload(`${org(orgId)}/factory-directory/${enc(factoryOrgId)}/logo/${enc(fileId)}/content`),

  // Step 5.2: the factory side (E16–E27, E42). Submit carries an
  // Idempotency-Key the caller keeps for retries of the same click.
  rfqInvitations: {
    list: (orgId: string, params: { status?: RfqInvitationStatusFilter; after?: string } = {}) => {
      const query = new URLSearchParams({ limit: "20" });
      if (params.status) query.set("status", params.status);
      if (params.after) query.set("after", params.after);
      return authRequest<RfqInvitationPage>("GET", `${org(orgId)}/rfq-invitations?${query.toString()}`);
    },
    get: (orgId: string, id: string) =>
      authRequest<FactoryInvitation>("GET", `${org(orgId)}/rfq-invitations/${enc(id)}`),
    accept: (orgId: string, id: string, version: number) =>
      authRequest<FactoryInvitation>("POST", `${org(orgId)}/rfq-invitations/${enc(id)}/accept`, {
        version,
      }),
    decline: (orgId: string, id: string, version: number, reason: DeclineReason, note: string | null) =>
      authRequest<FactoryInvitation>("POST", `${org(orgId)}/rfq-invitations/${enc(id)}/decline`, {
        version,
        reason,
        ...(note ? { note } : {}),
      }),
    attachment: (orgId: string, id: string, fileId: string) =>
      authDownload(`${org(orgId)}/rfq-invitations/${enc(id)}/attachments/${enc(fileId)}/content`),
    quotation: (orgId: string, id: string) =>
      authRequest<FactoryQuotation>("GET", `${org(orgId)}/rfq-invitations/${enc(id)}/quotation`),
    saveDraft: (orgId: string, id: string, input: QuotationDraftWrite) =>
      authRequest<FactoryQuotation>("PUT", `${org(orgId)}/rfq-invitations/${enc(id)}/quotation/draft`, input),
    draftFromCurrent: (orgId: string, id: string, version: number) =>
      authRequest<FactoryQuotation>(
        "POST",
        `${org(orgId)}/rfq-invitations/${enc(id)}/quotation/draft/from-current`,
        { version },
      ),
    discardDraft: (orgId: string, id: string, version: number) =>
      authRequest<undefined>(
        "DELETE",
        `${org(orgId)}/rfq-invitations/${enc(id)}/quotation/draft?version=${String(version)}`,
      ),
    submit: (orgId: string, id: string, version: number, key: string) =>
      authRequest<FactoryQuotation>(
        "POST",
        `${org(orgId)}/rfq-invitations/${enc(id)}/quotation/submit`,
        { version },
        { "Idempotency-Key": key },
      ),
    withdraw: (orgId: string, id: string, version: number, reason: WithdrawReason, note: string | null) =>
      authRequest<FactoryQuotation>("POST", `${org(orgId)}/rfq-invitations/${enc(id)}/quotation/withdraw`, {
        version,
        reason,
        ...(note ? { note } : {}),
      }),
    revision: (orgId: string, id: string, revisionId: string) =>
      authRequest<QuotationRevision>(
        "GET",
        `${org(orgId)}/rfq-invitations/${enc(id)}/quotation/revisions/${enc(revisionId)}`,
      ),
    setListing: (orgId: string, listed: boolean, version: number) =>
      authRequest<Listing>("PUT", `${org(orgId)}/factory/rfq-listing`, { listed, version }),
  },

  files: {
    list: (orgId: string, after = "") =>
      authRequest<StoredFilePage>("GET", `${org(orgId)}/files?limit=50${after ? `&after=${enc(after)}` : ""}`),
    upload: (orgId: string, file: File, purpose: FilePurpose) =>
      authUpload<StoredFile>(`${org(orgId)}/files`, file, purpose),
    content: (orgId: string, fileId: string) =>
      authDownload(`${org(orgId)}/files/${enc(fileId)}/content`),
  },

  verification: {
    get: (orgId: string) => authRequest<Verification>("GET", `${org(orgId)}/factory/verification`),
    submit: (orgId: string, documents: DocumentWrite[]) =>
      authRequest<Verification>("POST", `${org(orgId)}/factory/verification/requests`, { documents }),
    addDocuments: (orgId: string, requestId: string, version: number, documents: DocumentWrite[]) =>
      authRequest<Verification>(
        "POST",
        `${org(orgId)}/factory/verification/requests/${enc(requestId)}/documents`,
        { version, documents },
      ),
    withdraw: (orgId: string, requestId: string, version: number) =>
      authRequest<Verification>(
        "POST",
        `${org(orgId)}/factory/verification/requests/${enc(requestId)}/withdraw`,
        { version },
      ),
  },

  /**
   * Staff sourcing support (Step 5.5): read-only; every call names its
   * reason in `X-Support-Reason` and is audited by the server before any
   * data is returned. Never cached or refetched automatically by callers.
   */
  staffSourcing: {
    search: (reason: SupportReason, by: { rfq_number: number } | { order_number: number }) =>
      authRequest<StaffSearchResult>(
        "GET",
        "rfq_number" in by
          ? `/v1/staff/sourcing/search?rfq_number=${String(by.rfq_number)}`
          : `/v1/staff/sourcing/search?order_number=${String(by.order_number)}`,
        undefined,
        { "X-Support-Reason": reason },
      ),
    rfq: (reason: SupportReason, rfqId: string) =>
      authRequest<StaffRfq>("GET", `/v1/staff/sourcing/rfqs/${enc(rfqId)}`, undefined, {
        "X-Support-Reason": reason,
      }),
    quotation: (reason: SupportReason, rfqId: string, quotationId: string) =>
      authRequest<StaffQuotation>(
        "GET",
        `/v1/staff/sourcing/rfqs/${enc(rfqId)}/quotations/${enc(quotationId)}`,
        undefined,
        { "X-Support-Reason": reason },
      ),
    order: (reason: SupportReason, orderId: string) =>
      authRequest<StaffOrder>("GET", `/v1/staff/sourcing/orders/${enc(orderId)}`, undefined, {
        "X-Support-Reason": reason,
      }),
    file: (reason: SupportReason, rfqId: string, fileId: string) =>
      authDownload(`/v1/staff/sourcing/rfqs/${enc(rfqId)}/files/${enc(fileId)}/content`, {
        "X-Support-Reason": reason,
      }),
  },

  /** Staff verification (Step 4.4); the server checks the staff role and conflicts. */
  staffVerification: {
    queue: () => authRequest<StaffQueue>("GET", "/v1/admin/verification/requests?limit=100"),
    request: (id: string) => authRequest<StaffRequest>("GET", `/v1/admin/verification/requests/${enc(id)}`),
    document: (id: string, fileId: string) =>
      authDownload(`/v1/admin/verification/requests/${enc(id)}/documents/${enc(fileId)}/content`),
    reviewDocument: (
      id: string,
      fileId: string,
      body: { version: number; status: "accepted" | "needs_changes"; reason?: string | null },
    ) =>
      authRequest<StaffRequest>(
        "POST",
        `/v1/admin/verification/requests/${enc(id)}/documents/${enc(fileId)}/review`,
        body,
      ),
    approve: (id: string, body: Schemas["Approve"]) =>
      authRequest<StaffRequest>("POST", `/v1/admin/verification/requests/${enc(id)}/approve`, body),
    requestChanges: (id: string, body: Schemas["Decision"]) =>
      authRequest<StaffRequest>("POST", `/v1/admin/verification/requests/${enc(id)}/request-changes`, body),
    reject: (id: string, body: Schemas["Decision"]) =>
      authRequest<StaffRequest>("POST", `/v1/admin/verification/requests/${enc(id)}/reject`, body),
    organization: (orgId: string) =>
      authRequest<StaffOrganizationVerification>("GET", `/v1/admin/verification/organizations/${enc(orgId)}`),
    revoke: (orgId: string, body: Schemas["Revoke"]) =>
      authRequest<StaffOrganizationVerification>(
        "POST",
        `/v1/admin/verification/organizations/${enc(orgId)}/revoke`,
        body,
      ),
    override: (orgId: string, note: string) =>
      authRequest<StaffOrganizationVerification>(
        "POST",
        `/v1/admin/verification/organizations/${enc(orgId)}/override`,
        { note },
      ),
  },

  /** Staff vocabulary management (Step 4.0; staff owners write). */
  staffVocabulary: {
    list: (listName: string) => authRequest<AdminVocabularyPage>("GET", `/v1/admin/vocabulary/${enc(listName)}`),
    create: (listName: string, body: VocabularyCreate) =>
      authRequest<AdminVocabularyItem>("POST", `/v1/admin/vocabulary/${enc(listName)}`, body),
    update: (listName: string, valueId: string, body: VocabularyUpdate) =>
      authRequest<AdminVocabularyItem>("PATCH", `/v1/admin/vocabulary/${enc(listName)}/${enc(valueId)}`, body),
    unmapped: (after: string | null) => {
      const query = new URLSearchParams({ limit: "50" });
      if (after) query.set("after", after);
      return authRequest<UnmappedPage>("GET", `/v1/admin/vocabulary/unmapped?${query.toString()}`);
    },
    map: (archiveId: string, valueId: string) =>
      authRequest<undefined>("POST", `/v1/admin/vocabulary/unmapped/${enc(archiveId)}/map`, { value_id: valueId }),
  },

  /** Orders of either party (Step 5.3: E34, E35, E41; Step 5.4: E36–E40, E43). */
  orders: {
    list: (orgId: string, params: { status?: OrderStatus; after?: string } = {}) => {
      const query = new URLSearchParams({ limit: "20" });
      if (params.status) query.set("status", params.status);
      if (params.after) query.set("after", params.after);
      return authRequest<OrderPage>("GET", `${org(orgId)}/orders?${query.toString()}`);
    },
    get: (orgId: string, id: string) => authRequest<Order>("GET", `${org(orgId)}/orders/${enc(id)}`),
    document: (orgId: string, id: string, fileId: string) =>
      authDownload(`${org(orgId)}/orders/${enc(id)}/documents/${enc(fileId)}/content`),
    transition: (orgId: string, id: string, action: OrderAction, body: OrderTransition) =>
      authRequest<Order>(
        "POST",
        `${org(orgId)}/orders/${enc(id)}/${action === "request_completion" ? "request-completion" : action}`,
        body,
      ),
    messages: (orgId: string, id: string, before?: number) =>
      authRequest<OrderMessagePage>(
        "GET",
        `${org(orgId)}/orders/${enc(id)}/messages${before ? `?before=${String(before)}` : ""}`,
      ),
    sendMessage: (orgId: string, id: string, body: Schemas["OrderMessageCreate"]) =>
      authRequest<OrderMessagePage>("POST", `${org(orgId)}/orders/${enc(id)}/messages`, body),
    seenMessages: (orgId: string, id: string, seq: number) =>
      authRequest<undefined>("POST", `${org(orgId)}/orders/${enc(id)}/messages/seen`, { seq }),
    messageFile: (orgId: string, id: string, fileId: string) =>
      authDownload(`${org(orgId)}/orders/${enc(id)}/messages/files/${enc(fileId)}/content`),
    unreadMessages: (orgId: string) =>
      authRequest<Schemas["OrderUnreadRead"]>("GET", `${org(orgId)}/order-messages/unread`),
  },

  /** The Packly owner's view of the work; every read is recorded by the server. */
  activity: {
    overview: (period: OwnerPeriod) => authRequest<OwnerOverview>("GET", `/v1/admin/activity?period=${period}`),
    orders: (period: OwnerPeriod, status: OrderStatus | "", after: string | null) => {
      const query = new URLSearchParams({ period });
      if (status) query.set("status", status);
      if (after) query.set("after", after);
      return authRequest<Schemas["OwnerOrderPage"]>("GET", `/v1/admin/activity/orders?${query.toString()}`);
    },
    order: (id: string) => authRequest<OwnerOrder>("GET", `/v1/admin/activity/orders/${enc(id)}`),
    messages: (id: string, before: number | null) =>
      authRequest<OrderMessagePage>(
        "GET",
        `/v1/admin/activity/orders/${enc(id)}/messages${before ? `?before=${String(before)}` : ""}`,
      ),
    messageFile: (id: string, fileId: string) =>
      authDownload(`/v1/admin/activity/orders/${enc(id)}/messages/files/${enc(fileId)}/content`),
    organization: (orgId: string) =>
      authRequest<OwnerActivity>("GET", `/v1/admin/activity/organizations/${enc(orgId)}`),
  },

  myInvitations: {
    list: () => authRequest<MyInvitation[]>("GET", "/v1/me/invitations"),
    accept: (invitationId: string) =>
      authRequest<MyInvitationAccepted>(
        "POST",
        `/v1/me/invitations/${encodeURIComponent(invitationId)}/accept`,
      ),
    decline: (invitationId: string) =>
      authRequest<undefined>(
        "POST",
        `/v1/me/invitations/${encodeURIComponent(invitationId)}/decline`,
      ),
  },
};
