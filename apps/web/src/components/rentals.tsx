"use client";

import { ArrowLeftIcon, PlusIcon } from "@heroicons/react/24/outline";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import {
  activateLease,
  ApiError,
  endLease,
  getLease,
  giveNotice,
  LEASE_STATUSES,
  leaseSchedule,
  listLeases,
  listPayments,
  METHODS,
  recordPayment,
  renewLease,
  writeLease,
  type Due,
  type Lease,
  type LeaseStatus,
  type PaymentMethod,
  type PaymentPurpose,
} from "@/lib/api";
import { formatDateTime, formatDay, formatTnd, localDay, minutesOfDay, toPrice, zonedIso } from "@/lib/format";
import { CASH_LIMIT, dueState, needsPayerId, scheduleTotals } from "@/lib/money";
import { useLoad, useReport } from "./feedback";
import { CustomerSelect, PropertySelect, useNames } from "./records";
import { Badge, Bar, Empty, Field, label, PageHeader, Sheet, Stat, TableSkeleton } from "./ui";

/** A price field's value as the API's decimal, or an error the banner shows. */
function priceOf(form: FormData, name: string, what: string): string {
  const price = toPrice(String(form.get(name) ?? ""));
  if (!price) throw new ApiError(`Enter the ${what} in TND, with at most 3 decimals.`, 422, null);
  return price;
}

export function RentalsScreen() {
  const router = useRouter();
  const [status, setStatus] = useState<LeaseStatus | "">("");
  const [creating, setCreating] = useState(false);
  const { data: leases, loading } = useLoad(`leases:${status}`, () => listLeases(status));
  const names = useNames(
    (leases ?? []).map((l) => l.tenant_id),
    (leases ?? []).map((l) => l.property_id),
  );

  return (
    <>
      <PageHeader title="Rentals">
        <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value as LeaseStatus | "")} className="input w-auto">
          <option value="">Every lease</option>
          {LEASE_STATUSES.map((s) => (
            <option key={s} value={s}>
              {label(s)}
            </option>
          ))}
        </select>
        <button type="button" onClick={() => setCreating(true)} className="btn-primary">
          <PlusIcon className="size-4" />
          New lease
        </button>
      </PageHeader>
      {!leases && <TableSkeleton columns={5} />}
      {leases?.length === 0 && <Empty>No leases yet. Write one for a property to let.</Empty>}
      {leases && leases.length > 0 && (
        <div className={`card overflow-x-auto transition-opacity ${loading ? "opacity-60" : ""}`}>
          <table className="w-full min-w-[720px] text-left">
            <thead className="border-b border-neutral-200 text-xs text-neutral-500">
              <tr>
                <th className="px-4 py-3 font-medium">Property</th>
                <th className="px-4 py-3 font-medium">Tenant</th>
                <th className="px-4 py-3 font-medium">Term</th>
                <th className="px-4 py-3 text-right font-medium">Rent</th>
                <th className="px-4 py-3 font-medium">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100">
              {leases.map((l) => (
                <tr key={l.id} onClick={() => router.push(`/rentals/${l.id}`)} className="cursor-pointer hover:bg-neutral-50">
                  <td className="px-4 py-3 font-medium">
                    <Link href={`/rentals/${l.id}`} onClick={(e) => e.stopPropagation()}>
                      {names.property(l.property_id)}
                    </Link>
                  </td>
                  <td className="px-4 py-3">{names.customer(l.tenant_id)}</td>
                  <td className="px-4 py-3 whitespace-nowrap text-neutral-600">
                    {formatDay(l.starts_on)} to {formatDay(l.ends_on)}
                  </td>
                  <td className="px-4 py-3 text-right whitespace-nowrap tabular-nums">{formatTnd(l.monthly_rent)}</td>
                  <td className="px-4 py-3">
                    <Badge value={l.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {creating && (
        <Sheet title="New lease" onClose={() => setCreating(false)}>
          <LeaseForm onSaved={(lease) => router.push(`/rentals/${lease.id}`)} />
        </Sheet>
      )}
    </>
  );
}

function LeaseForm({ onSaved }: { onSaved: (lease: Lease) => void }) {
  const report = useReport();
  const [busy, setBusy] = useState(false);
  const [rent, setRent] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      const rate = String(form.get("management_fee_rate")).trim();
      onSaved(
        await writeLease({
          property_id: String(form.get("property_id")),
          tenant_id: String(form.get("tenant_id")),
          owner_id: String(form.get("owner_id")) || null,
          starts_on: String(form.get("starts_on")),
          ends_on: String(form.get("ends_on")),
          monthly_rent: priceOf(form, "monthly_rent", "monthly rent"),
          deposit: toPrice(String(form.get("deposit"))) ?? "0",
          payment_day: Number(form.get("payment_day")),
          management_fee_rate: rate ? rate.replace(",", ".") : null,
        }),
      );
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-2 gap-4">
      <Field label="Property" className="col-span-2">
        <PropertySelect name="property_id" deal="rent" onChange={(p) => p && setRent(p.price)} />
      </Field>
      <Field label="Tenant" className="col-span-2">
        <CustomerSelect name="tenant_id" />
      </Field>
      <Field label="Owner" className="col-span-2">
        <CustomerSelect name="owner_id" required={false} />
      </Field>
      <Field label="Starts on">
        <input name="starts_on" type="date" required className="input" />
      </Field>
      <Field label="Ends on (last day)">
        <input name="ends_on" type="date" required className="input" />
      </Field>
      <Field label="Monthly rent (TND)">
        <input name="monthly_rent" required inputMode="decimal" value={rent} onChange={(e) => setRent(e.target.value)} className="input tabular-nums" />
      </Field>
      <Field label="Deposit (TND)">
        <input name="deposit" inputMode="decimal" placeholder="0" className="input tabular-nums" />
      </Field>
      <Field label="Rent due on day">
        <input name="payment_day" type="number" min={1} max={31} defaultValue={1} required className="input" />
      </Field>
      <Field label="Management fee (%)">
        <input name="management_fee_rate" inputMode="decimal" placeholder="Agency rate" className="input tabular-nums" />
      </Field>
      <p className="col-span-2 text-xs text-neutral-500">The lease starts as a draft; activate it to write the rent schedule.</p>
      <button type="submit" disabled={busy} className="btn-primary col-span-2">
        Write lease
      </button>
    </form>
  );
}

type Paying = { purpose: PaymentPurpose; due?: Due } | null;

export function LeaseScreen({ id }: { id: string }) {
  const report = useReport();
  const [version, setVersion] = useState(0);
  const [paying, setPaying] = useState<Paying>(null);
  const [acting, setActing] = useState<"notice" | "renew" | null>(null);
  const [busy, setBusy] = useState(false);
  const { data: lease, failed } = useLoad(`lease:${id}:${version}`, () => getLease(id));
  const { data: schedule } = useLoad(`schedule:${id}:${version}`, () => leaseSchedule(id));
  const { data: payments } = useLoad(`payments:${id}:${version}`, () => listPayments({ lease_id: id }));
  const names = useNames(lease ? [lease.tenant_id, lease.owner_id] : [], lease ? [lease.property_id] : []);
  const router = useRouter();

  async function run(action: () => Promise<Lease>) {
    setBusy(true);
    try {
      const result = await action();
      setActing(null);
      if (result.id !== id) router.push(`/rentals/${result.id}`);
      else setVersion((v) => v + 1);
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  if (!lease) {
    if (failed) return <Empty>This lease could not be loaded.</Empty>;
    return <TableSkeleton columns={4} rows={8} />;
  }
  const live = lease.status === "active" || lease.status === "ending";
  const totals = scheduleTotals(schedule ?? []);
  const details: [string, string][] = [
    ["Tenant", names.customer(lease.tenant_id)],
    ["Owner", names.customer(lease.owner_id)],
    ["Term", `${formatDay(lease.starts_on)} to ${formatDay(lease.ends_on)}`],
    ["Monthly rent", formatTnd(lease.monthly_rent)],
    ["Rent due on day", String(lease.payment_day)],
    ["Deposit", `${formatTnd(lease.deposit)} (${formatTnd(lease.deposit_held)} held)`],
    ["Management fee", `${Number(lease.management_fee_rate)}%`],
  ];
  if (lease.notice_on) details.push(["Notice given", formatDay(lease.notice_on)]);

  return (
    <>
      <Link href="/rentals" className="mb-3 inline-flex items-center gap-1 text-neutral-600 hover:text-neutral-900">
        <ArrowLeftIcon className="size-4" />
        Rentals
      </Link>
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">{names.property(lease.property_id)}</h1>
        <Badge value={lease.status} />
        <div className="ml-auto flex flex-wrap gap-2">
          {lease.status === "draft" && (
            <button type="button" disabled={busy} onClick={() => void run(() => activateLease(id))} className="btn-primary">
              Activate
            </button>
          )}
          {live && (
            <>
              <button type="button" disabled={busy} onClick={() => setPaying({ purpose: "deposit" })} className="btn-ghost border border-neutral-200">
                Record deposit
              </button>
              <button type="button" disabled={busy} onClick={() => setActing("renew")} className="btn-ghost border border-neutral-200">
                Renew
              </button>
              {lease.status === "active" && (
                <button type="button" disabled={busy} onClick={() => setActing("notice")} className="btn-ghost border border-neutral-200">
                  Give notice
                </button>
              )}
              <button type="button" disabled={busy} onClick={() => void run(() => endLease(id))} className="btn-ghost text-red-700">
                End lease
              </button>
            </>
          )}
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[20rem_1fr]">
        <section className="card h-fit p-4" aria-label="Terms">
          <dl className="space-y-3">
            {details.map(([name, value]) => (
              <div key={name}>
                <dt className="text-xs text-neutral-500">{name}</dt>
                <dd className="tabular-nums">{value}</dd>
              </div>
            ))}
          </dl>
        </section>

        <div className="min-w-0 space-y-6">
          {schedule && schedule.length > 0 && (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Stat name="Rent in the lease" value={formatTnd(totals.amount)} />
              <Stat name="Paid" value={formatTnd(totals.paid)} />
              <Stat name="Outstanding" value={formatTnd(totals.outstanding)} />
              <Stat name="Overdue" value={formatTnd(totals.overdue)} tone={totals.overdue > 0 ? "text-red-700" : ""} />
            </div>
          )}
          <section className="card overflow-x-auto" aria-label="Rent schedule">
            <h2 className="border-b border-neutral-200 px-4 py-3 font-semibold">Rent schedule</h2>
            {!schedule && <div className="space-y-3 p-4"><Bar className="h-4 w-full" /><Bar className="h-4 w-2/3" /></div>}
            {schedule?.length === 0 && (
              <p className="px-4 py-8 text-center text-neutral-500">
                {lease.status === "draft" ? "Activate the lease to write its rent schedule." : "No rent lines."}
              </p>
            )}
            {schedule && schedule.length > 0 && (
              <table className="w-full min-w-[640px] text-left">
                <thead className="border-b border-neutral-200 text-xs text-neutral-500">
                  <tr>
                    <th className="px-4 py-2 font-medium">Period</th>
                    <th className="px-4 py-2 font-medium">Due</th>
                    <th className="px-4 py-2 text-right font-medium">Amount</th>
                    <th className="px-4 py-2 text-right font-medium">Paid</th>
                    <th className="px-4 py-2 font-medium">Status</th>
                    <th className="px-4 py-2" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100">
                  {schedule.map((due) => {
                    const state = dueState(due);
                    return (
                      <tr key={due.id}>
                        <td className="px-4 py-2 whitespace-nowrap">
                          {formatDay(due.period_start)} to {formatDay(due.period_end)}
                        </td>
                        <td className="px-4 py-2 whitespace-nowrap">{formatDay(due.due_on)}</td>
                        <td className="px-4 py-2 text-right whitespace-nowrap tabular-nums">{formatTnd(due.amount)}</td>
                        <td className="px-4 py-2 text-right whitespace-nowrap tabular-nums">{formatTnd(due.paid)}</td>
                        <td className="px-4 py-2">
                          <Badge value={state} />
                        </td>
                        <td className="px-4 py-2 text-right">
                          {state !== "paid" && (
                            <button type="button" onClick={() => setPaying({ purpose: "rent", due })} className="btn-ghost py-1 text-primary-700">
                              Record payment
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </section>

          <section className="card" aria-label="Payments">
            <h2 className="border-b border-neutral-200 px-4 py-3 font-semibold">Payments</h2>
            <ul className="divide-y divide-neutral-100">
              {!payments && <li className="p-4"><Bar className="h-4 w-48" /></li>}
              {payments?.length === 0 && <li className="px-4 py-8 text-center text-neutral-500">No payments recorded yet.</li>}
              {payments?.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
                  <span className="min-w-0 flex-1">
                    <span className="block font-medium">
                      {label(p.purpose)}, {label(p.method)}
                    </span>
                    <span className="block text-xs text-neutral-500">
                      {formatDateTime(p.paid_at)}
                      {p.reference && `, ref. ${p.reference}`}
                      {p.payer_name && `, paid by ${p.payer_name} (${p.payer_document})`}
                    </span>
                  </span>
                  {p.cash_over_limit && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">Cash declared</span>}
                  <span className="font-medium whitespace-nowrap tabular-nums">{formatTnd(p.amount)}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      </div>

      {paying && (
        <Sheet title={paying.due ? `Rent for ${formatDay(paying.due.period_start)}` : label(paying.purpose)} onClose={() => setPaying(null)}>
          <PaymentForm
            lease={lease}
            paying={paying}
            onSaved={() => {
              setPaying(null);
              setVersion((v) => v + 1);
            }}
          />
        </Sheet>
      )}
      {acting === "notice" && (
        <Sheet title="Give notice" onClose={() => setActing(null)}>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const on = String(new FormData(e.currentTarget).get("notice_on"));
              void run(() => giveNotice(id, on));
            }}
            className="space-y-4"
          >
            <Field label="Notice given on">
              <input name="notice_on" type="date" required defaultValue={localDay(new Date())} className="input" />
            </Field>
            <button type="submit" disabled={busy} className="btn-primary w-full">
              Record notice
            </button>
          </form>
        </Sheet>
      )}
      {acting === "renew" && (
        <Sheet title="Renew lease" onClose={() => setActing(null)}>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const form = new FormData(e.currentTarget);
              const typed = String(form.get("monthly_rent")).trim();
              const rent = typed ? toPrice(typed) : null;
              if (typed && !rent) return report(new ApiError("Enter the new rent in TND, with at most 3 decimals.", 422, null));
              void run(() => renewLease(id, String(form.get("ends_on")), rent));
            }}
            className="space-y-4"
          >
            <p className="text-neutral-600">The new lease runs on from {formatDay(lease.ends_on)} and goes live at once.</p>
            <Field label="New end date">
              <input name="ends_on" type="date" required min={lease.ends_on} className="input" />
            </Field>
            <Field label="New monthly rent (TND)">
              <input name="monthly_rent" inputMode="decimal" placeholder={`Unchanged: ${formatTnd(lease.monthly_rent)}`} className="input tabular-nums" />
            </Field>
            <button type="submit" disabled={busy} className="btn-primary w-full">
              Renew
            </button>
          </form>
        </Sheet>
      )}
    </>
  );
}

function PaymentForm({ lease, paying, onSaved }: { lease: Lease; paying: NonNullable<Paying>; onSaved: () => void }) {
  const report = useReport();
  const [busy, setBusy] = useState(false);
  const [method, setMethod] = useState<PaymentMethod>("transfer");
  const [amount, setAmount] = useState(paying.due?.outstanding ?? (paying.purpose === "deposit" ? lease.deposit : ""));
  const now = new Date();
  const askPayer = needsPayerId(method, toPrice(amount));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim() || null;
    setBusy(true);
    try {
      await recordPayment({
        purpose: paying.purpose,
        amount: priceOf(form, "amount", "amount"),
        method,
        paid_at: zonedIso(String(form.get("day")), String(form.get("time"))),
        reference: text("reference"),
        lease_id: lease.id,
        rent_due_id: paying.due?.id ?? null,
        payer_id: lease.tenant_id,
        payer_name: askPayer ? text("payer_name") : null,
        payer_document: askPayer ? text("payer_document") : null,
        note: text("note"),
      });
      onSaved();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  const minutes = minutesOfDay(now);
  return (
    <form onSubmit={submit} className="grid grid-cols-2 gap-4">
      {paying.due && (
        <p className="col-span-2 text-neutral-600">
          {formatTnd(paying.due.outstanding)} outstanding of {formatTnd(paying.due.amount)}, due {formatDay(paying.due.due_on)}.
        </p>
      )}
      <Field label="Amount (TND)">
        <input name="amount" required inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} className="input tabular-nums" />
      </Field>
      <Field label="Method">
        <select value={method} onChange={(e) => setMethod(e.target.value as PaymentMethod)} className="input">
          {METHODS.map((m) => (
            <option key={m} value={m}>
              {m === "d17" ? "D17" : label(m)}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Paid on">
        <input name="day" type="date" required defaultValue={localDay(now)} className="input" />
      </Field>
      <Field label="At">
        <input
          name="time"
          type="time"
          required
          defaultValue={`${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`}
          className="input"
        />
      </Field>
      {askPayer && (
        <div className="col-span-2 grid grid-cols-2 gap-4 rounded-lg bg-amber-50 p-3">
          <p className="col-span-2 text-amber-900">
            Cash above {formatTnd(CASH_LIMIT)} must be declared with the payer&apos;s name and ID number, as written on their ID
            (2026 Finance Law).
          </p>
          <Field label="Payer's full name">
            <input name="payer_name" required minLength={2} maxLength={120} className="input" />
          </Field>
          <Field label="ID number (CIN or passport)">
            <input name="payer_document" required minLength={4} maxLength={40} className="input" />
          </Field>
        </div>
      )}
      <Field label="Reference (cheque or transfer number)" className="col-span-2">
        <input name="reference" maxLength={120} className="input" />
      </Field>
      <Field label="Note" className="col-span-2">
        <textarea name="note" rows={2} maxLength={2000} className="input" />
      </Field>
      <button type="submit" disabled={busy} className="btn-primary col-span-2">
        Record payment
      </button>
    </form>
  );
}
