// Tunisian dinars carry 3 decimals (millimes), so prices always show all 3.
const tnd = new Intl.NumberFormat("fr-TN", {
  style: "currency",
  currency: "TND",
  minimumFractionDigits: 3,
  maximumFractionDigits: 3,
});

const day = new Intl.DateTimeFormat("fr-TN", { dateStyle: "medium" });

/** The API sends prices as decimal strings ("250000.500"). */
export function formatTnd(price: string | number): string {
  return tnd.format(Number(price));
}

export function formatDate(iso: string): string {
  return day.format(new Date(iso));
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
