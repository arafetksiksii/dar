import type { Due, PaymentMethod } from "./api";

// 2026 Finance Law: cash above 5,000 TND must be declared with the payer's name and ID number.
// The API enforces it; the form asks up front so nobody types a payment twice.
export const CASH_LIMIT = 5000;

export function needsPayerId(method: PaymentMethod, amount: string | null): boolean {
  return method === "cash" && amount !== null && Number(amount) > CASH_LIMIT;
}

export type DueState = "paid" | "part_paid" | "overdue" | "due";

/** How a rent line reads: settled, partly paid, late (the API decides lateness on the agency's day), or not yet due. */
export function dueState(due: Pick<Due, "paid" | "outstanding" | "overdue">): DueState {
  if (Number(due.outstanding) <= 0) return "paid";
  if (due.overdue) return "overdue";
  return Number(due.paid) > 0 ? "part_paid" : "due";
}

/** Totals over a schedule, in millimes so the sums stay exact. */
export function scheduleTotals(dues: Pick<Due, "amount" | "paid" | "outstanding" | "overdue">[]) {
  const millimes = (value: string) => Math.round(Number(value) * 1000);
  let amount = 0;
  let paid = 0;
  let overdue = 0;
  for (const due of dues) {
    amount += millimes(due.amount);
    paid += millimes(due.paid);
    if (due.overdue) overdue += millimes(due.outstanding);
  }
  return { amount: amount / 1000, paid: paid / 1000, outstanding: (amount - paid) / 1000, overdue: overdue / 1000 };
}

/**
 * The y axis for a bar chart: a round top just above the largest value and the ticks under it,
 * so bars scale to the axis and the labels read 0, 2 500, 5 000 rather than 0, 2 371, 4 742.
 */
export function chartScale(values: number[], tickCount = 4): { top: number; ticks: number[] } {
  const max = Math.max(0, ...values);
  if (max === 0) return { top: 1, ticks: [0, 1] };
  const rough = max / tickCount;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const step = ([1, 2, 2.5, 5, 10].find((m) => m * magnitude >= rough) ?? 10) * magnitude;
  const top = Math.ceil(max / step) * step;
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
  return { top, ticks };
}

/** A bar's height in pixels against the chart's top. */
export function barHeight(value: number, top: number, height: number): number {
  return top > 0 ? Math.max(0, (value / top) * height) : 0;
}
