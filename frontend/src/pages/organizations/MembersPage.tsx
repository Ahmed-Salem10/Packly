import * as Menu from "@radix-ui/react-dropdown-menu";
import { useQueryClient } from "@tanstack/react-query";
import type { RefObject } from "react";
import { useRef, useState } from "react";
import { useNavigate } from "react-router";
import type { Member, PreviousOwner, Role } from "../../api/http";
import { api } from "../../api/http";
import { ME_KEY, useSignedInUserId } from "../../app/useMe";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { LogoutIcon, MoreIcon, RefreshIcon, UsersIcon } from "../../components/icons";
import { Button, Card, Notice, RadioCard, Skeleton, cx } from "../../components/ui";
import { refreshAfterMemberError, useMembers } from "../../features/members/queries";
import { RoleBadge } from "../../features/members/RoleBadge";
import { forgetOrg, ROLE_LABEL } from "../../features/organizations/labels";
import { orgKey } from "../../features/organizations/queries";
import { messageFor } from "../../lib/messages";
import { useOrgDetail } from "./OrgLayout";

const ROLE_HELP: Record<Role, string> = {
  owner: "يدير الأعضاء والملكية وبيانات المنشأة.",
  member: "يعمل داخل المنشأة دون إدارة الأعضاء.",
  viewer: "يطّلع فقط دون أي تعديل.",
};
const ROLES: Role[] = ["owner", "member", "viewer"];
const CO_OWNER_HINT = "هذا العضو مالك بالفعل. اختر دورك الجديد إن أردت التنحي";

/** Western digits, year first (design 12.3). */
function joinedOn(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}/${pad(d.getMonth() + 1)}/${pad(d.getDate())}`;
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "؟";
}

type Action =
  | { kind: "role"; member: Member }
  | { kind: "remove"; member: Member }
  | { kind: "leave" }
  | { kind: "transfer"; target: Member | null };

/**
 * `/o/:orgId/members` (Step 2.5 design 12.3). Controls follow the role the
 * server reported for this organization; the server enforces every action.
 */
export function MembersPage() {
  const { organization: org, role, member_count } = useOrgDetail();
  const me = useSignedInUserId();
  const members = useMembers(org.id);
  const [action, setAction] = useState<Action | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const returnFocus = useRef<HTMLElement | null>(null);
  const isOwner = role === "owner";
  const loaded = members.data?.pages.flatMap((p) => p.items) ?? [];
  const ownersLoaded = loaded.filter((m) => m.role === "owner").length;
  const soleOwner = isOwner && ownersLoaded === 1 && !members.hasNextPage;

  const open = (next: Action, from: HTMLElement | null) => {
    returnFocus.current = from;
    setNotice(null);
    setAction(next);
  };
  const close = () => {
    setAction(null);
  };
  const done = (text: string) => {
    setAction(null);
    setNotice(text);
  };

  return (
    <div className="flex max-w-5xl flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <h1 className="text-headline font-bold">الأعضاء</h1>
          <p className="text-body text-on-surface-variant">
            <span className="tabular-nums">{member_count}</span> {member_count === 1 ? "عضو" : "أعضاء"} في {org.name}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {isOwner && (
            <Button
              variant="secondary"
              onClick={(e) => { open({ kind: "transfer", target: null }, e.currentTarget); }}
            >
              <UsersIcon size={18} />
              نقل الملكية
            </Button>
          )}
          <Button variant="danger" onClick={(e) => { open({ kind: "leave" }, e.currentTarget); }}>
            <LogoutIcon size={18} />
            مغادرة المنشأة
          </Button>
        </div>
      </div>

      {notice && <Notice tone="success">{notice}</Notice>}

      {members.isPending ? (
        <Card className="flex flex-col gap-4 p-6">
          <div role="status" aria-busy="true" aria-label="جارٍ تحميل الأعضاء" className="flex flex-col gap-4">
            <Skeleton className="h-5 w-56" />
            <Skeleton className="h-5 w-72" />
            <Skeleton className="h-5 w-48" />
          </div>
        </Card>
      ) : members.isError && loaded.length === 0 ? (
        <Notice
          tone="error"
          action={
            <Button variant="secondary" className="h-9" onClick={() => void members.refetch()}>
              <RefreshIcon size={16} />
              إعادة المحاولة
            </Button>
          }
        >
          {messageFor(members.error)}
        </Notice>
      ) : loaded.length === 0 ? (
        <Card className="p-6">
          <p className="text-body text-on-surface-variant">لا يوجد أعضاء لعرضهم.</p>
        </Card>
      ) : (
        <>
          <MemberList members={loaded} me={me} isOwner={isOwner} onAction={open} />
          {members.hasNextPage && (
            <div>
              <Button
                variant="secondary"
                loading={members.isFetchingNextPage}
                onClick={() => void members.fetchNextPage()}
              >
                عرض المزيد
              </Button>
            </div>
          )}
          {members.isError && <Notice tone="error">{messageFor(members.error)}</Notice>}
        </>
      )}

      {action?.kind === "role" && (
        <RoleDialog
          orgId={org.id}
          member={action.member}
          self={action.member.user.id === me}
          returnFocusRef={returnFocus}
          onClose={close}
          onDone={done}
        />
      )}
      {action?.kind === "remove" && (
        <RemoveDialog
          orgId={org.id}
          member={action.member}
          returnFocusRef={returnFocus}
          onClose={close}
          onDone={done}
        />
      )}
      {action?.kind === "leave" && (
        <LeaveDialog
          orgId={org.id}
          orgName={org.name}
          me={me}
          soleOwner={soleOwner}
          returnFocusRef={returnFocus}
          onClose={close}
        />
      )}
      {action?.kind === "transfer" && (
        <TransferDialog
          orgId={org.id}
          me={me}
          candidates={loaded.filter((m) => m.user.id !== me)}
          initial={action.target}
          hasMore={members.hasNextPage}
          loadingMore={members.isFetchingNextPage}
          onLoadMore={() => void members.fetchNextPage()}
          returnFocusRef={returnFocus}
          onClose={close}
          onDone={done}
        />
      )}
    </div>
  );
}

type OnAction = (action: Action, from: HTMLElement | null) => void;

function RowActions({ member, self, onAction }: { member: Member; self: boolean; onAction: OnAction }) {
  const trigger = useRef<HTMLButtonElement>(null);
  const item =
    "flex min-h-11 cursor-pointer items-center gap-2.5 rounded-sm px-2.5 py-2 text-label outline-none data-[highlighted]:bg-surface-low";
  return (
    <Menu.Root modal={false}>
      <Menu.Trigger
        ref={trigger}
        aria-label={`إجراءات ${member.user.name}`}
        className="grid size-11 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low"
      >
        <MoreIcon size={20} />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Content
          align="end"
          sideOffset={4}
          className="z-40 min-w-52 rounded-control border border-outline-variant bg-surface-lowest p-1.5 shadow-[var(--shadow-raised)]"
        >
          <Menu.Item className={item} onSelect={() => { onAction({ kind: "role", member }, trigger.current); }}>
            {self ? "تغيير دوري" : "تغيير الدور"}
          </Menu.Item>
          {!self && (
            <>
              <Menu.Item
                className={item}
                onSelect={() => { onAction({ kind: "transfer", target: member }, trigger.current); }}
              >
                نقل الملكية إليه
              </Menu.Item>
              <Menu.Item
                className={cx(item, "text-error data-[highlighted]:text-on-error-container")}
                onSelect={() => { onAction({ kind: "remove", member }, trigger.current); }}
              >
                إزالة من المنشأة
              </Menu.Item>
            </>
          )}
        </Menu.Content>
      </Menu.Portal>
    </Menu.Root>
  );
}

function Avatar({ name }: { name: string }) {
  return (
    <span
      aria-hidden="true"
      className="grid size-9 shrink-0 place-items-center rounded-full bg-primary-container text-label font-bold text-on-primary-container"
    >
      {initials(name)}
    </span>
  );
}

function NameCell({ member, self }: { member: Member; self: boolean }) {
  return (
    <span className="flex min-w-0 items-center gap-3">
      <Avatar name={member.user.name} />
      <span className="min-w-0 break-words font-semibold">
        {member.user.name}
        {self && <span className="ms-1 font-normal text-on-surface-variant">(أنت)</span>}
      </span>
    </span>
  );
}

interface ListProps {
  members: Member[];
  me: string | null;
  isOwner: boolean;
  onAction: OnAction;
}

/** A table from `md` up, cards below it (design 12.2), in one Card. */
function MemberList({ members, me, isOwner, onAction }: ListProps) {
  const th = "px-4 py-3 text-start text-label-sm font-semibold text-on-surface-variant";
  return (
    <Card className="overflow-hidden">
      <table className="hidden w-full border-collapse md:table">
        <caption className="sr-only">أعضاء المنشأة</caption>
        <thead className="bg-surface-low">
          <tr>
            <th scope="col" className={th}>الاسم</th>
            <th scope="col" className={th}>البريد الإلكتروني</th>
            <th scope="col" className={th}>الدور</th>
            <th scope="col" className={th}>تاريخ الانضمام</th>
            {isOwner && (
              <th scope="col" className={th}>
                <span className="sr-only">الإجراءات</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {members.map((m) => {
            const self = m.user.id === me;
            return (
              <tr key={m.user.id} className="border-t border-outline-variant">
                <td className="px-4 py-3">
                  <NameCell member={m} self={self} />
                </td>
                <td className="px-4 py-3 text-body text-on-surface-variant">
                  <bdi dir="ltr">{m.user.email}</bdi>
                </td>
                <td className="px-4 py-3">
                  <RoleBadge role={m.role} />
                </td>
                <td className="px-4 py-3 text-body tabular-nums text-on-surface-variant">
                  <bdi dir="ltr">{joinedOn(m.joined_at)}</bdi>
                </td>
                {isOwner && (
                  <td className="px-2 py-1 text-end">
                    <RowActions member={m} self={self} onAction={onAction} />
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
      <ul aria-label="أعضاء المنشأة" className="flex flex-col md:hidden">
        {members.map((m) => {
          const self = m.user.id === me;
          return (
            <li key={m.user.id} className="flex items-start gap-3 border-t border-outline-variant p-4 first:border-t-0">
              <div className="flex min-w-0 flex-1 flex-col gap-2">
                <NameCell member={m} self={self} />
                <bdi dir="ltr" className="block break-all text-start text-body-sm text-on-surface-variant">
                  {m.user.email}
                </bdi>
                <div className="flex flex-wrap items-center gap-2">
                  <RoleBadge role={m.role} />
                  <span className="text-body-sm text-on-surface-variant">
                    انضم في <bdi dir="ltr" className="tabular-nums">{joinedOn(m.joined_at)}</bdi>
                  </span>
                </div>
              </div>
              {isOwner && <RowActions member={m} self={self} onAction={onAction} />}
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

// ───────────────────────── dialogs ─────────────────────────
interface DialogBase {
  orgId: string;
  returnFocusRef: RefObject<HTMLElement | null>;
  onClose: () => void;
}

function useAction() {
  const queryClient = useQueryClient();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (orgId: string, work: () => Promise<void>) => {
    setPending(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      await refreshAfterMemberError(queryClient, orgId, e);
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };
  return { queryClient, pending, error, run };
}

function RoleDialog({
  orgId,
  member,
  self,
  returnFocusRef,
  onClose,
  onDone,
}: DialogBase & { member: Member; self: boolean; onDone: (text: string) => void }) {
  const { queryClient, pending, error, run } = useAction();
  const [role, setRole] = useState<Role>(member.role);
  const name = member.user.name;
  return (
    <ConfirmDialog
      open
      onOpenChange={(o) => { if (!o) onClose(); }}
      title={self ? "تغيير دوري" : `تغيير دور ${name}`}
      description={self ? "اختر دورك في المنشأة." : `اختر الدور الجديد لـ ${name}.`}
      confirmLabel="حفظ الدور"
      tone="primary"
      pending={pending}
      error={error}
      confirmDisabled={role === member.role}
      returnFocusRef={returnFocusRef}
      onConfirm={() =>
        void run(orgId, async () => {
          await api.members.changeRole(orgId, member.user.id, role);
          await queryClient.invalidateQueries({ queryKey: orgKey(orgId) });
          if (self) await queryClient.invalidateQueries({ queryKey: ME_KEY });
          onDone(self ? `تم تغيير دورك إلى ${ROLE_LABEL[role]}.` : `تم تغيير دور ${name} إلى ${ROLE_LABEL[role]}.`);
        })
      }
    >
      <fieldset className="flex flex-col gap-2" disabled={pending}>
        <legend className="sr-only">الدور</legend>
        {ROLES.map((r) => (
          <RadioCard
            key={r}
            name="member-role"
            value={r}
            title={ROLE_LABEL[r]}
            description={ROLE_HELP[r]}
            checked={role === r}
            onChange={() => { setRole(r); }}
          />
        ))}
      </fieldset>
    </ConfirmDialog>
  );
}

function RemoveDialog({
  orgId,
  member,
  returnFocusRef,
  onClose,
  onDone,
}: DialogBase & { member: Member; onDone: (text: string) => void }) {
  const { queryClient, pending, error, run } = useAction();
  const name = member.user.name;
  return (
    <ConfirmDialog
      open
      onOpenChange={(o) => { if (!o) onClose(); }}
      title={`إزالة ${name} من المنشأة؟`}
      description={`سيفقد ${name} الوصول إلى المنشأة وبياناتها فوراً.`}
      confirmLabel="إزالة"
      pending={pending}
      error={error}
      returnFocusRef={returnFocusRef}
      onConfirm={() =>
        void run(orgId, async () => {
          await api.members.remove(orgId, member.user.id);
          await queryClient.invalidateQueries({ queryKey: orgKey(orgId) });
          onDone(`تمت إزالة ${name} من المنشأة.`);
        })
      }
    />
  );
}

function LeaveDialog({
  orgId,
  orgName,
  me,
  soleOwner,
  returnFocusRef,
  onClose,
}: DialogBase & { orgName: string; me: string | null; soleOwner: boolean }) {
  const { queryClient, pending, error, run } = useAction();
  const navigate = useNavigate();
  return (
    <ConfirmDialog
      open
      onOpenChange={(o) => { if (!o) onClose(); }}
      title="مغادرة المنشأة؟"
      description={
        soleOwner
          ? "أنت المالك الوحيد. انقل الملكية أو عيّن مالكاً آخر أولاً."
          : `ستفقد الوصول إلى «${orgName}» فوراً، ولن تعود إليها إلا بإضافة جديدة.`
      }
      confirmLabel="مغادرة"
      pending={pending}
      error={error}
      confirmDisabled={soleOwner || me === null}
      returnFocusRef={returnFocusRef}
      onConfirm={() =>
        void run(orgId, async () => {
          if (me === null) return;
          await api.members.remove(orgId, me);
          forgetOrg(orgId);
          // `/` picks an organization from /v1/me: refetch it before leaving the page.
          await queryClient.invalidateQueries({ queryKey: ME_KEY });
          await navigate("/", { replace: true });
          queryClient.removeQueries({ queryKey: orgKey(orgId) });
        })
      }
    />
  );
}

function transferSummary(target: Member, choice: PreviousOwner): string {
  const name = target.user.name;
  if (target.role === "owner") return `سيبقى ${name} مالكاً، وسيصبح دورك: ${ROLE_LABEL[choice as Role]}.`;
  if (choice === "keep_owner") return `سيصبح ${name} مالكاً، وستبقى مالكاً.`;
  return `سيصبح ${name} مالكاً، وسيصبح دورك: ${ROLE_LABEL[choice]}.`;
}

const TRANSFER_CHOICES: { value: PreviousOwner; title: string; description: string }[] = [
  { value: "keep_owner", title: "أبقى مالكاً", description: "تصبحان مالكين معاً." },
  { value: "member", title: ROLE_LABEL.member, description: "تتنحى وتبقى عضواً." },
  { value: "viewer", title: ROLE_LABEL.viewer, description: "تتنحى وتبقى للاطلاع فقط." },
];

function TransferDialog({
  orgId,
  me,
  candidates,
  initial,
  hasMore,
  loadingMore,
  onLoadMore,
  returnFocusRef,
  onClose,
  onDone,
}: DialogBase & {
  me: string | null;
  candidates: Member[];
  initial: Member | null;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  onDone: (text: string) => void;
}) {
  const { queryClient, pending, error, run } = useAction();
  const [targetId, setTargetId] = useState<string>(initial?.user.id ?? "");
  const [choice, setChoice] = useState<PreviousOwner | null>(null);
  const target = candidates.find((m) => m.user.id === targetId) ?? null;
  const coOwner = target?.role === "owner";
  const effectiveChoice = coOwner && choice === "keep_owner" ? null : choice;
  const ready = target !== null && effectiveChoice !== null && me !== null && target.user.id !== me;
  return (
    <ConfirmDialog
      open
      onOpenChange={(o) => { if (!o) onClose(); }}
      title="نقل الملكية"
      description="اختر العضو الذي ستنقل إليه الملكية، ودورك بعد النقل."
      confirmLabel="تأكيد النقل"
      tone="primary"
      pending={pending}
      error={error}
      confirmDisabled={!ready}
      returnFocusRef={returnFocusRef}
      onConfirm={() => {
        if (!ready) return;
        void run(orgId, async () => {
          await api.members.transfer(orgId, { target_user_id: target.user.id, previous_owner: effectiveChoice });
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: orgKey(orgId) }),
            queryClient.invalidateQueries({ queryKey: ME_KEY }),
          ]);
          onDone("تم نقل الملكية.");
        });
      }}
    >
      <fieldset className="flex flex-col gap-4" disabled={pending}>
        <legend className="sr-only">تفاصيل النقل</legend>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="transfer-target" className="text-label font-semibold">
            العضو الذي ستنقل إليه الملكية
          </label>
          <select
            id="transfer-target"
            value={targetId}
            onChange={(e) => {
              setTargetId(e.target.value);
              const next = candidates.find((m) => m.user.id === e.target.value);
              if (next?.role === "owner" && choice === "keep_owner") setChoice(null);
            }}
            className="h-11 w-full rounded-control border border-outline bg-surface-lowest px-3 text-field hover:border-outline-strong focus:border-primary focus:outline-2 focus:outline-primary/25"
          >
            <option value="">اختر عضواً</option>
            {candidates.map((m) => (
              <option key={m.user.id} value={m.user.id}>
                {`${m.user.name} (${ROLE_LABEL[m.role]})`}
              </option>
            ))}
          </select>
          {hasMore && (
            <div>
              <Button variant="ghost" className="h-9" loading={loadingMore} onClick={onLoadMore}>
                عرض المزيد
              </Button>
            </div>
          )}
        </div>
        <div role="radiogroup" aria-labelledby="transfer-role" aria-describedby={coOwner ? "transfer-hint" : undefined} className="flex flex-col gap-2">
          <span id="transfer-role" className="text-label font-semibold">
            دورك بعد النقل
          </span>
          {TRANSFER_CHOICES.map((c) => (
            <RadioCard
              key={c.value}
              name="previous-owner"
              value={c.value}
              title={c.title}
              description={c.description}
              checked={effectiveChoice === c.value}
              disabled={c.value === "keep_owner" && coOwner}
              className={c.value === "keep_owner" && coOwner ? "cursor-not-allowed opacity-60" : undefined}
              onChange={() => { setChoice(c.value); }}
            />
          ))}
          {coOwner && (
            <p id="transfer-hint" className="text-body-sm text-on-surface-variant">
              {CO_OWNER_HINT}
            </p>
          )}
        </div>
        {target !== null && effectiveChoice !== null && (
          <p role="status" className="rounded-control bg-surface-low px-3.5 py-3 text-body">
            {transferSummary(target, effectiveChoice)}
          </p>
        )}
      </fieldset>
    </ConfirmDialog>
  );
}
