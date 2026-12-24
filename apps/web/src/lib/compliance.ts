import { IDENTITY_DOCUMENTS, type BeneficialOwner, type ConsentEvent, type ConsentPurpose, type IdentityDocument } from "./api";
import { localDay, minutesOfDay, zonedIso } from "./format";

/** Each purpose's latest event: the one that decides whether the customer consents now. */
export function currentConsent(events: ConsentEvent[]): Partial<Record<ConsentPurpose, ConsentEvent>> {
  const latest: Partial<Record<ConsentPurpose, ConsentEvent>> = {};
  for (const event of events) {
    const seen = latest[event.purpose];
    const gap = seen ? Date.parse(event.at) - Date.parse(seen.at) : 1;
    const later = gap > 0 || (gap === 0 && seen !== undefined && Date.parse(event.created_at) > Date.parse(seen.created_at));
    if (later) latest[event.purpose] = event;
  }
  return latest;
}

/**
 * Beneficial owners typed one per line as "Full name, TN, cin, 12345678, 50". The last four fields
 * are fixed, so a name may itself hold a comma.
 */
export function readOwners(text: string): { owners: BeneficialOwner[] } | { error: string } {
  const owners: BeneficialOwner[] = [];
  for (const [index, line] of text.split("\n").entries()) {
    if (!line.trim()) continue;
    const parts = line.split(",").map((part) => part.trim());
    const where = `Owner on line ${index + 1}`;
    if (parts.length < 5) return { error: `${where}: write name, nationality, document, number, share.` };
    const [nationality, document, number, share] = parts.slice(-4);
    const fullName = parts.slice(0, -4).join(", ");
    const country = nationality.toUpperCase();
    const documentType = document.toLowerCase().replace(/\s+/g, "_");
    const percent = Number(share.replace("%", "").replace(",", "."));
    if (!fullName) return { error: `${where}: the name is missing.` };
    if (!/^[A-Z]{2}$/.test(country)) return { error: `${where}: the nationality is a 2-letter country code, such as TN.` };
    if (!IDENTITY_DOCUMENTS.includes(documentType as IdentityDocument))
      return { error: `${where}: the document is one of ${IDENTITY_DOCUMENTS.join(", ")}.` };
    if (number.length < 3) return { error: `${where}: the document number is too short.` };
    if (!(percent > 0 && percent <= 100)) return { error: `${where}: the share is a percentage above 0, at most 100.` };
    owners.push({
      full_name: fullName,
      nationality: country,
      document_type: documentType as IdentityDocument,
      document_number: number,
      share_percent: percent,
    });
  }
  return { owners };
}

/** A moment as a datetime-local input's value, on the agency's clock. */
export function toInputValue(at: Date): string {
  const minutes = minutesOfDay(at);
  const hm = [Math.floor(minutes / 60), minutes % 60].map((n) => String(n).padStart(2, "0")).join(":");
  return `${localDay(at)}T${hm}`;
}

/** A datetime-local input's value, read on the agency's clock, as an ISO moment. */
export function fromInputValue(value: string): string {
  return zonedIso(value.slice(0, 10), value.slice(11, 16));
}
