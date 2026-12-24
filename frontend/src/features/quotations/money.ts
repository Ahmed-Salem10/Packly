/**
 * Money display (Step 5.2, F-08): amounts are decimal strings from the
 * server and are never added up here except for labelled previews. Totals
 * shown as final always come from the server (PD5-25).
 */
const AMOUNT = new Intl.NumberFormat("ar-EG-u-nu-latn", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const PRICE = new Intl.NumberFormat("ar-EG-u-nu-latn", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

/** Two decimals, e.g. a total, a charge or a line total. */
export function formatMoney(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  return `${AMOUNT.format(Number(value))} ج.م`;
}

/** Up to four decimals: unit prices. */
export function formatUnitPrice(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  return `${PRICE.format(Number(value))} ج.م`;
}

/**
 * A labelled preview only (the server computes the stored totals): the line
 * total in hundredths, rounded half up, from decimal strings without
 * floating-point drift. Returns null for incomplete input.
 */
export function previewLineTotal(quantity: string, unitPrice: string): string | null {
  const q = toScaled(quantity, 3);
  const p = toScaled(unitPrice, 4);
  if (q === null || p === null) return null;
  // q × 10^3 · p × 10^4 = amount × 10^7; to hundredths: divide by 10^5, half up.
  const raw = q * p;
  const cents = (raw + 50_000n) / 100_000n;
  return fromCents(cents);
}

/** Sum of two-decimal strings (a preview), or null if any is invalid. */
export function previewSum(values: string[]): string | null {
  let total = 0n;
  for (const v of values) {
    const c = toScaled(v, 2);
    if (c === null) return null;
    total += c;
  }
  return fromCents(total);
}

function toScaled(value: string, places: number): bigint | null {
  const m = /^(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!m) return null;
  const frac = m[2] ?? "";
  if (frac.length > places) return null;
  return BigInt(m[1] ?? "0") * 10n ** BigInt(places) + BigInt(frac.padEnd(places, "0") || "0");
}

function fromCents(cents: bigint): string {
  const whole = cents / 100n;
  const rest = (cents % 100n).toString().padStart(2, "0");
  return `${whole.toString()}.${rest}`;
}
