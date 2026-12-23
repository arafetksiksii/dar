"use client";

import { CheckCircleIcon, MagnifyingGlassIcon, PlusIcon } from "@heroicons/react/24/outline";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import {
  changeCustomer,
  changedFields,
  createCustomer,
  LANGUAGES,
  listCustomers,
  SCRIPTS,
  type Customer,
  type CustomerFields,
} from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useLoad, useReport } from "./feedback";
import { Empty, Field, PageHeader, Sheet, TableSkeleton } from "./ui";

export const LANGUAGE_NAMES: Record<string, string> = { tn_derja: "Tunisian Derja", fr: "French", ar: "Arabic", en: "English" };
const SCRIPT_NAMES: Record<string, string> = { arabic: "Arabic script", latin: "Latin script (Arabizi)" };

export function CustomersScreen() {
  const [q, setQ] = useState("");
  const [version, setVersion] = useState(0);
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const { data: customers, loading } = useLoad(`customers:${q.trim()}:${version}`, () => listCustomers(q));

  return (
    <>
      <PageHeader title="Customers">
        <button type="button" onClick={() => setCreating(true)} className="btn-primary">
          <PlusIcon className="size-4" />
          New customer
        </button>
      </PageHeader>

      <div className="relative mb-4 max-w-md">
        <MagnifyingGlassIcon className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-neutral-400" />
        <input
          type="search"
          aria-label="Search customers"
          placeholder="Search by name or phone"
          value={q}
          maxLength={80}
          onChange={(e) => setQ(e.target.value)}
          className="input pl-9"
        />
      </div>

      {!customers && loading && <TableSkeleton columns={5} />}
      {customers?.length === 0 && <Empty>{q ? "Nobody matches that search." : "No customers yet."}</Empty>}
      {customers && customers.length > 0 && (
        <div className={`card overflow-x-auto transition-opacity ${loading ? "opacity-60" : ""}`}>
          <table className="w-full min-w-[640px] text-left">
            <thead className="border-b border-neutral-200 text-xs text-neutral-500">
              <tr>
                <th className="px-4 py-3 font-medium">Name</th>
                <th className="px-4 py-3 font-medium">Phone</th>
                <th className="px-4 py-3 font-medium">Language</th>
                <th className="px-4 py-3 font-medium">Marketing</th>
                <th className="px-4 py-3 font-medium">Updated</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100">
              {customers.map((c) => (
                <tr key={c.id} onClick={() => router.push(`/customers/${c.id}`)} className="cursor-pointer hover:bg-neutral-50">
                  <td className="px-4 py-3">
                    <Link href={`/customers/${c.id}`} className="font-medium hover:underline">
                      {c.full_name}
                    </Link>
                    {c.email && <div className="text-xs text-neutral-500">{c.email}</div>}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap tabular-nums">{c.phone}</td>
                  <td className="px-4 py-3">
                    {c.language && LANGUAGE_NAMES[c.language]}
                    {c.script && <span className="text-neutral-500"> ({c.script})</span>}
                  </td>
                  <td className="px-4 py-3">
                    {c.marketing_consent_at && (
                      <span className="inline-flex items-center gap-1 text-primary-700">
                        <CheckCircleIcon className="size-4" />
                        Consented
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-neutral-500">{formatDate(c.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {creating && (
        <Sheet title="New customer" onClose={() => setCreating(false)}>
          <CustomerForm
            customer={null}
            onSaved={() => {
              setCreating(false);
              setVersion((v) => v + 1);
            }}
          />
        </Sheet>
      )}
    </>
  );
}

const text = (value: FormDataEntryValue | null) => (typeof value === "string" && value.trim() ? value.trim() : null);

export function CustomerForm({ customer, onSaved }: { customer: Customer | null; onSaved: () => void }) {
  const report = useReport();
  const [busy, setBusy] = useState(false);
  const consentedAt = customer?.marketing_consent_at ?? null;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const fields: CustomerFields = {
      full_name: String(form.get("full_name")).trim(),
      // People type spaces and dashes; the API keys on E.164 ("+21620123456").
      phone: text(form.get("phone"))?.replace(/[\s\-().]/g, "") ?? null,
      email: text(form.get("email")),
      language: text(form.get("language")) as CustomerFields["language"],
      script: text(form.get("script")) as CustomerFields["script"],
      source: text(form.get("source")),
      notes: text(form.get("notes")),
      // The consent keeps the date it was first given; ticking it again does not move it.
      marketing_consent_at: form.get("consent") ? (consentedAt ?? new Date().toISOString()) : null,
    };
    setBusy(true);
    try {
      if (!customer) await createCustomer(fields);
      else {
        const changes = changedFields<CustomerFields>(customer, fields);
        if (Object.keys(changes).length > 0) await changeCustomer(customer.id, changes);
      }
      onSaved();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  const c = customer;
  return (
    <form onSubmit={submit} className="grid grid-cols-2 gap-4">
      <Field label="Full name" className="col-span-2">
        <input name="full_name" required maxLength={120} defaultValue={c?.full_name} className="input" />
      </Field>
      <Field label="Phone (WhatsApp)">
        <input
          name="phone"
          type="tel"
          defaultValue={c?.phone ?? ""}
          placeholder="+216 20 123 456"
          pattern="\+[1-9][\d\s\-().]{6,20}"
          title="Start with + and the country code, for example +216 20 123 456."
          className="input tabular-nums"
        />
      </Field>
      <Field label="Email">
        <input name="email" type="email" maxLength={200} defaultValue={c?.email ?? ""} className="input" />
      </Field>
      <Field label="Language">
        <select name="language" defaultValue={c?.language ?? ""} className="input">
          <option value="">Not known</option>
          {LANGUAGES.map((l) => (
            <option key={l} value={l}>
              {LANGUAGE_NAMES[l]}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Writes in">
        <select name="script" defaultValue={c?.script ?? ""} className="input">
          <option value="">Not known</option>
          {SCRIPTS.map((s) => (
            <option key={s} value={s}>
              {SCRIPT_NAMES[s]}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Source" className="col-span-2">
        <input name="source" maxLength={80} defaultValue={c?.source ?? ""} placeholder="Tayara, walk-in, referral" className="input" />
      </Field>
      <Field label="Notes" className="col-span-2">
        <textarea name="notes" rows={4} maxLength={10_000} defaultValue={c?.notes ?? ""} className="input" />
      </Field>
      <label className="col-span-2 flex items-start gap-3 rounded-lg border border-neutral-200 p-3">
        <input
          name="consent"
          type="checkbox"
          defaultChecked={consentedAt !== null}
          className="mt-0.5 size-4 accent-primary-700"
        />
        <span>
          <span className="block font-medium">Agrees to receive marketing</span>
          <span className="text-xs text-neutral-500">
            {consentedAt
              ? `Consent recorded on ${formatDate(consentedAt)}.`
              : "Only with the customer's express agreement; today's date is recorded."}
          </span>
        </span>
      </label>
      <div className="col-span-2 flex justify-end pt-2">
        <button type="submit" disabled={busy} className="btn-primary">
          {c ? "Save changes" : "Create customer"}
        </button>
      </div>
    </form>
  );
}
