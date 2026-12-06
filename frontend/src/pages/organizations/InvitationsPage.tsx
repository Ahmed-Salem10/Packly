import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import type { Invitation } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { ME_KEY } from "../../app/useMe";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { MailIcon, RefreshIcon } from "../../components/icons";
import { Badge, Button, Card, Notice, RadioCard, Skeleton, TextField } from "../../components/ui";
import { orgInvitationsKey, useOrgInvitations } from "../../features/invitations/queries";
import { ROLE_LABEL } from "../../features/organizations/labels";
import { orgKey } from "../../features/organizations/queries";
import { invitationLimitMessage, messageFor } from "../../lib/messages";
import { dayOf } from "../invitations/MyInvitations";
import { useOrgDetail } from "./OrgLayout";

type InviteRole = "member" | "viewer";

const ROLE_HELP: Record<InviteRole, string> = {
  member: "يعمل داخل المنشأة دون إدارة الأعضاء.",
  viewer: "يطّلع فقط دون أي تعديل.",
};

const inviteSchema = z.object({
  email: z
    .string()
    .trim()
    .min(1, { error: "اكتب البريد الإلكتروني." })
    .max(100, { error: "البريد الإلكتروني أطول من 100 حرف." })
    .pipe(z.email({ error: "اكتب بريداً إلكترونياً صحيحاً." })),
  role: z.enum(["member", "viewer"]),
});

/**
 * `/o/:orgId/invitations` (Step 2.6 design 8): owners invite an address and
 * manage pending invitations. Non-owners see an explanation, never the list;
 * the server answers 403 for them anyway.
 */
export function InvitationsPage() {
  const { organization: org, role } = useOrgDetail();
  const isOwner = role === "owner";
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-headline font-bold">الدعوات</h1>
        <p className="text-body text-on-surface-variant">
          ادعُ أشخاصاً إلى {org.name}. يرى المدعو الدعوة بعد تسجيل الدخول ببريده الإلكتروني، ولا يُرسل أي بريد.
        </p>
      </div>
      {isOwner ? (
        <>
          <InviteForm orgId={org.id} />
          <PendingList orgId={org.id} />
        </>
      ) : (
        <Notice tone="info">إدارة الدعوات متاحة لمالكي المنشأة فقط.</Notice>
      )}
    </div>
  );
}

/** 403 or 404: the caller's role or membership changed; re-read the server. */
async function refreshAfterError(queryClient: ReturnType<typeof useQueryClient>, orgId: string, e: unknown) {
  if (e instanceof ApiError && (e.status === 403 || (e.status === 404 && e.code === "not_found"))) {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ME_KEY }),
      queryClient.invalidateQueries({ queryKey: orgKey(orgId) }),
    ]);
  } else {
    await queryClient.invalidateQueries({ queryKey: orgInvitationsKey(orgId) });
  }
}

function InviteForm({ orgId }: { orgId: string }) {
  const queryClient = useQueryClient();
  const [result, setResult] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const form = useForm<z.input<typeof inviteSchema>, unknown, z.output<typeof inviteSchema>>({
    resolver: zodResolver(inviteSchema),
    defaultValues: { email: "", role: "member" },
  });
  const submit = form.handleSubmit(async (values) => {
    setResult(null);
    try {
      const created = await api.invitations.create(orgId, values);
      form.reset({ email: "", role: values.role });
      setResult({
        tone: "success",
        text: `تمت دعوة ${created.email}. ستظهر له الدعوة عند تسجيل الدخول بهذا البريد.`,
      });
      await queryClient.invalidateQueries({ queryKey: orgInvitationsKey(orgId) });
    } catch (e) {
      setResult({ tone: "error", text: invitationLimitMessage(e) ?? messageFor(e) });
      await refreshAfterError(queryClient, orgId, e);
    }
  });
  const errors = form.formState.errors;
  return (
    <Card className="p-6">
      <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-5">
        <h2 className="text-title font-bold">دعوة جديدة</h2>
        {result && <Notice tone={result.tone}>{result.text}</Notice>}
        <TextField
          label="البريد الإلكتروني"
          type="email"
          dir="ltr"
          autoComplete="off"
          inputMode="email"
          maxLength={100}
          error={errors.email?.message}
          {...form.register("email")}
        />
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1.5 text-label font-semibold">الصلاحية</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            {(["member", "viewer"] as const).map((value) => (
              <RadioCard
                key={value}
                value={value}
                title={ROLE_LABEL[value]}
                description={ROLE_HELP[value]}
                {...form.register("role")}
              />
            ))}
          </div>
        </fieldset>
        <div>
          <Button type="submit" loading={form.formState.isSubmitting}>
            <MailIcon size={18} />
            إرسال الدعوة
          </Button>
        </div>
      </form>
    </Card>
  );
}

function PendingList({ orgId }: { orgId: string }) {
  const queryClient = useQueryClient();
  const invitations = useOrgInvitations(orgId, true);
  const [cancelling, setCancelling] = useState<Invitation | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const returnFocus = useRef<HTMLElement | null>(null);

  const cancel = async () => {
    if (!cancelling) return;
    setPending(true);
    setError(null);
    try {
      await api.invitations.cancel(orgId, cancelling.id);
      setNotice(`أُلغيت دعوة ${cancelling.email}.`);
      setCancelling(null);
      await queryClient.invalidateQueries({ queryKey: orgInvitationsKey(orgId) });
    } catch (e) {
      setError(messageFor(e));
      await refreshAfterError(queryClient, orgId, e);
    } finally {
      setPending(false);
    }
  };

  if (invitations.isPending) {
    return (
      <Card className="flex flex-col gap-3 p-6" aria-busy="true" aria-label="جارٍ تحميل الدعوات">
        <Skeleton className="h-5 w-56" />
        <Skeleton className="h-5 w-72" />
      </Card>
    );
  }
  if (invitations.isError) {
    return (
      <Notice
        tone="error"
        action={
          <Button variant="secondary" className="h-9" onClick={() => void invitations.refetch()}>
            <RefreshIcon size={16} />
            إعادة المحاولة
          </Button>
        }
      >
        {messageFor(invitations.error)}
      </Notice>
    );
  }
  const items = invitations.data.pages.flatMap((p) => p.items);
  return (
    // aria-label, not aria-labelledby. With aria-labelledby on this region,
    // Playwright's Firefox page process crashed in E3 (CI run 47704749342
    // and locally) after an interaction followed by an axe scan. Swapping to
    // aria-label stopped it in every repeat; the underlying cause (Firefox,
    // Playwright or axe) was not determined. Same accessible name either way.
    <section aria-label="الدعوات المعلقة" className="flex flex-col gap-3">
      <h2 className="text-title font-bold">
        الدعوات المعلقة
      </h2>
      {notice && <Notice tone="success">{notice}</Notice>}
      {items.length === 0 ? (
        <Card className="p-6">
          <p className="text-body text-on-surface-variant">لا توجد دعوات معلقة.</p>
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <ul className="divide-y divide-outline-variant" aria-label="الدعوات المعلقة">
            {items.map((inv) => (
              <li key={inv.id} className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center">
                <div className="flex min-w-0 flex-1 flex-col gap-1">
                  <span dir="ltr" className="truncate text-start text-label font-semibold">
                    {inv.email}
                  </span>
                  <span className="flex flex-wrap items-center gap-2 text-body-sm text-on-surface-variant">
                    <Badge>{ROLE_LABEL[inv.role]}</Badge>
                    {inv.status === "expired" ? (
                      <Badge tone="warning">منتهية</Badge>
                    ) : (
                      <span>
                        تنتهي في <span dir="ltr" className="tabular-nums">{dayOf(inv.expires_at)}</span>
                      </span>
                    )}
                    {inv.invited_by ? <span>· من {inv.invited_by.name}</span> : null}
                  </span>
                </div>
                <div>
                  <Button
                    variant="secondary"
                    className="h-9"
                    onClick={(e) => {
                      returnFocus.current = e.currentTarget;
                      setError(null);
                      setNotice(null);
                      setCancelling(inv);
                    }}
                    aria-label={`إلغاء دعوة ${inv.email}`}
                  >
                    إلغاء الدعوة
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {invitations.hasNextPage && (
        <div>
          <Button
            variant="secondary"
            loading={invitations.isFetchingNextPage}
            onClick={() => void invitations.fetchNextPage()}
          >
            عرض المزيد
          </Button>
        </div>
      )}
      <ConfirmDialog
        open={cancelling !== null}
        onOpenChange={(open) => {
          if (!open) setCancelling(null);
        }}
        title="إلغاء الدعوة"
        description={cancelling ? `لن يتمكن ${cancelling.email} من قبول هذه الدعوة بعد إلغائها.` : ""}
        confirmLabel="إلغاء الدعوة"
        cancelLabel="رجوع"
        pending={pending}
        error={error}
        onConfirm={() => void cancel()}
        returnFocusRef={returnFocus}
      />
    </section>
  );
}
