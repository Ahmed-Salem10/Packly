import { useQueryClient } from "@tanstack/react-query";
import type { SyntheticEvent } from "react";
import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import type { Rfq, Vocabulary } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { useCachedMe } from "../../app/useMe";
import { cairoToday } from "../../components/DateField";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { CheckIcon } from "../../components/icons";
import { PackagingArt } from "../../components/PackagingArt";
import { Button, cx, Notice } from "../../components/ui";
import { readHandoff } from "../../features/designs/handoff";
import { OWNER_ONLY_HINT } from "../../features/rfq/labels";
import { rfqKey, rfqsKey, useRfq } from "../../features/rfq/queries";
import { useVocabulary, valuesOf } from "../../features/vocabulary/queries";
import { track } from "../../lib/analytics";
import { addDays } from "../../lib/dates";
import { messageFor } from "../../lib/messages";
import { LoadError, LoadingCard } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";
import { BuyerOnly, newKey } from "./common";
import type { Errors, Form, ItemForm } from "./requestForm";
import { fromDesign, fromRfq, LAST, STEPS, stepOf, titleOf, toWrite, validate } from "./requestForm";
import { DeliveryStep, ProductStep, ReviewStep, SavedDesigns, SpecsStep } from "./RequestSteps";

/** The steps in reports; what people read is `STEPS`. */
const STEP_NAMES = ["product", "specs", "files_delivery", "review"];

/** `/o/:orgId/rfqs/new` and `/o/:orgId/rfqs/:rfqId/edit` (FR-RFQ-02–04, 06). */
export function RfqEditorPage() {
  return (
    <BuyerOnly>
      <Editor />
    </BuyerOnly>
  );
}

function Editor() {
  const { rfqId } = useParams();
  const { organization } = useOrgDetail();
  const existing = useRfq(organization.id, rfqId);
  const vocabulary = useVocabulary();
  if (rfqId && existing.isPending)
    return <LoadingCard label="جارٍ تحميل طلب التسعير" />;
  if (existing.isError)
    return (
      <LoadError
        error={existing.error}
        onRetry={() => void existing.refetch()}
      />
    );
  if (vocabulary.isPending)
    return <LoadingCard label="جارٍ تحميل طلب التسعير" />;
  if (vocabulary.isError)
    return (
      <LoadError
        error={vocabulary.error}
        onRetry={() => void vocabulary.refetch()}
      />
    );
  return (
    <EditorForm
      key={existing.data?.version ?? "new"}
      orgId={organization.id}
      rfq={existing.data}
      vocabulary={vocabulary.data}
    />
  );
}

/**
 * One request in four steps. The draft can be saved from any of them; the
 * last one sends it, which is saving and publishing in one go.
 */
function EditorForm({ orgId, rfq, vocabulary }: { orgId: string; rfq: Rfq | undefined; vocabulary: Vocabulary }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const location = useLocation();
  const { organization, role } = useOrgDetail();
  const user = useCachedMe()?.user;
  const packaging = valuesOf(vocabulary, "packaging_type");
  const design = rfq ? null : readHandoff(location.state);
  const [form, setForm] = useState<Form>(() => {
    const start = { name: user?.name ?? "", phone: user?.phone ?? "", deadline: { date: addDays(cairoToday(), 5), time: "18:00" } };
    return design ? fromDesign(design, packaging.find((v) => v.code === design.packaging)?.id ?? "", start) : fromRfq(rfq, start);
  });
  const [step, setStep] = useState(0);
  const [found, setErrors] = useState<Errors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [confirming, setConfirming] = useState(false);
  // One key per create attempt: a retry after a lost response is replayed.
  const createKey = useRef(newKey());
  // What the server holds. Sending saves first: if publishing then fails, the
  // next try updates that draft instead of making another one.
  const stored = useRef(rfq && { id: rfq.id, version: rfq.version });
  const heading = useRef<HTMLHeadingElement>(null);
  const moved = useRef(false);
  const editable = rfq === undefined || rfq.status === "draft";
  // An error leaves as soon as its field is right.
  const wrong = Object.keys(found).length > 0 ? validate(form, true) : {};
  const errors: Errors = Object.fromEntries(Object.entries(found).filter(([key]) => key in wrong));
  const title = titleOf(form, (id) => packaging.find((v) => v.id === id)?.label_ar);

  useEffect(() => {
    if (moved.current) heading.current?.focus();
  }, [step]);
  useEffect(() => {
    track("rfq_step", { step: STEP_NAMES[step] ?? String(step + 1) });
  }, [step]);

  const go = (to: number) => {
    moved.current = true;
    setStep(to);
  };
  /** Shows the errors of the steps before `to`, on the first step that has one. */
  const passes = (now: Errors, to: number = STEPS.length) => {
    const steps = Object.keys(now).map(stepOf).filter((s) => s < to);
    setErrors(steps.length > 0 ? now : {});
    if (steps.length === 0) return true;
    go(Math.min(...steps));
    return false;
  };
  const goTo = (to: number) => {
    if (to < step || passes(validate(form, true), to)) go(to);
  };

  const set = (patch: Partial<Form>) => {
    setForm((f) => ({ ...f, ...patch }));
  };
  const setItem = (index: number, patch: Partial<ItemForm>) => {
    setForm((f) => ({ ...f, items: f.items.map((it, i) => (i === index ? { ...it, ...patch } : it)) }));
  };

  const upload = async (files: File[]) => {
    setUploading(true);
    setFailure(null);
    try {
      for (const file of files) {
        const { id, filename, size_bytes } = await api.files.upload(orgId, file, "rfq");
        setForm((f) => ({ ...f, attachments: [...f.attachments, { file_id: id, filename, size_bytes, item_position: null }] }));
      }
    } catch (e) {
      setFailure(messageFor(e));
    } finally {
      setUploading(false);
    }
  };

  const save = async (send: boolean) => {
    if (saving) return;
    setSaving(true);
    setFailure(null);
    try {
      const body = toWrite(form, title);
      let saved = stored.current
        ? await api.rfqs.replace(orgId, stored.current.id, body, stored.current.version)
        : await api.rfqs.create(orgId, body, createKey.current);
      stored.current = { id: saved.id, version: saved.version };
      if (send) saved = await api.rfqs.publish(orgId, saved.id, saved.version);
      queryClient.setQueryData(rfqKey(orgId, saved.id), saved);
      void queryClient.invalidateQueries({ queryKey: [...rfqsKey(orgId), "list"] });
      void queryClient.invalidateQueries({ queryKey: [...rfqsKey(orgId), "dashboard"] });
      // Replaces the form, so Back cannot reopen it and save a second draft.
      void navigate(`/o/${orgId}/rfqs/${saved.id}`, { replace: true, ...(send ? { state: { invite: true } } : {}) });
    } catch (e) {
      setConfirming(false);
      if (e instanceof ApiError && e.code === "version_mismatch" && rfq) {
        await queryClient.invalidateQueries({ queryKey: rfqKey(orgId, rfq.id) });
      } else if (send && stored.current) {
        // The draft was saved: the list and its page read it again next time.
        void queryClient.invalidateQueries({ queryKey: rfqsKey(orgId), refetchType: "none" });
      }
      setFailure(messageFor(e));
      // Only after a failure: once saved, the form is on its way out and
      // another press must not save again.
      setSaving(false);
    }
  };
  const saveDraft = () => {
    if (passes(validate(form))) void save(false);
  };

  if (!editable) {
    return (
      <Notice tone="info">
        نُشر هذا الطلب ولا يمكن تعديله. يمكنك تمديد آخر موعد من صفحة الطلب.
      </Notice>
    );
  }

  const props = { form, errors, vocabulary, set, setItem };
  return (
    <form
      className="flex flex-col gap-6"
      onSubmit={(e: SyntheticEvent) => {
        e.preventDefault();
        if (step < LAST && !uploading) goTo(step + 1);
      }}
      noValidate
    >
      <div className="banner flex items-end justify-between gap-6 overflow-hidden rounded-card px-5 py-6 sm:px-8">
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <h1 className="text-headline font-bold sm:text-display">
            {rfq ? "تعديل مسودة طلب التسعير" : "طلب تسعير جديد"}
          </h1>
          <ol aria-label="خطوات الطلب" className="mt-2 grid grid-cols-4 gap-x-2 md:flex md:gap-x-6">
            {STEPS.map((name, i) => (
              <li key={name}>
                <button
                  type="button"
                  aria-current={i === step ? "step" : undefined}
                  disabled={uploading}
                  onClick={() => { goTo(i); }}
                  className="flex min-h-11 w-full flex-col items-center gap-1 rounded-control text-center text-label-sm font-semibold md:flex-row md:gap-2 md:text-label"
                >
                  <span
                    aria-hidden="true"
                    className={cx("grid size-7 shrink-0 place-items-center rounded-full border border-white/70 tabular-nums", i === step && "bg-white text-[#084a82]")}
                  >
                    {i < step ? <CheckIcon size={16} /> : i + 1}
                  </span>
                  {name}
                </button>
              </li>
            ))}
          </ol>
        </div>
        <PackagingArt only="box" className="-mb-3 hidden w-36 shrink-0 lg:block" />
      </div>
      {design && step === 0 && (
        <Notice tone="success">
          أضفنا النسخة {design.version.number} من تصميمك «{design.name}» كملف PDF مع مقاسه إلى الطلب. هذه النسخة ثابتة: أي تعديل لاحق على التصميم لن يغيّرها.
        </Notice>
      )}
      <h2 ref={heading} tabIndex={-1} className="scroll-mt-24 text-headline font-bold outline-none">{STEPS[step]}</h2>
      {step === 0 && !rfq && !design && role !== "viewer" && <SavedDesigns orgId={orgId} />}
      {step === 0 && <ProductStep {...props} />}
      {step === 1 && <SpecsStep {...props} />}
      {step === 2 && (
        <DeliveryStep {...props} orgId={orgId} uploading={uploading} onFiles={(files) => void upload(files)} onRejected={setFailure} />
      )}
      {step === LAST && <ReviewStep {...props} title={title} company={organization.name} email={user?.email ?? ""} onEdit={goTo} />}

      {failure && <Notice tone="error">{failure}</Notice>}
      <div className="flex flex-wrap items-center gap-3">
        {step < LAST ? (
          <Button key="next" type="submit" disabled={uploading || saving}>التالي</Button>
        ) : role === "owner" ? (
          <Button
            key="send"
            disabled={saving}
            onClick={() => {
              if (passes(validate(form, true))) setConfirming(true);
            }}
          >
            إرسال الطلب
          </Button>
        ) : null}
        <Button variant={step === LAST && role !== "owner" ? "primary" : "secondary"} loading={saving && !confirming} disabled={uploading || saving} onClick={saveDraft}>
          حفظ المسودة
        </Button>
        {step > 0 && <Button variant="ghost" disabled={uploading || saving} onClick={() => { go(step - 1); }}>السابق</Button>}
        <Button variant="ghost" className="ms-auto" onClick={() => void navigate(rfq ? `/o/${orgId}/rfqs/${rfq.id}` : `/o/${orgId}/rfqs`)}>
          إلغاء
        </Button>
      </div>
      {step === LAST && role !== "owner" && <p className="text-body-sm text-on-surface-variant">إرسال الطلب: {OWNER_ONLY_HINT}</p>}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title="إرسال طلب التسعير"
        description="بعد الإرسال مش هتقدر تعدّل المواصفات، بس تقدر تمدّ آخر موعد. الخطوة الجاية هتختار المصانع اللي يوصلها طلبك."
        confirmLabel="إرسال"
        cancelLabel="رجوع"
        tone="primary"
        pending={saving}
        onConfirm={() => void save(true)}
      />
    </form>
  );
}
