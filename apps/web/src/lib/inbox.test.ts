import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "./api";
import { groupByDay, previewText, SendKey, statusTick } from "./inbox";

const at = (iso: string) => ({ sent_at: iso, created_at: iso });

describe("groupByDay", () => {
  // 23 December 2026, 10:00 in Tunis (UTC+1).
  const now = new Date("2026-12-23T09:00:00Z");

  it("splits on Tunis midnight, not UTC midnight", () => {
    // 23:30 UTC on the 21st is already 00:30 on the 22nd in Tunis.
    const groups = groupByDay([at("2026-12-21T22:30:00Z"), at("2026-12-21T23:30:00Z"), at("2026-12-22T08:00:00Z")], now);
    expect(groups.map((g) => [g.day, g.messages.length])).toEqual([
      ["2026-12-21", 1],
      ["2026-12-22", 2],
    ]);
  });

  it("names today and yesterday, and dates the rest", () => {
    const groups = groupByDay([at("2026-12-20T10:00:00Z"), at("2026-12-22T10:00:00Z"), at("2026-12-23T08:00:00Z")], now);
    expect(groups.map((g) => g.label)).toEqual([expect.stringMatching(/20/), "Yesterday", "Today"]);
  });

  it("falls back to when Dar stored a message not yet sent", () => {
    const groups = groupByDay([{ sent_at: null, created_at: "2026-12-23T08:00:00Z" }], now);
    expect(groups[0].label).toBe("Today");
  });
});

describe("statusTick", () => {
  it.each([
    ["sent", 1, "muted"],
    ["delivered", 2, "muted"],
    ["read", 2, "read"],
    ["failed", 0, "failed"],
    ["queued", 0, "muted"],
  ] as const)("shows %s as %i ticks (%s)", (status, ticks, tone) => {
    expect(statusTick(status)).toMatchObject({ ticks, tone });
  });

  it("shows nothing on a message the customer sent", () => expect(statusTick("received")).toBeNull());
});

describe("previewText", () => {
  it("names an attachment and keeps its caption", () => {
    expect(previewText({ kind: "image", body: "Salon" })).toBe("Photo: Salon");
    expect(previewText({ kind: "audio", body: null })).toBe("Voice note");
    expect(previewText({ kind: "text", body: "Aslema" })).toBe("Aslema");
  });
});

describe("SendKey", () => {
  afterEach(() => vi.restoreAllMocks());

  it("gives each send a fresh key", () => {
    const key = new SendKey();
    const first = key.current();
    key.settle();
    const second = key.current();
    key.settle(new ApiError("Outside the 24-hour window.", 409, null));
    expect(new Set([first, second, key.current()]).size).toBe(3);
  });

  it("keeps the key when the outcome is unknown, so a retry cannot send twice", () => {
    const key = new SendKey();
    const first = key.current();
    key.settle(new ApiError("Dar could not be reached.", 0, null));
    expect(key.current()).toBe(first);
    key.settle(new ApiError("Bad gateway.", 502, null));
    expect(key.current()).toBe(first);
  });
});
