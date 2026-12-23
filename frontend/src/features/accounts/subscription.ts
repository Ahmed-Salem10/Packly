import type { FactorySubscription, SubscriptionPeriod } from "../../api/http";
import type { BadgeTone } from "../../components/ui";

/** The offered periods and their list prices, in Egyptian pounds. */
export const PLANS: readonly { period: SubscriptionPeriod; label: string; price: number }[] = [
  { period: "month", label: "شهر", price: 750 },
  { period: "quarter", label: "3 شهور", price: 2000 },
  { period: "year", label: "سنة", price: 7500 },
];

export function periodLabel(period: SubscriptionPeriod): string {
  return PLANS.find((p) => p.period === period)?.label ?? period;
}

const DAY = new Intl.DateTimeFormat("ar-EG-u-nu-latn", { dateStyle: "long", timeZone: "Africa/Cairo" });

export function formatDay(iso: string): string {
  return DAY.format(new Date(iso));
}

export function money(amount: number): string {
  return amount === 0 ? "مجانًا" : `${amount.toLocaleString("en-US")} جنيه`;
}

export const STATE: Record<FactorySubscription["state"], { text: string; tone: BadgeTone }> = {
  none: { text: "بدون اشتراك", tone: "neutral" },
  active: { text: "ساري", tone: "success" },
  ending: { text: "قرب ينتهي", tone: "warning" },
  ended: { text: "انتهى", tone: "error" },
};
