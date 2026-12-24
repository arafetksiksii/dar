"use client";

import { ArrowLeftIcon, CheckCircleIcon, PencilSquareIcon } from "@heroicons/react/24/outline";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { correctFact, getCustomer, listConversations, listFacts, pinFact, type Fact } from "@/lib/api";
import { formatDate, formatDateTime } from "@/lib/format";
import { ConsentLedger, EraseCustomer, KycList, SuspicionButton } from "./compliance";
import { CustomerForm, LANGUAGE_NAMES } from "./customers";
import { useLoad, useReport } from "./feedback";
import { DocumentEditor } from "./memory";
import { useSession } from "./session";
import { Badge, Bar, Field, label, Sheet } from "./ui";

export function CustomerScreen({ id }: { id: string }) {
  const { agency } = useSession();
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState(false);
  const { data: customer, failed } = useLoad(`customer:${id}:${version}`, () => getCustomer(id));
  const reload = () => setVersion((v) => v + 1);

  if (!customer) {
    if (failed) return <p className="card px-4 py-12 text-center text-neutral-500">This customer could not be loaded.</p>;
    return <CustomerSkeleton />;
  }
  const details: [string, string | null][] = [
    ["Phone (WhatsApp)", customer.phone],
    ["Email", customer.email],
    ["Language", customer.language && LANGUAGE_NAMES[customer.language]],
    ["Writes in", customer.script && label(customer.script)],
    ["Source", customer.source],
    ["Customer since", formatDate(customer.created_at)],
  ];
  const erased = Boolean(customer.erased_at);

  return (
    <>
      <Link href="/customers" className="mb-3 inline-flex items-center gap-1 text-neutral-600 hover:text-neutral-900">
        <ArrowLeftIcon className="size-4" />
        Customers
      </Link>
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">{customer.full_name}</h1>
        {!erased && (
          <div className="flex flex-wrap gap-2">
            {(agency.role === "owner" || agency.role === "manager") && <EraseCustomer customer={customer} onErased={reload} />}
            <button type="button" onClick={() => setEditing(true)} className="btn-ghost border border-neutral-200">
              <PencilSquareIcon className="size-4" />
              Edit details
            </button>
          </div>
        )}
      </div>
      {customer.erased_at && (
        <p className="mb-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-amber-800">
          Erased on {formatDate(customer.erased_at)}. Their personal data is gone; the records the law requires are kept.
        </p>
      )}

      <div className="grid gap-6 lg:grid-cols-[22rem_1fr]">
        <div className="space-y-6">
          <section className="card p-4" aria-label="Details">
            <dl className="space-y-3">
              {details.map(([name, value]) => (
                <div key={name}>
                  <dt className="text-xs text-neutral-500">{name}</dt>
                  <dd className="break-words">{value || <span className="text-neutral-400">Not recorded</span>}</dd>
                </div>
              ))}
              <div>
                <dt className="text-xs text-neutral-500">Marketing</dt>
                <dd>
                  {customer.marketing_consent_at ? (
                    <span className="inline-flex items-center gap-1 text-primary-700">
                      <CheckCircleIcon className="size-4" />
                      Consented on {formatDate(customer.marketing_consent_at)}
                    </span>
                  ) : (
                    "No consent recorded"
                  )}
                </dd>
              </div>
              {customer.notes && (
                <div>
                  <dt className="text-xs text-neutral-500">Notes</dt>
                  <dd className="whitespace-pre-wrap">{customer.notes}</dd>
                </div>
              )}
            </dl>
          </section>
          <Conversations customerId={id} />
        </div>
        <div className="min-w-0 space-y-6">
          <Facts customerId={id} />
          <DocumentEditor
            path={`customers/${id}/profile.md`}
            title="Profile"
            hint="What the agent knows about this customer, in words staff can read and correct."
          />
          <ConsentLedger customerId={id} erased={erased} onRecorded={reload} />
          <KycList customerId={id}>
            <SuspicionButton customerId={id} />
          </KycList>
        </div>
      </div>

      {editing && (
        <Sheet title={customer.full_name} onClose={() => setEditing(false)}>
          <CustomerForm
            customer={customer}
            onSaved={() => {
              setEditing(false);
              setVersion((v) => v + 1);
            }}
          />
        </Sheet>
      )}
    </>
  );
}

function Conversations({ customerId }: { customerId: string }) {
  // ponytail: the 200 most recent conversations, filtered here; a customer filter on the API when agencies outgrow it.
  const { data } = useLoad(`conversations:all`, () => listConversations({ limit: 200 }));
  const mine = data?.filter((c) => c.customer_id === customerId);
  return (
    <section className="card" aria-label="Conversations">
      <h2 className="border-b border-neutral-200 px-4 py-3 font-semibold">Conversations</h2>
      <ul className="divide-y divide-neutral-100">
        {!mine && [0, 1].map((row) => <li key={row} className="px-4 py-3"><Bar className="h-4 w-40" /></li>)}
        {mine?.length === 0 && <li className="px-4 py-6 text-center text-neutral-500">No conversations yet.</li>}
        {mine?.map((c) => (
          <li key={c.id}>
            <Link href={`/inbox?c=${c.id}`} className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-neutral-50">
              <span>
                <span className="block font-medium">{label(c.channel)}</span>
                <span className="text-xs text-neutral-500">
                  {c.last_message_at ? `Last message ${formatDateTime(c.last_message_at)}` : `Started ${formatDateTime(c.created_at)}`}
                </span>
              </span>
              <Badge value={c.status} />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** A fact's value as a person reads it. */
function factText(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(factText).join(", ");
  return JSON.stringify(value);
}

/** What a member typed as a fact value: a number, true or false, a list or object as JSON, otherwise the text. */
function readFactValue(input: string): unknown {
  const text = input.trim();
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

function Facts({ customerId }: { customerId: string }) {
  const report = useReport();
  const [version, setVersion] = useState(0);
  const [history, setHistory] = useState(false);
  const [draft, setDraft] = useState<{ predicate: string; value: string } | null>(null);
  const { data: facts } = useLoad(`facts:${customerId}:${history}:${version}`, () => listFacts("customer", customerId, history));
  const reload = () => setVersion((v) => v + 1);

  async function pin(fact: Fact) {
    try {
      await pinFact(fact.id);
      reload();
    } catch (error) {
      report(error);
    }
  }

  // History lists every value each predicate had; group them so each reads as a timeline.
  const byPredicate = new Map<string, Fact[]>();
  for (const fact of facts ?? []) byPredicate.set(fact.predicate, [...(byPredicate.get(fact.predicate) ?? []), fact]);

  return (
    <section className="card" aria-label="What Dar knows">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-200 px-4 py-3">
        <h2 className="font-semibold">What Dar knows</h2>
        <div className="flex gap-1">
          <label className="btn-ghost cursor-pointer py-1.5">
            <input type="checkbox" checked={history} onChange={(e) => setHistory(e.target.checked)} className="accent-primary-700" />
            Show history
          </label>
          <button type="button" onClick={() => setDraft({ predicate: "", value: "" })} className="btn-ghost py-1.5">
            Add a fact
          </button>
        </div>
      </header>
      <ul className="divide-y divide-neutral-100">
        {!facts && [0, 1, 2].map((row) => (
          <li key={row} className="flex gap-4 px-4 py-3">
            <Bar className="h-4 w-24" />
            <Bar className={`h-4 ${row % 2 ? "w-40" : "w-28"}`} />
          </li>
        ))}
        {facts?.length === 0 && <li className="px-4 py-6 text-center text-neutral-500">Nothing learnt yet.</li>}
        {[...byPredicate].map(([predicate, values]) => (
          <li key={predicate} className="px-4 py-3">
            <p className="text-xs font-medium text-neutral-500">{label(predicate)}</p>
            <ol className="mt-1 space-y-2">
              {values.map((fact) => {
                const current = fact.valid_to === null;
                return (
                  <li key={fact.id} className={`flex flex-wrap items-start gap-x-3 gap-y-1 ${current ? "" : "text-neutral-500 line-through decoration-neutral-300"}`}>
                    <span className="min-w-0 flex-1 break-words">
                      <span className="font-medium">{factText(fact.value)}</span>
                      <span className="block text-xs text-neutral-500 no-underline">
                        {label(fact.author_kind)}, {label(fact.source_kind)}, {Math.round(fact.confidence * 100)}% sure, from{" "}
                        {formatDateTime(fact.valid_from)}
                        {fact.valid_to && ` until ${formatDateTime(fact.valid_to)}`}
                      </span>
                    </span>
                    {fact.pinned && <Badge value="pinned" />}
                    {current && (
                      <span className="flex gap-1">
                        {!fact.pinned && (
                          <button type="button" onClick={() => void pin(fact)} className="btn-ghost px-2 py-1 text-xs" aria-label={`Pin ${label(predicate)}`}>
                            Pin
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setDraft({ predicate, value: factText(fact.value) })}
                          className="btn-ghost px-2 py-1 text-xs"
                          aria-label={`Correct ${label(predicate)}`}
                        >
                          Correct
                        </button>
                      </span>
                    )}
                  </li>
                );
              })}
            </ol>
          </li>
        ))}
      </ul>
      {draft && (
        <FactForm
          key={draft.predicate}
          customerId={customerId}
          draft={draft}
          onCancel={() => setDraft(null)}
          onSaved={() => {
            setDraft(null);
            reload();
          }}
        />
      )}
    </section>
  );
}

function FactForm(props: {
  customerId: string;
  draft: { predicate: string; value: string };
  onCancel: () => void;
  onSaved: () => void;
}) {
  const report = useReport();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      const result = await correctFact(
        "customer",
        props.customerId,
        String(form.get("predicate")).trim(),
        readFactValue(String(form.get("value"))),
      );
      if (result.decision === "ignore") setNote("That is already the current value.");
      else props.onSaved();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-3 border-t border-neutral-200 p-4 sm:grid-cols-[12rem_1fr_auto] sm:items-end">
      <Field label="Fact">
        <input
          name="predicate"
          required
          defaultValue={props.draft.predicate}
          readOnly={Boolean(props.draft.predicate)}
          pattern="[a-z][a-z0-9_]{1,79}"
          title="Lower-case words joined by underscores, for example budget_max."
          placeholder="budget_max"
          className="input font-mono text-[13px]"
        />
      </Field>
      <Field label="Value">
        <input name="value" required autoFocus defaultValue={props.draft.value} maxLength={500} className="input" />
      </Field>
      <div className="flex gap-2">
        <button type="button" onClick={props.onCancel} className="btn-ghost">
          Cancel
        </button>
        <button type="submit" disabled={busy} className="btn-primary">
          Save
        </button>
      </div>
      <p className="text-xs text-neutral-500 sm:col-span-3">
        {note ?? "A value you set is pinned: the agent cannot overwrite it."}
      </p>
    </form>
  );
}

function CustomerSkeleton() {
  return (
    <div aria-busy="true">
      <Bar className="mb-3 h-4 w-24" />
      <Bar className="mb-5 h-7 w-56" />
      <div className="grid gap-6 lg:grid-cols-[22rem_1fr]">
        <div className="card space-y-4 p-4">
          {[0, 1, 2, 3].map((row) => (
            <div key={row} className="space-y-1.5">
              <Bar className="h-3 w-20" />
              <Bar className={`h-4 ${row % 2 ? "w-32" : "w-44"}`} />
            </div>
          ))}
        </div>
        <div className="card space-y-3 p-4">
          <Bar className="h-5 w-36" />
          <Bar className="h-4 w-3/4" />
          <Bar className="h-4 w-1/2" />
        </div>
      </div>
    </div>
  );
}
