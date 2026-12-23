"use client";

import {
  ArrowLeftIcon,
  ChatBubbleLeftRightIcon,
  CheckIcon,
  ClockIcon,
  ExclamationCircleIcon,
  PaperAirplaneIcon,
} from "@heroicons/react/24/outline";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import {
  ApiError,
  changeConversation,
  getCustomer,
  listConversations,
  listMembers,
  listMessages,
  sendReply,
  type Conversation,
  type Customer,
  type Member,
  type Message,
  type MessageStatus,
} from "@/lib/api";
import { formatDate, formatTime, tunisDay } from "@/lib/format";
import { groupByDay, kindName, messageAt, previewText, SendKey, statusTick } from "@/lib/inbox";
import { useLoad, useLookup, useReport, useTick } from "./feedback";
import { Badge, Bar } from "./ui";

const POLL_MS = 4000;
const FILTERS = [
  { key: "open", name: "Open" },
  { key: "mine", name: "Mine" },
  { key: "unanswered", name: "Unanswered" },
] as const;
type Filters = Record<(typeof FILTERS)[number]["key"], boolean>;

const awaitingReply = (c: Conversation) =>
  c.last_inbound_at !== null && (c.last_outbound_at === null || c.last_outbound_at < c.last_inbound_at);

export function InboxScreen() {
  const router = useRouter();
  const selectedId = useSearchParams().get("c");
  const [filters, setFilters] = useState<Filters>({ open: true, mine: false, unanswered: false });
  const [version, setVersion] = useState(0);
  const tick = useTick(POLL_MS);
  const { data: conversations } = useLoad(`conversations:${JSON.stringify(filters)}:${tick}:${version}`, () =>
    listConversations({ open: filters.open || undefined, mine: filters.mine, unanswered: filters.unanswered }),
  );
  const listed = conversations?.find((c) => c.id === selectedId);
  // A conversation opened from a link may sit outside the filters (closed, or someone else's).
  const { data: everything, loading: finding } = useLoad(
    selectedId && conversations && !listed ? `conversation:${selectedId}:${tick}:${version}` : "none",
    () => (selectedId && conversations && !listed ? listConversations({ limit: 200 }) : Promise.resolve([])),
  );
  const selected = listed ?? everything?.find((c) => c.id === selectedId);
  const { data: members } = useLoad("members", listMembers);
  const customers = useLookup([...(conversations ?? []), ...(selected ? [selected] : [])].map((c) => c.customer_id), getCustomer);
  // Keyed by the last message time, so a conversation's preview reloads only when it moves.
  const previews = useLookup(
    (conversations ?? []).map((c) => `${c.id}@${c.last_message_at}`),
    // ponytail: one request per changed conversation; put the last message on the list response when lists grow.
    (key) => listMessages(key.split("@")[0], 1).then((messages) => messages.at(-1) ?? null),
  );
  const open = (id: string | null) => router.replace(id ? `/inbox?c=${id}` : "/inbox", { scroll: false });

  return (
    <div className="grid h-[calc(100dvh-10.5rem)] min-h-[28rem] gap-4 md:h-[calc(100dvh-8.5rem)] md:grid-cols-[20rem_1fr]">
      <section
        aria-label="Conversations"
        className={`card min-h-0 flex-col overflow-hidden ${selectedId ? "hidden md:flex" : "flex"}`}
      >
        <div className="flex items-center justify-between gap-2 border-b border-neutral-200 px-4 py-3">
          <h1 className="text-base font-semibold">Inbox</h1>
          <div className="flex gap-1" role="group" aria-label="Filters">
            {FILTERS.map(({ key, name }) => (
              <button
                key={key}
                type="button"
                aria-pressed={filters[key]}
                onClick={() => setFilters({ ...filters, [key]: !filters[key] })}
                className={`rounded-full px-2.5 py-1 text-xs font-medium transition-colors ${
                  filters[key] ? "bg-primary-700 text-white" : "bg-neutral-100 text-neutral-700 hover:bg-neutral-200"
                }`}
              >
                {name}
              </button>
            ))}
          </div>
        </div>
        <ul className="min-h-0 flex-1 divide-y divide-neutral-100 overflow-y-auto">
          {!conversations && <ListSkeleton />}
          {conversations?.length === 0 && (
            <li className="px-4 py-12 text-center text-neutral-500">No conversations match these filters.</li>
          )}
          {conversations?.map((c) => (
            <ConversationRow
              key={c.id}
              conversation={c}
              customer={customers[c.customer_id]}
              last={previews[`${c.id}@${c.last_message_at}`]}
              active={c.id === selectedId}
              onOpen={() => open(c.id)}
            />
          ))}
        </ul>
      </section>

      <section aria-label="Conversation" className={`card min-h-0 flex-col overflow-hidden ${selectedId ? "flex" : "hidden md:flex"}`}>
        {selected ? (
          <Thread
            key={selected.id}
            conversation={selected}
            customer={customers[selected.customer_id]}
            members={members}
            tick={tick}
            onBack={() => open(null)}
            onChanged={() => setVersion((v) => v + 1)}
          />
        ) : (
          <div className="flex flex-1 flex-col items-center justify-center gap-2 p-8 text-center text-neutral-500">
            {selectedId && (!conversations || finding) ? (
              <ThreadSkeleton />
            ) : (
              <>
                <ChatBubbleLeftRightIcon className="size-8 text-neutral-300" />
                <p>{selectedId ? "This conversation could not be found." : "Choose a conversation to read it."}</p>
              </>
            )}
          </div>
        )}
      </section>
    </div>
  );
}

function ConversationRow(props: {
  conversation: Conversation;
  customer: Customer | null | undefined;
  last: Message | null | undefined;
  active: boolean;
  onOpen: () => void;
}) {
  const { conversation: c, customer, last } = props;
  const waiting = awaitingReply(c);
  let when = "";
  if (c.last_message_at) {
    when = tunisDay(c.last_message_at) === tunisDay(new Date()) ? formatTime(c.last_message_at) : formatDate(c.last_message_at);
  }
  return (
    <li>
      <button
        type="button"
        onClick={props.onOpen}
        aria-current={props.active || undefined}
        className={`flex w-full gap-3 px-4 py-3 text-left transition-colors ${props.active ? "bg-primary-50" : "hover:bg-neutral-50"}`}
      >
        <Avatar name={customer?.full_name} />
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline gap-2">
            <span className={`min-w-0 flex-1 truncate ${waiting ? "font-semibold" : "font-medium"}`}>
              {customer === undefined ? <Bar className="inline-block h-4 w-28 align-middle" /> : (customer?.full_name ?? "Unknown customer")}
            </span>
            {when && <time className="shrink-0 text-xs text-neutral-500" dateTime={c.last_message_at ?? undefined}>{when}</time>}
          </span>
          <span className="mt-0.5 flex items-center gap-2">
            <span className="min-w-0 flex-1 truncate text-neutral-500">
              {last === undefined ? <Bar className="inline-block h-3 w-40 align-middle" /> : last && previewText(last)}
            </span>
            {waiting && <span className="size-2 shrink-0 rounded-full bg-primary-600" aria-label="Awaiting a reply" />}
            {c.status === "closed" && <Badge value="closed" />}
          </span>
        </span>
      </button>
    </li>
  );
}

function Thread(props: {
  conversation: Conversation;
  customer: Customer | null | undefined;
  members: Member[] | undefined;
  tick: number;
  onBack: () => void;
  onChanged: () => void;
}) {
  const { conversation: c, customer } = props;
  const report = useReport();
  const [version, setVersion] = useState(0);
  const { data: messages } = useLoad(`messages:${c.id}:${props.tick}:${version}`, () => listMessages(c.id));
  const scroller = useRef<HTMLDivElement>(null);
  const newest = messages?.at(-1)?.id;
  useEffect(() => {
    // Follow the conversation as messages arrive, the way a chat app does.
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight });
  }, [newest]);

  async function change(changes: Parameters<typeof changeConversation>[1]) {
    try {
      await changeConversation(c.id, changes);
      props.onChanged();
    } catch (error) {
      report(error);
    }
  }

  return (
    <>
      <header className="flex flex-wrap items-center gap-3 border-b border-neutral-200 px-4 py-3">
        <button type="button" onClick={props.onBack} className="btn-ghost -ml-2 p-1.5 md:hidden" aria-label="Back to conversations">
          <ArrowLeftIcon className="size-5" />
        </button>
        <Avatar name={customer?.full_name} />
        <div className="min-w-0 flex-1">
          {customer ? (
            <Link href={`/customers/${customer.id}`} className="block truncate font-semibold hover:underline">
              {customer.full_name}
            </Link>
          ) : (
            <Bar className="h-4 w-32" />
          )}
          <p className="truncate text-xs text-neutral-500 tabular-nums">{customer?.phone}</p>
        </div>
        <select
          aria-label="Assigned to"
          value={c.assigned_to ?? ""}
          onChange={(e) => void change({ assigned_to: e.target.value || null })}
          className="input w-auto max-w-48 py-1.5"
        >
          <option value="">Unassigned</option>
          {props.members?.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.email ?? m.user_id}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={() => void change({ status: c.status === "open" ? "closed" : "open" })}
          className="btn-ghost border border-neutral-200 py-1.5"
        >
          {c.status === "open" ? "Close" : "Reopen"}
        </button>
      </header>

      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto bg-neutral-50 px-4 py-4" aria-live="polite">
        {!messages && <ThreadSkeleton />}
        {messages?.length === 0 && <p className="py-12 text-center text-neutral-500">No messages yet.</p>}
        {messages &&
          groupByDay(messages, new Date()).map((group) => (
            <section key={group.day} aria-label={group.label} className="space-y-2 pb-3">
              <h2 className="sticky top-0 mx-auto w-fit rounded-full bg-white px-3 py-1 text-xs font-medium text-neutral-500 shadow-sm">
                {group.label}
              </h2>
              <ol className="space-y-2">
                {group.messages.map((m) => (
                  <Bubble key={m.id} message={m} />
                ))}
              </ol>
            </section>
          ))}
      </div>

      {c.status === "open" ? (
        <ReplyBox conversationId={c.id} onSent={() => setVersion((v) => v + 1)} />
      ) : (
        <p className="border-t border-neutral-200 px-4 py-3 text-neutral-500">This conversation is closed. Reopen it to reply.</p>
      )}
    </>
  );
}

function Bubble({ message: m }: { message: Message }) {
  const out = m.direction === "out";
  const at = messageAt(m);
  return (
    <li className={`flex ${out ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[85%] rounded-2xl px-3 py-2 sm:max-w-[70%] ${
          out ? "rounded-br-sm bg-primary-50" : "rounded-bl-sm border border-neutral-200 bg-white"
        }`}
      >
        <span className="sr-only">{out ? "Sent: " : "Received: "}</span>
        {m.kind !== "text" && <p className="text-xs font-medium text-neutral-500">{kindName(m.kind)}</p>}
        {m.body && <p className="break-words whitespace-pre-wrap">{m.body}</p>}
        <p className="mt-1 flex items-center justify-end gap-1 text-[11px] text-neutral-500">
          <time dateTime={at}>{formatTime(at)}</time>
          {out && <Ticks status={m.status} />}
        </p>
        {m.status === "failed" && m.error && <p className="mt-1 text-xs text-red-700">{m.error}</p>}
      </div>
    </li>
  );
}

function Ticks({ status }: { status: MessageStatus }) {
  const tick = statusTick(status);
  if (!tick) return null;
  let icon = <ClockIcon className="size-3.5" />;
  if (tick.tone === "failed") icon = <ExclamationCircleIcon className="size-3.5 text-red-600" />;
  else if (tick.ticks > 0)
    icon = (
      <>
        <CheckIcon className="size-3.5" />
        {tick.ticks === 2 && <CheckIcon className="-ml-2.5 size-3.5" />}
      </>
    );
  return (
    <span role="img" aria-label={tick.label} title={tick.label} className={`inline-flex ${tick.tone === "read" ? "text-sky-600" : ""}`}>
      {icon}
    </span>
  );
}

function ReplyBox({ conversationId, onSent }: { conversationId: string; onSent: () => void }) {
  const report = useReport();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [key] = useState(() => new SendKey());

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    const body = text.trim();
    if (!body || busy) return;
    setBusy(true);
    setRefusal(null);
    try {
      await sendReply(conversationId, key.current(), body);
      key.settle();
      setText("");
      onSent();
    } catch (error) {
      key.settle(error);
      // The guard's refusal (the 24-hour window, no phone number) is about this reply: show it here.
      if (error instanceof ApiError && error.status === 409) setRefusal(error.message);
      else report(error);
    } finally {
      setBusy(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submit();
    }
  }

  return (
    <form onSubmit={submit} className="border-t border-neutral-200 p-3">
      {refusal && (
        <p role="alert" className="mb-2 flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-amber-900">
          <ExclamationCircleIcon className="mt-0.5 size-4 shrink-0" />
          {refusal}
        </p>
      )}
      <div className="flex items-end gap-2">
        <textarea
          aria-label="Reply"
          placeholder="Write a reply. Enter sends, Shift+Enter adds a line."
          rows={2}
          maxLength={4096}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKeyDown}
          className="input min-h-10 resize-none"
        />
        <button type="submit" disabled={busy || !text.trim()} className="btn-primary h-10" aria-label="Send reply">
          <PaperAirplaneIcon className="size-4" />
          <span className="hidden sm:inline">Send</span>
        </button>
      </div>
    </form>
  );
}

function Avatar({ name }: { name: string | undefined }) {
  return (
    <span
      aria-hidden="true"
      className="flex size-9 shrink-0 items-center justify-center rounded-full bg-primary-50 font-semibold text-primary-800 uppercase"
    >
      {name?.charAt(0) ?? ""}
    </span>
  );
}

function ListSkeleton() {
  return [0, 1, 2, 3, 4].map((row) => (
    <li key={row} className="flex gap-3 px-4 py-3" aria-busy="true">
      <Bar className="size-9 rounded-full" />
      <span className="flex-1 space-y-2">
        <Bar className={`h-4 ${row % 2 ? "w-28" : "w-36"}`} />
        <Bar className={`h-3 ${row % 2 ? "w-44" : "w-32"}`} />
      </span>
    </li>
  ));
}

export function ThreadSkeleton() {
  return (
    <div className="w-full space-y-3" aria-busy="true">
      <Bar className="mx-auto h-5 w-20 rounded-full" />
      <Bar className="h-12 w-52 rounded-2xl" />
      <Bar className="ml-auto h-16 w-64 rounded-2xl" />
      <Bar className="h-10 w-40 rounded-2xl" />
    </div>
  );
}

/** The whole inbox while the page waits for its search parameters. */
export function InboxSkeleton() {
  return (
    <div className="grid gap-4 md:grid-cols-[20rem_1fr]" aria-busy="true">
      <ul className="card divide-y divide-neutral-100">
        <ListSkeleton />
      </ul>
      <div className="card hidden p-4 md:block">
        <ThreadSkeleton />
      </div>
    </div>
  );
}
