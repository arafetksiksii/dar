// Tunisian dinars carry 3 decimals (millimes), so prices always show all 3.
const tnd = new Intl.NumberFormat("fr-TN", {
  style: "currency",
  currency: "TND",
  minimumFractionDigits: 3,
  maximumFractionDigits: 3,
});

// Every date and time reads on the agency's clock, wherever the browser is. The shell sets the zone
// from the agency's settings before any screen renders; Tunis until then.
let zone = "Africa/Tunis";
const cache = new Map<string, Intl.DateTimeFormat>();

function formatter(name: string, options: Intl.DateTimeFormatOptions, locale = "fr-TN"): Intl.DateTimeFormat {
  const key = `${zone}:${name}`;
  let found = cache.get(key);
  if (!found) {
    found = new Intl.DateTimeFormat(locale, { ...options, timeZone: zone });
    cache.set(key, found);
  }
  return found;
}

export function setTimeZone(next: string) {
  zone = next;
}

export function timeZone(): string {
  return zone;
}

/** The API sends prices as decimal strings ("250000.500"). */
export function formatTnd(price: string | number): string {
  return tnd.format(Number(price));
}

export function formatDate(iso: string): string {
  return formatter("day", { dateStyle: "medium" }).format(new Date(iso));
}

/** "14:05" on the agency's clock. */
export function formatTime(iso: string): string {
  return formatter("time", { hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
}

export function formatDateTime(iso: string): string {
  return `${formatDate(iso)}, ${formatTime(iso)}`;
}

/** The agency's calendar day of a moment, as "2026-12-23": two moments share a day when their keys match. */
export function localDay(at: string | Date): string {
  return formatter("key", { year: "numeric", month: "2-digit", day: "2-digit" }, "en-CA").format(new Date(at));
}

// Calendar days ("2026-12-23") carry no clock: they are read at noon UTC so no zone moves them.
const onDay = (day: string) => new Date(`${day}T12:00:00Z`);

export function formatDay(day: string): string {
  return new Intl.DateTimeFormat("fr-TN", { dateStyle: "medium", timeZone: "UTC" }).format(onDay(day));
}

/** "lun. 28 déc." */
export function formatWeekday(day: string): string {
  return new Intl.DateTimeFormat("fr-TN", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" }).format(
    onDay(day),
  );
}

/** "2026-12" as "décembre 2026". */
export function formatMonth(month: string): string {
  return new Intl.DateTimeFormat("fr-TN", { month: "long", year: "numeric", timeZone: "UTC" }).format(onDay(`${month}-15`));
}

/** Minutes since midnight of a moment on the agency's clock. */
export function minutesOfDay(at: string | Date): number {
  const [hour, minute] = formatter("hm", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }, "en-GB")
    .format(new Date(at))
    .split(":")
    .map(Number);
  return hour * 60 + minute;
}

/** A calendar day moved by `days`. */
export function addDays(day: string, days: number): string {
  const date = onDay(day);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/** The Monday of the week a calendar day falls in. */
export function mondayOf(day: string): string {
  return addDays(day, -((onDay(day).getUTCDay() + 6) % 7));
}

/** The ISO moment of a wall-clock day and time ("2026-12-23", "14:30") in a time zone. */
export function zonedIso(day: string, hm: string, inZone = zone): string {
  const wall = Date.parse(`${day}T${hm}:00Z`);
  const read = new Intl.DateTimeFormat("en-CA", {
    timeZone: inZone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
  // The zone's offset at a moment: read the moment on the zone's clock and compare.
  const offsetAt = (utc: number) => {
    const parts = Object.fromEntries(read.formatToParts(new Date(utc)).map((p) => [p.type, p.value]));
    return Date.parse(`${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}:00Z`) - utc;
  };
  // A second pass settles a first guess that landed on the far side of a clock change.
  let utc = wall - offsetAt(wall);
  utc = wall - offsetAt(utc);
  return new Date(utc).toISOString();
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
