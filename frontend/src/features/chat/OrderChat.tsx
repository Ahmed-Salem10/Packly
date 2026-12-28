import * as Dialog from "@radix-ui/react-dialog";
import type { ReactNode, SyntheticEvent } from "react";
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import type { Order } from "../../api/http";
import { api } from "../../api/http";
import { FileCard } from "../../components/FileCard";
import { BackIcon, ChatIcon, ClipIcon, CloseIcon, SendIcon } from "../../components/icons";
import { OrgLogo } from "../../components/OrgLogo";
import { Button, cx, Notice, Skeleton } from "../../components/ui";
import { messageFor } from "../../lib/messages";
import { acceptFor, DOCUMENT_TYPES, precheck } from "../files/upload";
import { MessageList } from "./MessageList";
import { useMarkSeen, useOrderMessages, useUnreadMessages } from "./messages";

const WIDE = "(min-width: 80rem)";
const MAX = 2000;
const subscribe = (changed: () => void) => {
  if (typeof window.matchMedia !== "function") return () => undefined;
  const media = window.matchMedia(WIDE);
  media.addEventListener("change", changed);
  return () => {
    media.removeEventListener("change", changed);
  };
};
/** Room for the conversation beside the order (the page and the menu). */
export const useWide = () =>
  useSyncExternalStore(subscribe, () => typeof window.matchMedia === "function" && window.matchMedia(WIDE).matches);

/** Beside the order on a wide screen; behind a button, full screen, elsewhere. */
export function OrderChatPanel({ orgId, order }: { orgId: string; order: Order }) {
  return (
    <section
      aria-label="المحادثة"
      className="sticky top-[calc(var(--spacing-header)+1rem)] flex h-[min(46rem,calc(100dvh-var(--spacing-header)-2rem))] flex-col overflow-hidden rounded-card border border-outline-variant bg-surface-lowest shadow-[var(--shadow-card)]"
    >
      <Chat orgId={orgId} order={order} />
    </section>
  );
}

export function OrderChatButton({ orgId, order }: { orgId: string; order: Order }) {
  const [open, setOpen] = useState(false);
  const unread = useUnreadMessages(orgId).data?.orders.find((o) => o.order_id === order.id)?.count ?? 0;
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <Button className="w-full sm:w-fit">
          <ChatIcon size={20} />
          {order.role === "buyer" ? "المحادثة مع المصنع" : "المحادثة مع المشتري"}
          {unread > 0 && (
            <span className="rounded-full bg-on-primary px-2 text-label-sm text-primary tabular-nums">
              {unread}
              <span className="sr-only"> رسالة جديدة</span>
            </span>
          )}
        </Button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-scrim/50" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed inset-0 z-50 flex h-dvh flex-col bg-surface-lowest pb-[env(safe-area-inset-bottom)] sm:inset-x-auto sm:end-0 sm:w-[28rem]"
        >
          <Dialog.Title className="sr-only">المحادثة</Dialog.Title>
          <Chat
            orgId={orgId}
            order={order}
            close={
              <Dialog.Close className="grid size-11 place-items-center rounded-control hover:bg-surface-low" aria-label="رجوع لأمر الشراء">
                <BackIcon size={22} />
              </Dialog.Close>
            }
          />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Chat({ orgId, order, close }: { orgId: string; order: Order; close?: ReactNode }) {
  const { messages, older, send } = useOrderMessages(orgId, order.id);
  const buyer = order.role === "buyer";
  const page = messages.data;
  const last = page?.items.at(-1)?.seq;
  useMarkSeen(orgId, order.id, last);

  // Stays at the newest message, unless the reader went up to older ones.
  const box = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const first = page?.items[0]?.seq;
  const before = useRef<{ first: number | undefined; height: number }>({ first: undefined, height: 0 });
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    if (before.current.first !== undefined && first !== undefined && first < before.current.first) {
      el.scrollTop += el.scrollHeight - before.current.height; // older ones were added above
    } else if (atEnd.current) {
      el.scrollTop = el.scrollHeight;
    }
    before.current = { first, height: el.scrollHeight };
  }, [first, last]);
  // A picture that loads makes the list longer.
  useEffect(() => {
    const list = box.current?.firstElementChild;
    if (!list || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      if (atEnd.current && box.current) box.current.scrollTop = box.current.scrollHeight;
    });
    observer.observe(list);
    return () => {
      observer.disconnect();
    };
  }, []);

  return (
    <>
      <header className="flex items-center gap-3 border-b border-outline-variant px-4 py-3">
        {close}
        <OrgLogo
          orgId={order.factory_org_id ?? ""}
          fileId={order.factory_logo_file_id}
          type={buyer ? "factory" : "buyer"}
          viewerOrgId={orgId}
          className="size-10 rounded-control"
        />
        <div className="flex min-w-0 flex-col">
          <span className="truncate font-semibold">{buyer ? order.factory_name : order.buyer_name}</span>
          <span className="text-body-sm text-on-surface-variant">أمر شراء رقم {order.number}</span>
        </div>
      </header>
      <div
        ref={box}
        // Focusable, so the keyboard can scroll it.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        role="region"
        aria-label="سجل المحادثة"
        onScroll={(e) => {
          const el = e.currentTarget;
          atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
        }}
        className="min-h-0 flex-1 overflow-y-auto bg-surface px-4 py-4"
      >
        <div className="flex flex-col gap-3">
          {page?.has_older && (
            <Button variant="ghost" className="self-center" loading={older.isPending} onClick={() => { older.mutate(); }}>
              الرسائل الأقدم
            </Button>
          )}
          {older.isError && <Notice tone="error">{messageFor(older.error)}</Notice>}
          {messages.isPending ? (
            <div role="status" aria-label="جارٍ تحميل المحادثة" className="flex flex-col gap-3">
              <Skeleton className="h-12 w-2/3" />
              <Skeleton className="h-12 w-1/2 self-end" />
            </div>
          ) : messages.isError && !page ? (
            <Notice
              tone="error"
              action={<Button variant="secondary" className="h-9" onClick={() => void messages.refetch()}>إعادة المحاولة</Button>}
            >
              {messageFor(messages.error)}
            </Notice>
          ) : page?.items.length === 0 ? (
            <p className="py-10 text-center text-body text-on-surface-variant">
              {page.can_send
                ? `اكتب أول رسالة ${buyer ? "للمصنع" : "للمشتري"}: عينة، ميعاد، أو أي سؤال عن أمر الشراء ده.`
                : "مفيش رسائل على أمر الشراء ده."}
            </p>
          ) : (
            page && (
              <MessageList
                items={page.items}
                mine={order.role}
                names={{ buyer: order.buyer_name, factory: order.factory_name }}
                readByOther={page.read_by_other}
                load={(id) => api.orders.messageFile(orgId, order.id, id)}
              />
            )
          )}
        </div>
      </div>
      <p className="bg-surface-low px-4 py-2.5 text-body-sm text-on-surface-variant">
        المحادثة ظاهرة لفريقك وفريق {buyer ? "المصنع" : "المشتري"}، وإدارة Packly ممكن تراجعها لو حصلت مشكلة. السعر والكمية
        المتفق عليهم في أمر الشراء مش بيتغيروا من هنا.
      </p>
      {page?.can_send ? (
        <Composer
          pending={send.isPending}
          error={send.error}
          onSend={(body, file, done) => {
            atEnd.current = true;
            send.mutate({ body, file }, { onSuccess: done });
          }}
        />
      ) : (
        page && (
          <p className="border-t border-outline-variant px-4 py-3 text-body text-on-surface-variant">
            {page.state === "closed" ? "أمر الشراء انتهى، فالمحادثة للقراءة بس." : "صلاحيتك مشاهدة بس، فتقدر تقرأ من غير ما تكتب."}
          </p>
        )
      )}
    </>
  );
}

function Composer({
  pending,
  error,
  onSend,
}: {
  pending: boolean;
  error: Error | null;
  onSend: (body: string, file: File | null, done: () => void) => void;
}) {
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const ready = (text.trim() !== "" || file !== null) && !pending;
  // Grows with the text, up to its own limit.
  useLayoutEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${String(el.scrollHeight + 2)}px`;
  }, [text]);
  const submit = (e?: SyntheticEvent) => {
    e?.preventDefault();
    if (!ready) return;
    onSend(text.trim(), file, () => {
      setText("");
      setFile(null);
      area.current?.focus();
    });
  };
  const square = "grid size-11 shrink-0 place-items-center rounded-control transition-colors duration-[var(--duration-state)]";
  return (
    <form onSubmit={submit} className="flex flex-col gap-2 border-t border-outline-variant p-3" aria-label="رسالة جديدة">
      {(refused ?? error) && <Notice tone="error">{refused ?? messageFor(error)}</Notice>}
      {file && (
        <FileCard filename={file.name} size={file.size}>
          <button
            type="button"
            aria-label={`إزالة ${file.name}`}
            disabled={pending}
            onClick={() => { setFile(null); }}
            className="grid size-9 place-items-center rounded-control hover:bg-surface-lowest"
          >
            <CloseIcon size={18} />
          </button>
        </FileCard>
      )}
      <div className="flex items-end gap-2">
        <input
          ref={picker}
          type="file"
          accept={acceptFor(DOCUMENT_TYPES)}
          className="sr-only"
          tabIndex={-1}
          aria-label="ملف للرسالة"
          onChange={(e) => {
            const chosen = e.target.files?.[0];
            e.target.value = "";
            if (!chosen) return;
            const problem = precheck(chosen, DOCUMENT_TYPES);
            setRefused(problem);
            if (!problem) setFile(chosen);
          }}
        />
        <button
          type="button"
          aria-label="إرفاق صورة أو ملف"
          title="صورة أو PDF، لحد 10 ميجابايت"
          disabled={pending}
          onClick={() => picker.current?.click()}
          className={cx(square, "border border-outline hover:bg-surface-low")}
        >
          <ClipIcon size={20} />
        </button>
        <textarea
          ref={area}
          rows={1}
          dir="auto"
          maxLength={MAX}
          aria-label="رسالتك"
          placeholder="اكتب رسالتك"
          value={text}
          onChange={(e) => { setText(e.target.value); }}
          onKeyDown={(e) => {
            // A keyboard sends with Enter; a phone's Enter is a new line.
            const typed = typeof window.matchMedia === "function" && window.matchMedia("(pointer: fine)").matches;
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && typed) submit(e);
          }}
          className="max-h-32 min-h-11 min-w-0 flex-1 resize-none rounded-control border border-outline bg-surface-lowest px-3 py-2.5 text-body"
        />
        <button
          type="submit"
          aria-label="إرسال"
          aria-busy={pending}
          disabled={!ready}
          className={cx(square, "bg-primary text-on-primary hover:bg-primary-hover disabled:opacity-50")}
        >
          <SendIcon size={20} className="rtl:-scale-x-100" />
        </button>
      </div>
    </form>
  );
}
