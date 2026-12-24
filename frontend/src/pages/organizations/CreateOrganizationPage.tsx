import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, Navigate, useNavigate } from "react-router";
import { z } from "zod";
import { api } from "../../api/http";
import { ME_KEY, useMe } from "../../app/useMe";
import { BuildingIcon, FactoryIcon } from "../../components/icons";
import { Button, Card, Notice, RadioCard, TextField, buttonClass } from "../../components/ui";
import { creatableTypes, rememberOrg } from "../../features/organizations/labels";
import { orgKey } from "../../features/organizations/queries";
import { messageFor, organizationLimitMessage } from "../../lib/messages";

/** Mirrors the backend rules (name 1–100, address up to 200); the server decides. */
export const createSchema = z.object({
  type: z.enum(["buyer", "factory"], { error: "اختر نوع المنشأة." }),
  name: z
    .string()
    .trim()
    .min(1, { error: "اكتب اسم المنشأة." })
    .max(100, { error: "الاسم أطول من 100 حرف." }),
  address: z.string().trim().max(200, { error: "العنوان أطول من 200 حرف." }),
});

export function CreateOrganizationPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { data: me } = useMe();
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const form = useForm<z.input<typeof createSchema>, unknown, z.output<typeof createSchema>>({
    resolver: zodResolver(createSchema),
    defaultValues: { name: "", address: "" },
  });
  const submit = form.handleSubmit(async ({ type, name, address }) => {
    setError(null);
    try {
      const created = await api.organizations.create({
        type,
        name,
        ...(address === "" ? {} : { address }),
      });
      const id = created.organization.id;
      setDone(true);
      queryClient.setQueryData(orgKey(id), created);
      await queryClient.invalidateQueries({ queryKey: ME_KEY });
      rememberOrg(id);
      await navigate(`/o/${id}`, { state: { created: true } });
    } catch (e) {
      setError(organizationLimitMessage(e) ?? messageFor(e));
    }
  });
  const errors = form.formState.errors;
  // While creating, /v1/me refreshes before the page changes: keep the form.
  // Submitting ends a moment before the page changes: `done` covers that gap,
  // or the redirect below would replace the page that says it was created.
  const types = done || form.formState.isSubmitting || !me ? (["buyer", "factory"] as const) : creatableTypes(me.memberships);
  // A brand owner already has their one organization: go straight into it.
  if (types.length === 0) {
    const own = me?.memberships.find((m) => m.role === "owner" && m.organization.type === "buyer");
    return <Navigate to={own ? `/o/${own.organization.id}` : "/"} replace />;
  }
  return (
    <div className="flex max-w-2xl flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-headline font-bold">إنشاء منشأة</h1>
        <p className="text-body text-on-surface-variant">ستكون مالك المنشأة، ويمكنك لاحقاً تعديل اسمها وعنوانها.</p>
      </div>
      <Card className="p-6">
        <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-6">
          {error && <Notice tone="error">{error}</Notice>}
          <fieldset className="flex flex-col gap-3" aria-describedby={errors.type ? "org-type-error" : undefined}>
            <legend className="mb-3 text-label font-semibold">نوع المنشأة</legend>
            <div className="grid gap-3 sm:grid-cols-2">
              {types.includes("buyer") && (
                <RadioCard
                  value="buyer"
                  title="مشتري / علامة تجارية"
                  description="تطلب منتجات التغليف من المصانع."
                  icon={<BuildingIcon size={20} />}
                  {...form.register("type")}
                />
              )}
              <RadioCard
                value="factory"
                title="مصنع"
                description="ينتج التغليف ويستقبل الطلبات."
                icon={<FactoryIcon size={20} />}
                {...form.register("type")}
              />
            </div>
            {errors.type?.message && (
              <p id="org-type-error" className="text-body-sm text-on-error-container">
                {errors.type.message}
              </p>
            )}
            <p className="text-body-sm text-on-surface-variant">لا يمكن تغيير النوع بعد الإنشاء.</p>
          </fieldset>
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
            hint="يمكنك إضافته أو تعديله لاحقاً من ملف المنشأة."
            error={errors.address?.message}
            {...form.register("address")}
          />
          <div className="flex flex-wrap gap-3">
            <Button type="submit" loading={form.formState.isSubmitting}>
              إنشاء المنشأة
            </Button>
            <Link to="/" className={buttonClass("ghost")}>
              إلغاء
            </Link>
          </div>
        </form>
      </Card>
    </div>
  );
}
