import { describe, expect, it } from "vitest";
import type { Verification } from "../../api/http";
import { documentStatus } from "./FactoryDashboard";
import { reusableDocuments } from "./FactoryVerificationPage";
import { toWrite as capabilityWrite } from "./FactoryProductsPage";
import { changedLocked, toWrite as profileWrite } from "./FactoryProfilePage";

const form = {
  name: " Nile Pack ",
  kind: "factory" as const,
  governorate: "cairo",
  wa_phone: "+201012345678",
  city: "",
  address: " 10 Street ",
  description: "",
  established_year: "1999",
  workforce_band: "",
  coverage_all: true,
  coverage: ["giza"],
  services: [],
};

describe("factory profile form", () => {
  it("trims, clears empty optional fields and drops coverage when it is all", () => {
    expect(profileWrite(form, 3)).toEqual({
      version: 3,
      name: "Nile Pack",
      kind: "factory",
      governorate: "cairo",
      wa_phone: "+201012345678",
      city: null,
      address: "10 Street",
      description: null,
      established_year: 1999,
      workforce_band: null,
      coverage_all: true,
      coverage: [],
      services: [],
    });
  });

  it("detects changes to the locked fields only (PD-3)", () => {
    expect(changedLocked(form, { ...form, description: "new" })).toEqual([]);
    expect(changedLocked(form, { ...form, name: "Other", governorate: "giza" })).toEqual(["name", "governorate"]);
    expect(changedLocked(form, { ...form, name: "Nile Pack" })).toEqual([]); // whitespace only
  });
});

describe("capability form", () => {
  it("sends numbers and nulls for empty sizes", () => {
    const body = capabilityWrite(
      {
        offering: "product",
        packaging_type: "box",
        product_type: "",
        summary: " Boxes ",
        moq: "500",
        moq_unit: "piece",
        lead_time: "2",
        lead_time_unit: "week",
        materials: ["kraft"],
        printing_methods: [],
        finishes: [],
        size_min_mm: "",
        size_max_mm: "300",
      },
      5,
    );
    expect(body).toMatchObject({ sort_order: 5, product_type: null, summary: "Boxes", moq: 500, lead_time: 2, size_min_mm: null, size_max_mm: 300 });
  });
});

const doc = (type: string, status: string, reason: string | null = null) => ({
  document_type: type,
  file_id: `f-${type}-${status}`,
  review_status: status,
  review_reason: reason,
});
const request = (status: string, documents: ReturnType<typeof doc>[]) => ({
  id: status,
  kind: "review",
  status,
  submitted_at: "2026-12-01T00:00:00Z",
  decided_at: null,
  reasons: [],
  staff_note: null,
  version: 1,
  documents,
});
const base: Verification = {
  state: "unverified",
  required_documents: ["commercial_register", "tax_card"],
  optional_documents: [],
  grant: null,
  open_request: null,
  history: [],
  revocations: [],
};

describe("missing documents card", () => {
  it("reports missing, uploaded, accepted and needs-replacement per type", () => {
    expect(documentStatus(base, "tax_card").text).toBe("غير مرفوع");
    const open = { ...base, open_request: request("submitted", [doc("tax_card", "pending"), doc("commercial_register", "accepted")]) };
    expect(documentStatus(open, "tax_card").text).toBe("مرفوع — بانتظار المراجعة");
    expect(documentStatus(open, "commercial_register").text).toBe("مقبول");
    const changes = { ...base, history: [request("changes_requested", [doc("tax_card", "needs_changes", "document_expired")])] };
    expect(documentStatus(changes, "tax_card")).toMatchObject({ text: "يحتاج استبدال", reason: "document_expired" });
    const approved = { ...base, history: [request("approved", [doc("tax_card", "accepted")])] };
    expect(documentStatus(approved, "tax_card").text).toBe("مقبول");
  });
});

describe("resubmission after changes requested (J4)", () => {
  it("reuses only the accepted documents of the latest request", () => {
    const changes = request("changes_requested", [doc("tax_card", "needs_changes", "document_expired"), doc("commercial_register", "accepted")]);
    expect(reusableDocuments({ ...base, history: [changes] })).toEqual([
      { type: "commercial_register", id: "f-commercial_register-accepted", filename: null, size: null, reused: true },
    ]);
  });

  it("reuses nothing after other outcomes, or while a request is open", () => {
    const accepted = [doc("commercial_register", "accepted")];
    expect(reusableDocuments(base)).toEqual([]);
    expect(reusableDocuments({ ...base, history: [request("rejected", accepted)] })).toEqual([]);
    expect(reusableDocuments({ ...base, history: [request("withdrawn", accepted), request("changes_requested", accepted)] })).toEqual([]);
    expect(reusableDocuments({ ...base, open_request: request("submitted", []), history: [request("changes_requested", accepted)] })).toEqual([]);
  });
});
