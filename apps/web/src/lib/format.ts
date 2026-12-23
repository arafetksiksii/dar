// Tunisian dinars carry 3 decimals (millimes), so prices always show all 3.
const tnd = new Intl.NumberFormat("fr-TN", {
  style: "currency",
  currency: "TND",
  minimumFractionDigits: 3,
  maximumFractionDigits: 3,
});

// Agencies work in Tunisia, so every date and time reads on Tunis's clock, wherever the browser is.
export const TIME_ZONE = "Africa/Tunis";
const day = new Intl.DateTimeFormat("fr-TN", { dateStyle: "medium", timeZone: TIME_ZONE });
const time = new Intl.DateTimeFormat("fr-TN", { hour: "2-digit", minute: "2-digit", timeZone: TIME_ZONE });
const dayKey = new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "2-digit", day: "2-digit", timeZone: TIME_ZONE });

/** The API sends prices as decimal strings ("250000.500"). */
export function formatTnd(price: string | number): string {
  return tnd.format(Number(price));
}

export function formatDate(iso: string): string {
  return day.format(new Date(iso));
}

/** "14:05" on Tunis's clock. */
export function formatTime(iso: string): string {
  return time.format(new Date(iso));
}

export function formatDateTime(iso: string): string {
  return `${formatDate(iso)}, ${formatTime(iso)}`;
}

/** The Tunis calendar day of a moment, as "2026-12-23": two moments share a day when their keys match. */
export function tunisDay(at: string | Date): string {
  return dayKey.format(new Date(at));
}

/**
 * What someone typed in a price field ("250 000,5", "1.200,750" or "1200.75") as the decimal
 * string the API takes ("1200.750"), or null when it is not a positive price with at most 3 decimals.
 */
export function toPrice(input: string): string | null {
  let text = input.replace(/[\s\u00a0\u202f]/g, "");
  const lastComma = text.lastIndexOf(",");
  const lastDot = text.lastIndexOf(".");
  // Whichever separator comes last is the decimal one; the other only groups thousands.
  if (lastComma > lastDot) text = text.replace(/\./g, "").replace(",", ".");
  else if (lastComma !== -1) text = text.replace(/,/g, "");
  const match = /^(\d{1,11})(?:\.(\d{1,3}))?$/.exec(text);
  if (!match) return null;
  const [, whole, decimals = ""] = match;
  const price = `${BigInt(whole)}.${decimals.padEnd(3, "0")}`;
  return Number(price) > 0 ? price : null;
}
