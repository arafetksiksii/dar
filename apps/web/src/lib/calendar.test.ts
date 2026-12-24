import { describe, expect, it } from "vitest";
import { layoutDay, visibleHours } from "./calendar";

const lanes = (spans: [string, number, number][]) =>
  Object.fromEntries(layoutDay(spans.map(([id, start, end]) => ({ id, start, end }))).map((p) => [p.id, [p.lane, p.lanes]]));

describe("layoutDay", () => {
  it("keeps a lone viewing full width", () => {
    expect(lanes([["a", 600, 645]])).toEqual({ a: [0, 1] });
  });

  it("puts overlapping viewings side by side", () => {
    expect(lanes([["a", 600, 660], ["b", 630, 690]])).toEqual({ a: [0, 2], b: [1, 2] });
  });

  it("leaves back-to-back viewings full width, as the API's half-open spans do", () => {
    expect(lanes([["a", 600, 645], ["b", 645, 690]])).toEqual({ a: [0, 1], b: [0, 1] });
  });

  it("reuses a freed lane and shares the run's width", () => {
    // a overlaps b and c; b ends before c starts, so c takes b's lane.
    expect(lanes([["a", 540, 720], ["b", 540, 600], ["c", 630, 690]])).toEqual({ a: [0, 2], b: [1, 2], c: [1, 2] });
  });

  it("starts a new run after a gap", () => {
    expect(lanes([["a", 540, 600], ["b", 560, 620], ["c", 700, 760]])).toEqual({ a: [0, 2], b: [1, 2], c: [0, 1] });
  });
});

describe("visibleHours", () => {
  it("stretches the working day to an evening viewing", () => {
    expect(visibleHours([{ id: "a", start: 19 * 60 + 30, end: 20 * 60 + 15 }])).toEqual({ start: 480, end: 21 * 60 });
  });
});
