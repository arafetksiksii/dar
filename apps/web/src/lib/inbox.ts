import { ApiError, type Message, type MessageKind, type MessageStatus } from "./api";
import { formatDate, localDay } from "./format";

/** When a message happened: when it was sent or received, else when Dar first stored it. */
export const messageAt = (m: Pick<Message, "sent_at" | "created_at">) => m.sent_at ?? m.created_at;

export type DayGroup<T> = { day: string; label: string; messages: T[] };

/** Messages (oldest first) split into the agency's calendar days, each with "Today", "Yesterday" or its date. */
export function groupByDay<T extends Pick<Message, "sent_at" | "created_at">>(messages: T[], now: Date): DayGroup<T>[] {
  const today = localDay(now);
  // Noon UTC is the same calendar day in any zone within 11 hours of UTC, so a day back from it is always yesterday.
  const yesterday = localDay(new Date(Date.parse(`${today}T12:00:00Z`) - 86_400_000));
  const groups: DayGroup<T>[] = [];
  for (const message of messages) {
    const at = messageAt(message);
    const day = localDay(at);
    const last = groups.at(-1);
    if (last?.day === day) last.messages.push(message);
    else {
      let label = formatDate(at);
      if (day === today) label = "Today";
      else if (day === yesterday) label = "Yesterday";
      groups.push({ day, label, messages: [message] });
    }
  }
  return groups;
}

export type Tick = { ticks: 0 | 1 | 2; tone: "muted" | "read" | "failed"; label: string };

/** How an outgoing message's status reads: WhatsApp's ticks, a clock while unsent, a warning on failure. */
export function statusTick(status: MessageStatus): Tick | null {
  switch (status) {
    case "queued":
      return { ticks: 0, tone: "muted", label: "Sending" };
    case "unknown":
      return { ticks: 0, tone: "muted", label: "Waiting for WhatsApp to confirm" };
    case "sent":
      return { ticks: 1, tone: "muted", label: "Sent" };
    case "delivered":
      return { ticks: 2, tone: "muted", label: "Delivered" };
    case "read":
      return { ticks: 2, tone: "read", label: "Read" };
    case "failed":
      return { ticks: 0, tone: "failed", label: "Not delivered" };
    case "received":
      return null;
  }
}

const KIND_NAMES: Record<MessageKind, string> = {
  text: "Message",
  image: "Photo",
  audio: "Voice note",
  video: "Video",
  document: "Document",
  location: "Location",
  template: "Template",
  other: "Unsupported message",
};

/** One line for a list: the text, or the kind of attachment with its caption. */
export function previewText(m: Pick<Message, "kind" | "body">): string {
  if (m.kind === "text") return m.body ?? "";
  return m.body ? `${KIND_NAMES[m.kind]}: ${m.body}` : KIND_NAMES[m.kind];
}

export const kindName = (kind: MessageKind) => KIND_NAMES[kind];

/**
 * The idempotency key of the reply being sent. Each send gets a fresh one; a send whose outcome
 * is unknown (no answer, or a server error) keeps it, so pressing Send again cannot send twice.
 */
export class SendKey {
  private key: string | null = null;

  current(): string {
    this.key ??= crypto.randomUUID();
    return this.key;
  }

  settle(error?: unknown) {
    const definite = !error || (error instanceof ApiError && error.status >= 400 && error.status < 500);
    if (definite) this.key = null;
  }
}
