import { Outlet } from "react-router";
import { WHATSAPP_URL } from "../lib/contact";
import { usePageTracking } from "../lib/usePageTracking";

/**
 * Help on WhatsApp, in the bottom corner: an icon on phones, with its label on
 * wider screens. Below every dialog and menu (z-20). Inside the app it would
 * cover fields and tables, so the menu carries it there (`HelpLink`).
 */
export function HelpButton() {
  return (
    <a
      href={WHATSAPP_URL}
      target="_blank"
      rel="noopener noreferrer"
      aria-label="محتاج مساعدة؟ كلّمنا على واتساب"
      data-help=""
      className="fixed bottom-4 end-4 z-20 inline-flex h-12 min-w-12 items-center justify-center gap-2 rounded-full bg-success text-label font-bold text-on-success shadow-[var(--shadow-raised)] transition-[filter] duration-200 hover:brightness-90 sm:px-4.5 print:hidden"
    >
      <WhatsAppIcon />
      <span className="hidden sm:inline">محتاج مساعدة؟</span>
    </a>
  );
}

/** The same help, as the last entry of the app's menu. */
export function HelpLink() {
  return (
    <a
      href={WHATSAPP_URL}
      target="_blank"
      rel="noopener noreferrer"
      aria-label="محتاج مساعدة؟ كلّمنا على واتساب"
      className="mt-auto flex items-center gap-3 rounded-control border border-outline-variant bg-surface-low px-3 py-2.5 hover:border-success"
    >
      <span className="text-success">
        <WhatsAppIcon />
      </span>
      <span className="flex min-w-0 flex-col">
        <span className="text-label font-semibold">محتاج مساعدة؟</span>
        <span className="text-body-sm text-on-surface-variant">كلّمنا على واتساب</span>
      </span>
    </a>
  );
}

function WhatsAppIcon() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" focusable="false">
      <path d="M17.47 14.38c-.3-.15-1.76-.87-2.03-.97-.27-.1-.47-.15-.67.15-.2.3-.77.97-.94 1.16-.17.2-.35.22-.64.08-.3-.15-1.26-.47-2.39-1.48-.88-.79-1.48-1.76-1.65-2.06-.17-.3-.02-.46.13-.6.13-.14.3-.35.45-.53.15-.17.2-.3.3-.5.1-.2.05-.37-.02-.52-.08-.15-.67-1.61-.92-2.2-.24-.58-.49-.5-.67-.51l-.57-.01c-.2 0-.52.07-.79.37-.27.3-1.04 1.02-1.04 2.48s1.07 2.88 1.21 3.07c.15.2 2.1 3.2 5.08 4.49.71.3 1.26.49 1.69.63.71.22 1.36.19 1.87.12.57-.09 1.76-.72 2.01-1.42.25-.69.25-1.29.17-1.41-.07-.13-.27-.2-.57-.35zM12.05 21.8h-.01a9.8 9.8 0 0 1-5-1.37l-.36-.21-3.71.97.99-3.62-.23-.37a9.8 9.8 0 0 1-1.5-5.23c0-5.42 4.41-9.83 9.83-9.83 2.63 0 5.09 1.02 6.95 2.88a9.77 9.77 0 0 1 2.88 6.95c0 5.42-4.41 9.83-9.84 9.83zm8.37-18.2A11.75 11.75 0 0 0 12.05.14C5.53.14.23 5.44.23 11.96c0 2.08.55 4.12 1.58 5.91L.13 24l6.27-1.64a11.8 11.8 0 0 0 5.65 1.44c6.52 0 11.82-5.3 11.82-11.82 0-3.16-1.23-6.13-3.45-8.38z" />
    </svg>
  );
}

/** The root of every route: the page, and the help button over it. */
export function WithHelp() {
  usePageTracking();
  return (
    <>
      <Outlet />
      <HelpButton />
    </>
  );
}
