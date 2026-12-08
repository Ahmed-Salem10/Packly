/**
 * Typed calls to the Packly API. Same-origin only (the dev server proxies
 * /v1). Unsafe requests under /v1/auth carry X-Packly-CSRF (design 6.4).
 */
import type { RefreshResult } from "../auth/session";
import { CSRF_HEADER, REQUEST_DEFAULTS, session } from "../auth/session";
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
export type FilePurpose = "general" | "gallery" | "verification";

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
  return readJson<T>(response);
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
  return readJson<T>(result);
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
  return readJson<T>(result);
}

/** A protected download as a Blob (the files API needs the bearer token). */
export async function authDownload(path: string): Promise<Blob> {
  const result = await session.authorized((token) =>
    fetch(path, { ...REQUEST_DEFAULTS, headers: { Authorization: `Bearer ${token}` } }),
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

  async verifyCode(email: string, code: string): Promise<void> {
    session.accept(
      await publicRequest<AccessToken>("POST", "/v1/auth/email/otp/verify", { email, code }),
    );
  },

  async register(input: { email: string; code: string; name: string; phone?: string }) {
    session.accept(await publicRequest<AccessToken>("POST", "/v1/auth/register", input));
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
    organizations: (filters: { type?: "buyer" | "factory" | undefined; verified?: boolean | undefined }, after: string | null, limit = 50) => {
      const query = new URLSearchParams({ limit: String(limit) });
      if (filters.type) query.set("type", filters.type);
      if (filters.verified !== undefined) query.set("verified", String(filters.verified));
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
    setPreference: (category: "invitations", emailEnabled: boolean) =>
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

  files: {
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
