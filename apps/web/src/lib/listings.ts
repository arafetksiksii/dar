import type { Destination } from "./api";

type Rule = { label: string; kind: "api" | "feed" | "manual"; maxChars: number; maxHashtags?: number };

// Mirrors the API's RULES (modules/listings/destinations.py); the API checks again on approval.
export const DESTINATION_RULES: Record<Destination, Rule> = {
  tayara: { label: "Tayara", kind: "api", maxChars: 4000 },
  mubawab: { label: "Mubawab", kind: "feed", maxChars: 4000 },
  website: { label: "Agency website", kind: "feed", maxChars: 10_000 },
  facebook: { label: "Facebook Page", kind: "api", maxChars: 63_206 },
  instagram: { label: "Instagram", kind: "api", maxChars: 2200, maxHashtags: 30 },
  tunisie_annonce: { label: "Tunisie Annonce", kind: "manual", maxChars: 3000 },
  menzili: { label: "Menzili", kind: "manual", maxChars: 3000 },
  afariat: { label: "Afariat", kind: "manual", maxChars: 3000 },
  facebook_groups: { label: "Facebook Groups", kind: "manual", maxChars: 63_206 },
};

// Python's \w is Unicode-aware, so an Arabic hashtag counts as one there and here.
const HASHTAG = /(?<![\p{L}\p{N}_])#[\p{L}\p{N}_]+/gu;

/** Why this text cannot go to this destination as it is, in the API's words (empty when it can). */
export function textProblems(destination: Destination, text: string): string[] {
  const rule = DESTINATION_RULES[destination];
  const problems: string[] = [];
  // Counted in code points, as Python's len() counts them.
  const length = [...text].length;
  if (!text.trim()) problems.push("the text is empty");
  if (length > rule.maxChars) problems.push(`${length} characters, ${rule.label} takes ${rule.maxChars}`);
  const tags = text.match(HASHTAG)?.length ?? 0;
  if (rule.maxHashtags !== undefined && tags > rule.maxHashtags) problems.push(`${tags} hashtags, ${rule.label} takes ${rule.maxHashtags}`);
  return problems;
}

/** The ids with one moved to a new index; the first is the cover. */
export function moveTo(ids: string[], id: string, index: number): string[] {
  const rest = ids.filter((other) => other !== id);
  if (rest.length === ids.length) return ids;
  const at = Math.max(0, Math.min(index, rest.length));
  return [...rest.slice(0, at), id, ...rest.slice(at)];
}
