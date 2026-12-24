import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import type { OrganizationDetail, OrganizationUpdate } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { ME_KEY } from "../../app/useMe";
import { LogoPicker } from "../../components/LogoPicker";
import { OrgLogo } from "../../components/OrgLogo";
import { Button, Card, Notice, TextField } from "../../components/ui";
import { ROLE_LABEL, TYPE_LABEL } from "../../features/organizations/labels";
import { saveLogo } from "../../features/organizations/logo";
import { orgKey } from "../../features/organizations/queries";
import { messageFor } from "../../lib/messages";
import { VerifiedBadge } from "./VerifiedBadge";
import { useOrgDetail } from "./OrgLayout";

const editSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, { error: "اكتب اسم المنشأة." })
    .max(100, { error: "الاسم أطول من 100 حرف." }),
  address: z.string().trim().max(200, { error: "العنوان أطول من 200 حرف." }),
});

/** Only the fields that changed; an emptied address is cleared (null). */
export function changesFor(
  current: { name: string; address: string | null },
  next: { name: string; address: string },
): OrganizationUpdate | null {
  const body: OrganizationUpdate = {};
  if (next.name !== current.name) body.name = next.name;
  const address = next.address === "" ? null : next.address;
  if (address !== current.address) body.address = address;
  return Object.keys(body).length === 0 ? null : body;
}

/** Everyone can view; only owners see the form (the server enforces it too). */
export function OrgSettingsPage() {
  const detail = useOrgDetail();
  const { organization: org, role } = detail;
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-headline font-bold">ملف المنشأة</h1>
        <p className="text-body text-on-surface-variant">بيانات منشأتك كما تظهر لأعضائها.</p>
      </div>
      <Card className="p-6">
        <dl className="grid gap-5 sm:grid-cols-3">
          <div className="flex flex-col gap-1">
            <dt className="text-body-sm text-on-surface-variant">النوع</dt>
            <dd className="text-label font-semibold">{TYPE_LABEL[org.type]}</dd>
          </div>
          <div className="flex flex-col items-start gap-1">
            <dt className="text-body-sm text-on-surface-variant">التوثيق</dt>
            <dd>
              <VerifiedBadge verified={org.verified} />
            </dd>
          </div>
          <div className="flex flex-col gap-1">
            <dt className="text-body-sm text-on-surface-variant">صلاحيتك</dt>
            <dd className="text-label font-semibold">{ROLE_LABEL[role]}</dd>
          </div>
        </dl>
      </Card>
      {role === "owner" ? (
        <>
          <LogoCard key={`logo-${org.id}`} detail={detail} />
          <EditForm key={org.id} detail={detail} />
        </>
      ) : (
        <Card className="flex flex-col gap-4 p-6">
          <dl className="flex flex-col gap-4">
            <div className="flex flex-col gap-1">
              <dt className="text-body-sm text-on-surface-variant">الاسم</dt>
              <dd className="text-label font-semibold break-words">{org.name}</dd>
            </div>
            <div className="flex flex-col gap-1">
              <dt className="text-body-sm text-on-surface-variant">العنوان</dt>
              <dd className="text-label font-semibold break-words">
                {org.address ?? <span className="font-normal text-on-surface-variant">لم يُضف عنوان بعد</span>}
              </dd>
            </div>
          </dl>
          <Notice tone="info">تعديل بيانات المنشأة متاح لمالكيها فقط.</Notice>
        </Card>
      )}
    </div>
  );
}

function LogoCard({ detail: { organization: org } }: { detail: OrganizationDetail }) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [saved, setSaved] = useState<string>();
  const save = async (file: File | null) => {
    setBusy(true);
    setError(undefined);
    setSaved(undefined);
    try {
      await saveLogo(queryClient, org.id, file);
      await queryClient.invalidateQueries({ queryKey: ME_KEY });
      setSaved(file ? "تم حفظ اللوجو." : "أُزيل اللوجو.");
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card className="flex flex-col gap-4 p-6">
      {saved && <Notice tone="success">{saved}</Notice>}
      <LogoPicker
        label="لوجو المنشأة"
        hint={org.type === "factory" ? "PNG أو JPEG. يظهر للمشترين في دليل المصانع." : "PNG أو JPEG. يظهر لأعضاء منشأتك."}
        error={error}
        busy={busy}
        onPick={(file) => void save(file)}
        onRejected={setError}
        action={
          org.logo_file_id && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void save(null)}
              className="rounded-sm text-body-sm font-semibold text-on-error-container hover:underline"
            >
              إزالة اللوجو
            </button>
          )
        }
      >
        <OrgLogo orgId={org.id} fileId={org.logo_file_id} type={org.type} iconSize={28} className="size-20 rounded-full" />
      </LogoPicker>
    </Card>
  );
}

function EditForm({ detail }: { detail: OrganizationDetail }) {
  const queryClient = useQueryClient();
  const { organization: org } = detail;
  const [result, setResult] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const form = useForm<z.input<typeof editSchema>, unknown, z.output<typeof editSchema>>({
    resolver: zodResolver(editSchema),
    defaultValues: { name: org.name, address: org.address ?? "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setResult(null);
    const body = changesFor(org, values);
    if (body === null) {
      setResult({ tone: "success", text: "لا توجد تغييرات لحفظها." });
      return;
    }
    try {
      const saved = await api.organizations.update(org.id, body);
      queryClient.setQueryData(orgKey(org.id), saved);
      form.reset({ name: saved.organization.name, address: saved.organization.address ?? "" });
      await queryClient.invalidateQueries({ queryKey: ME_KEY });
      setResult({ tone: "success", text: "تم حفظ التغييرات." });
    } catch (e) {
      if (e instanceof ApiError && (e.status === 403 || e.status === 404)) {
        // The role or membership changed elsewhere: reload what the server says.
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ME_KEY }),
          queryClient.invalidateQueries({ queryKey: orgKey(org.id) }),
        ]);
      }
      setResult({ tone: "error", text: messageFor(e) });
    }
  });
  const errors = form.formState.errors;
  return (
    <Card className="p-6">
      <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-5">
        <h2 className="text-title font-bold">تعديل البيانات</h2>
        {result && <Notice tone={result.tone}>{result.text}</Notice>}
        <div className="grid items-start gap-5 md:grid-cols-2">
          <TextField
            label="اسم المنشأة"
            autoComplete="organization"
            maxLength={100}
            error={errors.name?.message}
            {...form.register("name")}
          />
          <TextField
            label="العنوان (اختياري)"
            autoComplete="street-address"
            maxLength={200}
            hint="اتركه فارغاً لحذف العنوان."
            error={errors.address?.message}
            {...form.register("address")}
          />
        </div>
        <div>
          <Button type="submit" loading={form.formState.isSubmitting} disabled={!form.formState.isDirty}>
            حفظ التغييرات
          </Button>
        </div>
      </form>
    </Card>
  );
}
