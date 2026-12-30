/**
 * What Google Tag Manager is told (the container is installed in index.html).
 *
 * Only what happened: an event name, a page without its ids, and values from
 * fixed lists. Never a name, an email, a phone, an id, a price, a file name or
 * anything a person typed. Nothing here can stop the page from working.
 */
export interface EventDetails {
  /** Which step of a form, or of the brand starter. */
  step?: string;
  /** Whose guide video. */
  side?: "buyer" | "factory";
  account_type?: "buyer" | "factory";
  method?: "email" | "google";
  file_type?: string;
  /** For `action_failed`: the event that would have been sent, and the API's error code. */
  action?: string;
  error_code?: string;
}

declare global {
  interface Window {
    dataLayer?: Record<string, unknown>[];
  }
}

// GTM keeps the last value of every key, so each event says all of them: a
// step of one form is never reported with the next event.
const NONE = {
  step: undefined,
  side: undefined,
  account_type: undefined,
  method: undefined,
  file_type: undefined,
  action: undefined,
  error_code: undefined,
} satisfies Record<keyof EventDetails, undefined>;

/** Campaign parameters, the only part of a query that is passed on. */
const CAMPAIGN = /^(utm_[a-z_]+|gclid|gbraid|wbraid|fbclid|ttclid|msclkid)$/;

/** `/o/0198…/rfqs/0198…` → `/o/:id/rfqs/:id`: only plain words are kept. */
export function pagePath(pathname: string): string {
  return pathname.split("/").map((part) => (/^[a-z][a-z-]{0,39}$/.test(part) || part === "" ? part : ":id")).join("/");
}

export function pageLocation(url: URL): string {
  const query = new URLSearchParams([...url.searchParams].filter(([key]) => CAMPAIGN.test(key))).toString();
  return `${url.origin}${pagePath(url.pathname)}${query ? `?${query}` : ""}`;
}

export function track(event: string, details: EventDetails = {}): void {
  try {
    const url = new URL(window.location.href);
    (window.dataLayer ??= []).push({
      ...NONE,
      ...details,
      event,
      page_path: pagePath(url.pathname),
      page_location: pageLocation(url),
    });
  } catch {
    // Counting visits must never get in anyone's way.
  }
}

// What each finished request means. Reads, autosaves, "seen" marks and the
// staff's own actions are left out on purpose.
const ORG = "/v1/organizations/:id";
const ACTIONS: Record<string, string> = {
  "POST /v1/auth/email/otp/request": "code_requested",
  "POST /v1/auth/register": "sign_up",
  "POST /v1/auth/google/register": "sign_up",
  "POST /v1/auth/login": "login",
  "POST /v1/auth/password/reset": "password_reset",
  "POST /v1/organizations": "organization_created",
  [`PATCH ${ORG}`]: "organization_updated",
  [`PUT ${ORG}/logo`]: "logo_saved",
  [`POST ${ORG}/invitations`]: "member_invited",
  "POST /v1/me/invitations/:id/accept": "member_invitation_accepted",
  "POST /v1/me/invitations/:id/decline": "member_invitation_declined",
  [`POST ${ORG}/files`]: "file_uploaded",

  // The buyer
  [`POST ${ORG}/rfqs`]: "rfq_draft_created",
  [`PUT ${ORG}/rfqs/:id`]: "rfq_draft_saved",
  [`DELETE ${ORG}/rfqs/:id`]: "rfq_draft_deleted",
  [`POST ${ORG}/rfqs/:id/publish`]: "rfq_published",
  [`POST ${ORG}/rfqs/:id/deadline`]: "rfq_deadline_changed",
  [`POST ${ORG}/rfqs/:id/close`]: "rfq_closed",
  [`POST ${ORG}/rfqs/:id/cancel`]: "rfq_cancelled",
  [`POST ${ORG}/rfqs/:id/duplicate`]: "rfq_duplicated",
  [`POST ${ORG}/rfqs/:id/invitations`]: "factory_invited",
  [`POST ${ORG}/rfqs/:id/invitations/:id/revoke`]: "factory_invitation_revoked",
  [`POST ${ORG}/rfqs/:id/award`]: "quotation_awarded",
  [`POST ${ORG}/designs`]: "design_created",
  [`POST ${ORG}/designs/:id/versions`]: "design_version_saved",
  [`PUT ${ORG}/brand-kit`]: "brand_kit_saved",

  // The factory
  [`PUT ${ORG}/factory`]: "factory_profile_saved",
  [`POST ${ORG}/factory/capabilities`]: "factory_product_added",
  [`PATCH ${ORG}/factory/capabilities/:id`]: "factory_product_updated",
  [`PUT ${ORG}/factory/gallery`]: "factory_gallery_saved",
  [`PUT ${ORG}/factory/rfq-listing`]: "factory_listing_changed",
  [`POST ${ORG}/factory/verification/requests`]: "verification_submitted",
  [`POST ${ORG}/factory/verification/requests/:id/documents`]: "verification_documents_added",
  [`POST ${ORG}/rfq-invitations/:id/accept`]: "rfq_invitation_accepted",
  [`POST ${ORG}/rfq-invitations/:id/decline`]: "rfq_invitation_declined",
  [`PUT ${ORG}/rfq-invitations/:id/quotation/draft`]: "quotation_draft_saved",
  [`POST ${ORG}/rfq-invitations/:id/quotation/submit`]: "quotation_submitted",
  [`POST ${ORG}/rfq-invitations/:id/quotation/withdraw`]: "quotation_withdrawn",

  // Both
  [`POST ${ORG}/orders/:id/messages`]: "order_message_sent",
};
const ORDER_STEP = /^POST \/v1\/organizations\/:id\/orders\/:id\/([a-z-]+)$/;
const ID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;

export function actionOf(method: string, path: string): string | null {
  const request = `${method} ${(path.split("?")[0] ?? "").replace(ID, ":id")}`;
  const order = ORDER_STEP.exec(request)?.[1];
  return ACTIONS[request] ?? (order && order !== "messages" ? `order_${order.replaceAll("-", "_")}` : null);
}

function accountType(body: unknown): EventDetails["account_type"] {
  const sent = body as { type?: unknown; organization?: { type?: unknown } | null } | null | undefined;
  const type = sent?.organization?.type ?? sent?.type;
  return type === "buyer" || type === "factory" ? type : undefined;
}

/** Called once per request to the API, when its answer is known. */
export function trackRequest(method: string, path: string, body?: unknown, errorCode?: string): void {
  const action = actionOf(method, path);
  if (!action) return;
  const details: EventDetails = {};
  if (action === "sign_up" || action === "organization_created") {
    const type = accountType(body);
    if (type) details.account_type = type;
  }
  if (action === "sign_up") details.method = path.includes("/google/") ? "google" : "email";
  if (errorCode === undefined) track(action, details);
  else track("action_failed", { ...details, action, error_code: errorCode });
}
