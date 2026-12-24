import type { Week, Weekday } from "./api";

export const WEEKDAYS: Weekday[] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
export const WEEKDAY_NAMES: Record<Weekday, string> = {
  mon: "Monday",
  tue: "Tuesday",
  wed: "Wednesday",
  thu: "Thursday",
  fri: "Friday",
  sat: "Saturday",
  sun: "Sunday",
};

/** A day's windows as one line: "09:00-13:00, 14:00-18:00"; empty for a day off. */
export function windowsText(windows: [string, string][] | undefined): string {
  return (windows ?? []).map(([start, end]) => `${start.slice(0, 5)}-${end.slice(0, 5)}`).join(", ");
}

/** The line back as windows, or an error naming what could not be read. */
export function readWindows(text: string): { windows: [string, string][] } | { error: string } {
  const windows: [string, string][] = [];
  for (const part of text.split(",").map((p) => p.trim()).filter(Boolean)) {
    const match = /^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$/.exec(part);
    if (!match) return { error: `"${part}" is not a window like 09:00-13:00.` };
    const [, h1, m1, h2, m2] = match;
    const start = `${h1.padStart(2, "0")}:${m1}`;
    const end = `${h2.padStart(2, "0")}:${m2}`;
    if (Number(h1) > 23 || Number(h2) > 23 || Number(m1) > 59 || Number(m2) > 59)
      return { error: `"${part}" is not a time of day.` };
    if (start >= end) return { error: `"${part}" must start before it ends.` };
    windows.push([start, end]);
  }
  return { windows };
}

/** Minutes since midnight of "09:30". */
export const toMinutes = (hm: string) => Number(hm.slice(0, 2)) * 60 + Number(hm.slice(3, 5));

/** The earliest start and latest end of a week, for the calendar's visible hours. */
export function weekBounds(week: Week | undefined): { start: number; end: number } | null {
  const all = Object.values(week ?? {}).flat();
  if (all.length === 0) return null;
  return { start: Math.min(...all.map(([s]) => toMinutes(s))), end: Math.max(...all.map(([, e]) => toMinutes(e))) };
}
