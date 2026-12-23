export function ResendCode({ sending, onResend }: { sending: boolean; onResend: () => void }) {
  return (
    <p className="text-center text-body-sm text-on-surface-variant">
      لم يصلك الكود؟ راجع مجلد الرسائل غير المرغوبة، أو{" "}
      <button
        type="button"
        onClick={onResend}
        disabled={sending}
        className="rounded-sm font-semibold text-primary underline-offset-4 hover:underline disabled:opacity-60"
      >
        أرسل كوداً جديداً
      </button>
    </p>
  );
}
