import { describe, expect, it } from "vitest";
import { addDays, formatTnd, mondayOf, toPrice, zonedIso } from "./format";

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

describe("zonedIso", () => {
  it("reads a wall-clock time on the agency's clock", () => {
    expect(zonedIso("2026-12-23", "14:30", "Africa/Tunis")).toBe("2026-12-23T13:30:00.000Z");
  });

  it("follows a zone's summer time", () => {
    expect(zonedIso("2026-07-01", "09:00", "Europe/Paris")).toBe("2026-07-01T07:00:00.000Z");
    expect(zonedIso("2026-01-01", "09:00", "Europe/Paris")).toBe("2026-01-01T08:00:00.000Z");
  });
});

describe("calendar days", () => {
  it("finds the Monday and moves across months", () => {
    expect(mondayOf("2026-12-27")).toBe("2026-12-21");
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
  });
});
