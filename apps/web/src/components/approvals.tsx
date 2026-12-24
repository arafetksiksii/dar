"use client";

import { CheckIcon, PencilSquareIcon, XMarkIcon } from "@heroicons/react/24/outline";
import Link from "next/link";
import { useState } from "react";
import {
  ACTIONS,
  AUTONOMY,
  decideApproval,
  listApprovals,
  listConversations,
  listMessages,
  listPolicies,
  setPolicy,
  type ActionType,
  type Approval,
  type Autonomy,
} from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { messageAt } from "@/lib/inbox";
import { useLoad, useLookup, useReport, useTick } from "./feedback";
import { memberName, useMembers, useNames } from "./records";
import { useSession } from "./session";
import { Badge, Bar, Empty, label, PageHeader, Tabs } from "./ui";

const POLL_MS = 10_000;

export function ApprovalsScreen({ decided }: { decided: boolean }) {
  const tick = useTick(POLL_MS);
  const [version, setVersion] = useState(0);
  const { data: approvals } = useLoad(`approvals:${decided}:${tick}:${version}`, () => listApprovals(decided ? null : "pending"));
  // ponytail: the 200 latest conversations name the customer; a conversation lookup when the API has one.
  const { data: conversations } = useLoad(`approvals:conversations:${tick}`, () => listConversations({ limit: 200 }));
  const customerOf = (conversationId: string) => conversations?.find((c) => c.id === conversationId)?.customer_id;
  const names = useNames(
    (approvals ?? []).map((a) => customerOf(a.conversation_id)).filter((id): id is string => Boolean(id)),
    [],
  );
  const shown = decided ? approvals?.filter((a) => a.status !== "pending") : approvals;

  return (
    <>
      <PageHeader title="Approvals">
        <Link href="/approvals/policies" className="btn-ghost border border-neutral-200">
          Agent rules
        </Link>
      </PageHeader>
      <Tabs
        current={decided ? "/approvals?decided=1" : "/approvals"}
        tabs={[
          { href: "/approvals", name: "Waiting" },
          { href: "/approvals?decided=1", name: "Decided" },
        ]}
      />
      {!shown && <CardsSkeleton />}
      {shown?.length === 0 && <Empty>{decided ? "Nothing decided yet." : "No drafts are waiting. The agent is answering on its own."}</Empty>}
      <div className="space-y-4">
        {shown?.map((a) => {
          const customerId = customerOf(a.conversation_id);
          return (
            <ApprovalCard
              key={a.id}
              approval={a}
              customer={customerId ? names.customer(customerId) : "…"}
              onDecided={() => setVersion((v) => v + 1)}
            />
          );
        })}
      </div>
    </>
  );
}

function ApprovalCard({ approval: a, customer, onDecided }: { approval: Approval; customer: string; onDecided: () => void }) {
  const report = useReport();
  const members = useMembers();
  const draft = String(a.payload.text ?? "");
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(draft);
  const [busy, setBusy] = useState(false);
  // The last few messages, so the member decides with the customer's words in front of them.
  const context = useLookup([a.conversation_id], (id) => listMessages(id, 4))[a.conversation_id];

  async function decide(decision: "approve" | "reject", edited?: string) {
    setBusy(true);
    try {
      await decideApproval(a.id, decision, edited);
      onDecided();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="card p-4">
      <header className="mb-3 flex flex-wrap items-center gap-2">
        <Link href={`/inbox?c=${a.conversation_id}`} className="font-semibold hover:underline">
          {customer}
        </Link>
        <Badge value={a.level} />
        {a.status !== "pending" && <Badge value={a.status} />}
        <span className="ml-auto text-xs text-neutral-500">{formatDateTime(a.created_at)}</span>
      </header>
      <p className="mb-3 text-neutral-600">
        <span className="font-medium text-neutral-800">Why it waits: </span>
        {a.reason}
      </p>
      <ol className="mb-3 space-y-1.5 rounded-lg bg-neutral-50 p-3" aria-label="Recent messages">
        {context === undefined && <Bar className="h-4 w-48" />}
        {context?.length === 0 && <li className="text-neutral-500">No messages yet.</li>}
        {context?.map((m) => (
          <li key={m.id} className={m.direction === "out" ? "text-right" : ""}>
            <span className="text-xs text-neutral-500">{m.direction === "out" ? "Agency" : customer}, {formatDateTime(messageAt(m))}</span>
            <p className="break-words whitespace-pre-wrap">{m.body ?? label(m.kind)}</p>
          </li>
        ))}
      </ol>
      <p className="label">{a.status === "pending" ? "Draft reply" : "Draft"}</p>
      {editing ? (
        <textarea
          aria-label="Edited reply"
          rows={4}
          maxLength={4096}
          value={text}
          onChange={(e) => setText(e.target.value)}
          className="input mb-3"
        />
      ) : (
        <p className="mb-3 rounded-lg border border-primary-100 bg-primary-50 p-3 break-words whitespace-pre-wrap">{draft}</p>
      )}
      {a.status === "edited" && typeof a.payload.sent_text === "string" && (
        <>
          <p className="label">Sent instead</p>
          <p className="mb-3 rounded-lg border border-neutral-200 p-3 break-words whitespace-pre-wrap">{a.payload.sent_text}</p>
        </>
      )}
      {a.status === "pending" ? (
        <div className="flex flex-wrap gap-2">
          {editing ? (
            <>
              <button type="button" disabled={busy || !text.trim()} onClick={() => void decide("approve", text.trim())} className="btn-primary">
                <CheckIcon className="size-4" />
                Send my version
              </button>
              <button type="button" onClick={() => setEditing(false)} className="btn-ghost">
                Cancel
              </button>
            </>
          ) : (
            <>
              <button type="button" disabled={busy} onClick={() => void decide("approve")} className="btn-primary">
                <CheckIcon className="size-4" />
                Approve and send
              </button>
              <button type="button" disabled={busy} onClick={() => setEditing(true)} className="btn-ghost border border-neutral-200">
                <PencilSquareIcon className="size-4" />
                Edit
              </button>
              <button type="button" disabled={busy} onClick={() => void decide("reject")} className="btn-ghost text-red-700">
                <XMarkIcon className="size-4" />
                Reject
              </button>
            </>
          )}
        </div>
      ) : (
        <p className="text-xs text-neutral-500">
          {label(a.status)} by {memberName(members, a.decided_by)}
          {a.decided_at && `, ${formatDateTime(a.decided_at)}`}
        </p>
      )}
    </article>
  );
}

const ACTION_NAMES: Record<ActionType, { name: string; note: string }> = {
  reply: { name: "Replies", note: "Answering an enquiry with facts from Dar's records." },
  unsourced_fact: { name: "Unsourced figures", note: "A price or figure that no record backed in this turn." },
  commitment: { name: "Commitments", note: "A promise on the agency's behalf: a hold, a discount, terms." },
  outside_window: { name: "Outside the 24-hour window", note: "The customer last wrote more than 24 hours ago." },
};
const LEVEL_NAMES: Record<Autonomy, string> = {
  act: "Act: the agent sends",
  ask: "Ask: a person approves first",
  human: "Human: a person writes it",
};

export function PoliciesScreen() {
  const { agency } = useSession();
  const report = useReport();
  const [version, setVersion] = useState(0);
  const { data: policies } = useLoad(`policies:${version}`, listPolicies);
  const admin = agency.role === "owner" || agency.role === "manager";

  async function change(action: ActionType, level: Autonomy) {
    try {
      await setPolicy(action, level);
      setVersion((v) => v + 1);
    } catch (error) {
      report(error);
    }
  }

  return (
    <>
      <PageHeader title="Agent rules">
        <Link href="/approvals" className="btn-ghost border border-neutral-200">
          Approvals
        </Link>
      </PageHeader>
      <p className="mb-4 max-w-2xl text-neutral-600">
        What the agent may do on its own for each kind of message. When a message touches several, the strictest rule wins.
        {!admin && " Only an owner or a manager can change these."}
      </p>
      <ul className="card divide-y divide-neutral-100">
        {!policies &&
          ACTIONS.map((a) => (
            <li key={a} className="flex items-center gap-4 px-4 py-4">
              <span className="flex-1 space-y-2">
                <Bar className="h-4 w-40" />
                <Bar className="h-3 w-64" />
              </span>
              <Bar className="h-9 w-56" />
            </li>
          ))}
        {policies?.map((p) => (
          <li key={p.action} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-4">
            <span className="min-w-0 flex-1">
              <span className="block font-medium">{ACTION_NAMES[p.action].name}</span>
              <span className="block text-xs text-neutral-500">{ACTION_NAMES[p.action].note}</span>
            </span>
            {admin ? (
              <div className="flex rounded-lg border border-neutral-200 p-0.5" role="radiogroup" aria-label={ACTION_NAMES[p.action].name}>
                {AUTONOMY.map((level) => (
                  <button
                    key={level}
                    type="button"
                    role="radio"
                    aria-checked={p.level === level}
                    title={LEVEL_NAMES[level]}
                    onClick={() => p.level !== level && void change(p.action, level)}
                    className={`rounded-md px-3 py-1.5 text-xs font-medium uppercase ${
                      p.level === level ? "bg-primary-700 text-white" : "text-neutral-600 hover:bg-neutral-100"
                    }`}
                  >
                    {level}
                  </button>
                ))}
              </div>
            ) : (
              <Badge value={p.level} />
            )}
          </li>
        ))}
      </ul>
      <ul className="mt-4 grid gap-2 text-xs text-neutral-500 sm:grid-cols-3">
        {AUTONOMY.map((level) => (
          <li key={level}>{LEVEL_NAMES[level]}</li>
        ))}
      </ul>
    </>
  );
}

function CardsSkeleton() {
  return (
    <div className="space-y-4" aria-busy="true">
      {[0, 1].map((row) => (
        <div key={row} className="card space-y-3 p-4">
          <Bar className="h-4 w-40" />
          <Bar className="h-3 w-72" />
          <Bar className="h-16 w-full" />
          <Bar className="h-9 w-64" />
        </div>
      ))}
    </div>
  );
}
