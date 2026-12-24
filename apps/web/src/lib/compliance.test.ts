import { describe, expect, it } from "vitest";
import type { ConsentEvent } from "./api";
import { currentConsent, fromInputValue, readOwners, toInputValue } from "./compliance";

const event = (purpose: ConsentEvent["purpose"], action: ConsentEvent["action"], at: string, created_at = at): ConsentEvent => ({
  id: `${purpose}-${at}-${created_at}`,
  purpose,
  action,
  channel: "whatsapp",
  evidence: "message",
  at,
  wording_shown: null,
  message_id: null,
  recorded_by: null,
  created_at,
});

describe("currentConsent", () => {
  it("takes each purpose's latest event, whatever order they came in", () => {
    const now = currentConsent([
      event("marketing", "withdrawn", "2026-03-01T10:00:00Z"),
      event("marketing", "granted", "2026-01-01T10:00:00Z"),
      event("service", "granted", "2026-02-01T10:00:00Z"),
    ]);
    expect(now.marketing?.action).toBe("withdrawn");
    expect(now.service?.action).toBe("granted");
  });

  it("breaks a tie on the moment by when it was recorded", () => {
    const at = "2026-03-01T10:00:00Z";
    const now = currentConsent([event("marketing", "withdrawn", at, "2026-03-02T00:00:00Z"), event("marketing", "granted", at, "2026-03-01T00:00:00Z")]);
    expect(now.marketing?.action).toBe("withdrawn");
  });
});

describe("readOwners", () => {
  it("reads one owner a line, keeping a comma in the name", () => {
    expect(readOwners("Ben Ali, Sami, tn, CIN, 01234567, 60%\n\nLeila Trabelsi, FR, passport, AB12345, 40")).toEqual({
      owners: [
        { full_name: "Ben Ali, Sami", nationality: "TN", document_type: "cin", document_number: "01234567", share_percent: 60 },
        { full_name: "Leila Trabelsi", nationality: "FR", document_type: "passport", document_number: "AB12345", share_percent: 40 },
      ],
    });
  });

  it("names the line that is wrong", () => {
    expect(readOwners("Sami, TN, cin, 0123")).toEqual({ error: expect.stringContaining("line 1") });
    expect(readOwners("Sami, Tunisia, cin, 01234567, 50")).toHaveProperty("error");
    expect(readOwners("Sami, TN, licence, 01234567, 50")).toHaveProperty("error");
    expect(readOwners("Sami, TN, cin, 01234567, 0")).toHaveProperty("error");
  });
});

describe("datetime inputs", () => {
  it("read and write on the agency's clock (Tunis by default)", () => {
    expect(toInputValue(new Date("2026-12-24T09:30:00Z"))).toBe("2026-12-24T10:30");
    expect(fromInputValue("2026-12-24T10:30")).toBe("2026-12-24T09:30:00.000Z");
  });
});
