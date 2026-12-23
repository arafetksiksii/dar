import { describe, expect, it } from "vitest";
import { formatTnd, toPrice } from "./format";

// fr-TN groups with narrow no-break spaces; compare on plain spaces.
const plain = (text: string) => text.replace(/[\u00a0\u202f]/g, " ");

describe("formatTnd", () => {
  it("always shows the 3 millime decimals", () => {
    expect(plain(formatTnd("250000.5"))).toMatch(/^250 000,500 (DT|TND)$/);
    expect(plain(formatTnd(1200))).toMatch(/1 200,000/);
  });
});

describe("toPrice", () => {
  it.each([
    ["250000", "250000.000"],
    ["250 000,5", "250000.500"],
    ["1.200,750", "1200.750"],
    ["1,200.75", "1200.750"],
    ["1200.75", "1200.750"],
    ["0,001", "0.001"],
  ])("reads %s as %s", (input, expected) => {
    expect(toPrice(input)).toBe(expected);
  });

  it.each(["", "abc", "0", "12.3456", "-5", "1e5", "123456789012"])("refuses %s", (input) => {
    expect(toPrice(input)).toBeNull();
  });
});
