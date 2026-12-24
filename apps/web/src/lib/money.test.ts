import { describe, expect, it } from "vitest";
import { barHeight, chartScale, dueState, needsPayerId, scheduleTotals } from "./money";

describe("needsPayerId", () => {
  it("asks for the payer's ID only for cash above 5,000 TND", () => {
    expect(needsPayerId("cash", "5000.001")).toBe(true);
    expect(needsPayerId("cash", "5000.000")).toBe(false);
    expect(needsPayerId("transfer", "9000.000")).toBe(false);
    expect(needsPayerId("cash", null)).toBe(false);
  });
});

describe("dueState", () => {
  it.each([
    [{ paid: "800.000", outstanding: "0.000", overdue: false }, "paid"],
    [{ paid: "0.000", outstanding: "800.000", overdue: true }, "overdue"],
    [{ paid: "300.000", outstanding: "500.000", overdue: true }, "overdue"],
    [{ paid: "300.000", outstanding: "500.000", overdue: false }, "part_paid"],
    [{ paid: "0.000", outstanding: "800.000", overdue: false }, "due"],
  ] as const)("reads %o as %s", (due, state) => {
    expect(dueState(due)).toBe(state);
  });
});

describe("scheduleTotals", () => {
  it("sums to the millime and counts only late lines as overdue", () => {
    const totals = scheduleTotals([
      { amount: "0.100", paid: "0.100", outstanding: "0.000", overdue: false },
      { amount: "0.200", paid: "0.000", outstanding: "0.200", overdue: true },
      { amount: "900.000", paid: "0.000", outstanding: "900.000", overdue: false },
    ]);
    expect(totals).toEqual({ amount: 900.3, paid: 0.1, outstanding: 900.2, overdue: 0.2 });
  });
});

describe("chartScale", () => {
  it("rounds the top up to a readable step", () => {
    expect(chartScale([4742, 1200])).toEqual({ top: 6000, ticks: [0, 2000, 4000, 6000] });
    expect(chartScale([90])).toEqual({ top: 100, ticks: [0, 25, 50, 75, 100] });
  });

  it("still draws an axis for an empty year", () => {
    expect(chartScale([0, 0])).toEqual({ top: 1, ticks: [0, 1] });
  });

  it("scales bars against the top", () => {
    expect(barHeight(2500, 5000, 200)).toBe(100);
    expect(barHeight(-10, 5000, 200)).toBe(0);
  });
});
