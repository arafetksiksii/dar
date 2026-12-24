import { describe, expect, it } from "vitest";
import { notificationHref, readDays } from "./automation";

describe("notificationHref", () => {
  it("sends a lease to its rental page", () => expect(notificationHref("/leases/l1")).toBe("/rentals/l1"));
  it("opens a conversation in the inbox", () => expect(notificationHref("/inbox/c1")).toBe("/inbox?c=c1"));
  it("sends a viewing to the viewings screen", () => expect(notificationHref("/viewings/v1")).toBe("/viewings"));
  it("keeps a property link", () => expect(notificationHref("/properties/p1")).toBe("/properties/p1"));
  it("has nowhere to go without a link", () => expect(notificationHref(null)).toBeNull());
});

describe("readDays", () => {
  it("reads, dedupes and sorts", () => expect(readDays("15, 3 7,3")).toEqual({ days: [3, 7, 15] }));
  it("needs one day", () => expect(readDays(" ")).toHaveProperty("error"));
  it("refuses a day out of range", () => expect(readDays("0, 400")).toHaveProperty("error"));
  it("refuses a fraction", () => expect(readDays("1.5")).toHaveProperty("error"));
  it("refuses more than 10", () => expect(readDays("1 2 3 4 5 6 7 8 9 10 11")).toHaveProperty("error"));
});
