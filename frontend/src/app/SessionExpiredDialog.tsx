import * as Dialog from "@radix-ui/react-dialog";
import { useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router";
import { useAuth } from "../auth/AuthProvider";
import { SignInFlow } from "../auth/SignInFlow";
import { api } from "../api/http";
import { Notice } from "../components/ui";
import { SIGNED_OUT_MESSAGE } from "../lib/messages";
import { dropAllDrafts } from "../features/designs/recovery";

/**
 * Shown over the current page when the session ended without this tab
 * asking (design 8.3): the page keeps its state while the user signs in
 * again. If a different account signs in, the app restarts at home so no
 * view of the previous account survives.
 */
export function SessionExpiredDialog({ previousUserId }: { previousUserId: string }) {
  const { expired, signedIn } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  return (
    <Dialog.Root open={expired}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-scrim/50" />
        <Dialog.Content
          onEscapeKeyDown={(e) => { e.preventDefault(); }}
          onPointerDownOutside={(e) => { e.preventDefault(); }}
          className="fixed inset-x-0 top-1/2 z-50 mx-auto flex max-h-[90dvh] w-[calc(100%-2rem)] max-w-[26rem] -translate-y-1/2 flex-col gap-4 overflow-y-auto rounded-card border border-outline-variant bg-surface-lowest p-6 shadow-[var(--shadow-raised)]"
        >
          <Dialog.Title className="sr-only">انتهت الجلسة</Dialog.Title>
          <Dialog.Description asChild>
            <div>
              <Notice tone="warning">{SIGNED_OUT_MESSAGE}</Notice>
            </div>
          </Dialog.Description>
          <SignInFlow
            next={location.pathname + location.search}
            onDone={() => {
              void (async () => {
                let switched = true;
                try {
                  switched = (await api.me()).user.id !== previousUserId;
                } catch {
                  /* unknown account: treat as a switch */
                }
                if (switched) {
                  queryClient.clear();
                  dropAllDrafts();
                  void navigate("/", { replace: true });
                }
                signedIn();
              })();
            }}
          />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
