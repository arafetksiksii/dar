"use client";

import { ArrowDownTrayIcon, PlusIcon } from "@heroicons/react/24/outline";
import Link from "next/link";
import { useState, type FormEvent, type ReactNode } from "react";
import {
  addProcessor,
  ApiError,
  changedFields,
  changeProcessor,
  CONSENT_CHANNELS,
  CONSENT_PURPOSES,
  eraseCustomer,
  exportProcessors,
  IDENTITY_DOCUMENTS,
  listConsents,
  listKyc,
  listProcessors,
  listSales,
  listSuspicions,
  previewErasure,
  raiseSuspicion,
  recordConsent,
  recordKyc,
  removeProcessor,
  rescreen,
  reviewSuspicion,
  SUSPICION_STATUSES,
  type ConsentAction,
  type ConsentChannel,
  type ConsentPurpose,
  type Customer,
  type IdentityDocument,
  type Kyc,
  type Processor,
  type ProcessorFields,
  type Suspicion,
  type SuspicionStatus,
} from "@/lib/api";
import { currentConsent, fromInputValue, readOwners, toInputValue } from "@/lib/compliance";
import { formatDate, formatDateTime, formatDay } from "@/lib/format";
import { useLoad, useReport } from "./feedback";
import { memberName, useMembers, useNames } from "./records";
import { useSession } from "./session";
import { Badge, Bar, Empty, Field, label, PageHeader, Sheet, TableSkeleton, Tabs } from "./ui";

const TABS = [
  { href: "/compliance", name: "KYC and screening" },
  { href: "/compliance/suspicions", name: "Suspicions" },
  { href: "/compliance/providers", name: "Foreign providers" },
];

const DOCUMENT_NAMES: Record<IdentityDocument, string> = {
  cin: "CIN",
  passport: "Passport",
  residence_permit: "Residence permit",
  company_registration: "Company registration (RNE)",
};

/** Runs one change with the busy flag up, reporting a failure; resolves true when it worked. */
function useRun() {
  const report = useReport();
  const [busy, setBusy] = useState(false);
  async function run(action: () => Promise<unknown>): Promise<boolean> {
    setBusy(true);
    try {
      await action();
      return true;
    } catch (error) {
      report(error);
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { busy, run };
}

function RowsSkeleton({ rows = 2 }: { rows?: number }) {
  return Array.from({ length: rows }, (_, row) => (
    <li key={row} className="space-y-2 px-4 py-3">
      <Bar className={`h-4 ${row % 2 ? "w-40" : "w-56"}`} />
      <Bar className="h-3 w-72 max-w-full" />
    </li>
  ));
}

// The customer page: the consent ledger and erasure.

export function ConsentLedger(props: { customerId: string; erased: boolean; onRecorded: () => void }) {
  const { customerId, erased } = props;
  const [version, setVersion] = useState(0);
  const [recording, setRecording] = useState(false);
  const { data: events } = useLoad(`consents:${customerId}:${version}`, () => listConsents(customerId));
  const members = useMembers();
  const now = currentConsent(events ?? []);

  return (
    <section className="card" aria-label="Consent">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-200 px-4 py-3">
        <h2 className="font-semibold">Consent</h2>
        {!erased && (
          <button type="button" onClick={() => setRecording(true)} className="btn-ghost py-1.5">
            Record consent
          </button>
        )}
      </header>
      {events && (
        <dl className="grid gap-3 border-b border-neutral-200 px-4 py-3 sm:grid-cols-2">
          {CONSENT_PURPOSES.map((purpose) => {
            const last = now[purpose];
            return (
              <div key={purpose}>
                <dt className="text-xs text-neutral-500">{label(purpose)}</dt>
                <dd className="flex items-center gap-2">
                  {last ? (
                    <>
                      <Badge value={last.action} /> on {formatDate(last.at)}
                    </>
                  ) : (
                    <span className="text-neutral-400">Never recorded</span>
                  )}
                </dd>
              </div>
            );
          })}
        </dl>
      )}
      <ul className="divide-y divide-neutral-100">
        {!events && <RowsSkeleton />}
        {events?.length === 0 && <li className="px-4 py-6 text-center text-neutral-500">No consent recorded yet.</li>}
        {events?.toReversed().map((e) => (
          <li key={e.id} className="space-y-1 px-4 py-3">
            <p className="flex flex-wrap items-center gap-2">
              <Badge value={e.action} />
              <span className="font-medium">{label(e.purpose)}</span>
              <span className="text-xs text-neutral-500">
                {label(e.channel)}, {formatDateTime(e.at)}, recorded by {e.recorded_by ? memberName(members, e.recorded_by) : "the customer"}
              </span>
            </p>
            <p className="break-words">
              <span className="text-neutral-500">Evidence: </span>
              {e.evidence}
            </p>
            {e.wording_shown && (
              <blockquote className="border-l-2 border-neutral-200 pl-3 whitespace-pre-wrap text-neutral-600">{e.wording_shown}</blockquote>
            )}
          </li>
        ))}
      </ul>
      {recording && (
        <Sheet title="Record consent" onClose={() => setRecording(false)}>
          <ConsentForm
            customerId={customerId}
            onSaved={() => {
              setRecording(false);
              setVersion((v) => v + 1);
              props.onRecorded();
            }}
          />
        </Sheet>
      )}
    </section>
  );
}

function ConsentForm({ customerId, onSaved }: { customerId: string; onSaved: () => void }) {
  const { busy, run } = useRun();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const wording = String(form.get("wording_shown")).trim();
    const saved = await run(() =>
      recordConsent(customerId, {
        purpose: form.get("purpose") as ConsentPurpose,
        action: form.get("action") as ConsentAction,
        channel: form.get("channel") as ConsentChannel,
        evidence: String(form.get("evidence")).trim(),
        at: fromInputValue(String(form.get("at"))),
        wording_shown: wording || null,
      }),
    );
    if (saved) onSaved();
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-2 gap-4">
      <Field label="Purpose">
        <select name="purpose" defaultValue="marketing" className="input">
          {CONSENT_PURPOSES.map((p) => (
            <option key={p} value={p}>
              {label(p)}
            </option>
          ))}
        </select>
      </Field>
      <Field label="The customer">
        <select name="action" defaultValue="granted" className="input">
          <option value="granted">Granted consent</option>
          <option value="withdrawn">Withdrew consent</option>
        </select>
      </Field>
      <Field label="Given by">
        <select name="channel" defaultValue="in_person" className="input">
          {CONSENT_CHANNELS.map((c) => (
            <option key={c} value={c}>
              {c === "whatsapp" ? "WhatsApp" : label(c)}
            </option>
          ))}
        </select>
      </Field>
      <Field label="When">
        <input name="at" type="datetime-local" required defaultValue={toInputValue(new Date())} className="input" />
      </Field>
      <Field label="Evidence" className="col-span-2">
        <input
          name="evidence"
          required
          maxLength={500}
          placeholder="Signed form reference, the message, or who heard it"
          className="input"
        />
      </Field>
      <Field label="Wording shown to the customer" className="col-span-2">
        <textarea name="wording_shown" rows={4} maxLength={2000} className="input" />
        <span className="mt-1 block text-xs text-neutral-500">The exact words they agreed to or withdrew from, as they saw them.</span>
      </Field>
      <p className="col-span-2 text-xs text-neutral-500">The ledger only grows: a mistake is put right by recording a newer event.</p>
      <button type="submit" disabled={busy} className="btn-primary col-span-2">
        Record consent
      </button>
    </form>
  );
}

export function EraseCustomer({ customer, onErased }: { customer: Customer; onErased: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className="btn-ghost text-red-700">
        Erase customer
      </button>
      {open && (
        <Sheet title="Erase customer" onClose={() => setOpen(false)}>
          <ErasurePlan
            customer={customer}
            onErased={() => {
              setOpen(false);
              onErased();
            }}
          />
        </Sheet>
      )}
    </>
  );
}

function PlanList({ title, rows }: { title: string; rows: [string, ReactNode][] }) {
  return (
    <section>
      <h3 className="mb-2 font-semibold">{title}</h3>
      <ul className="card divide-y divide-neutral-100">
        {rows.length === 0 && <li className="px-3 py-2 text-neutral-500">Nothing</li>}
        {rows.map(([name, value]) => (
          <li key={name} className="flex items-start justify-between gap-3 px-3 py-2">
            <span>{label(name)}</span>
            <span className="text-right text-neutral-600 tabular-nums">{value}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function ErasurePlan({ customer, onErased }: { customer: Customer; onErased: () => void }) {
  const { busy, run } = useRun();
  const [typed, setTyped] = useState("");
  const { data: plan, failed } = useLoad(`erasure:${customer.id}`, () => previewErasure(customer.id));
  const counted = (counts: Record<string, number>) => Object.entries(counts).filter(([, n]) => n > 0);

  if (!plan) {
    if (failed) return <p className="text-neutral-500">The erasure plan could not be loaded.</p>;
    return (
      <div className="space-y-3" aria-busy="true">
        <Bar className="h-4 w-64" />
        <Bar className="h-24 w-full" />
        <Bar className="h-24 w-full" />
      </div>
    );
  }
  const matches = typed.trim() === customer.full_name.trim();

  return (
    <div className="space-y-5">
      <p>
        Erasing <span className="font-semibold">{customer.full_name}</span> removes their personal data from Dar. It cannot be undone.
      </p>
      <PlanList title="Deleted" rows={counted(plan.delete)} />
      <PlanList title="Anonymised" rows={counted(plan.redact)} />
      <PlanList title="Kept, and why" rows={Object.entries(plan.keep)} />
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (matches) void run(() => eraseCustomer(customer.id)).then((done) => done && onErased());
        }}
        className="space-y-3 rounded-xl border border-red-200 bg-red-50 p-4"
      >
        <Field label={`Type ${customer.full_name} to confirm`}>
          <input value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" className="input" />
        </Field>
        <button type="submit" disabled={busy || !matches} className="btn-primary w-full bg-red-700 hover:bg-red-800">
          Erase for good
        </button>
      </form>
    </div>
  );
}

// AML: KYC on each party to a sale, its sanctions screenings, and suspicions.

export function KycList({ customerId, version = 0, children }: { customerId?: string; version?: number; children?: ReactNode }) {
  const { busy, run } = useRun();
  const [own, setOwn] = useState(0);
  const { data: records } = useLoad(`kyc:${customerId ?? "all"}:${version}:${own}`, () => listKyc({ customer_id: customerId }));
  const names = useNames((records ?? []).map((r) => r.customer_id), []);
  const members = useMembers();

  return (
    <section className="card" aria-label="KYC and screening">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-200 px-4 py-3">
        <h2 className="font-semibold">KYC and screening</h2>
        {children}
      </header>
      <ul className="divide-y divide-neutral-100">
        {!records && <RowsSkeleton rows={3} />}
        {records?.length === 0 && (
          <li className="px-4 py-6 text-center text-neutral-500">No KYC recorded yet. Record it for each buyer and seller before the deed.</li>
        )}
        {records?.map((r) => (
          <KycRow
            key={r.id}
            record={r}
            name={r.company_name ?? names.customer(r.customer_id)}
            recordedBy={memberName(members, r.recorded_by)}
            screenedBy={(id) => memberName(members, id)}
            busy={busy}
            onRescreen={() => void run(() => rescreen(r.id)).then((done) => done && setOwn((v) => v + 1))}
          />
        ))}
      </ul>
    </section>
  );
}

function KycRow(props: {
  record: Kyc;
  name: string;
  recordedBy: string;
  screenedBy: (id: string) => string;
  busy: boolean;
  onRescreen: () => void;
}) {
  const r = props.record;
  const latest = r.screenings.at(-1);
  return (
    <li className="space-y-2 px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <Link href={`/customers/${r.customer_id}`} className="font-medium hover:underline">
          {props.name}
        </Link>
        <span className="text-xs text-neutral-500">{label(r.party)}</span>
        {latest && <Badge value={latest.hit ? "match" : "clear"} />}
        <Link href={`/sales?sale=${r.sale_id}`} className="ml-auto text-xs text-primary-700 hover:underline">
          Open the sale
        </Link>
      </div>
      {r.pep && <p className="text-xs text-amber-800">Politically exposed person: enhanced due diligence applies.</p>}
      <p className="text-xs text-neutral-500">
        {DOCUMENT_NAMES[r.document_type]} {r.document_number}, {r.nationality}, {r.address}. Recorded by {props.recordedBy} on{" "}
        {formatDate(r.created_at)}, kept until {formatDay(r.retain_until)}.
      </p>
      {r.beneficial_owners.length > 0 && (
        <ul className="text-xs text-neutral-600">
          {r.beneficial_owners.map((o) => (
            <li key={`${o.document_type}:${o.document_number}`}>
              Owner: {o.full_name}, {o.nationality}, {DOCUMENT_NAMES[o.document_type]} {o.document_number}, {o.share_percent}%
            </li>
          ))}
        </ul>
      )}
      <ol className="space-y-1 rounded-lg bg-neutral-50 p-2 text-xs">
        {r.screenings.toReversed().map((s) => (
          <li key={s.id} className={s.hit ? "text-red-700" : "text-neutral-600"}>
            <span className="font-medium">{s.hit ? "Possible match" : "No match"}</span> on {s.lists.join(", ")} ({s.provider}),{" "}
            {formatDateTime(s.created_at)} by {props.screenedBy(s.screened_by)}. Names checked: {s.names.join(", ")}.
            {s.matches.map((m) => (
              <span key={`${m.name}:${m.list}`} className="block">
                {m.name} is on {m.list}.
              </span>
            ))}
          </li>
        ))}
        <li>
          <button type="button" disabled={props.busy} onClick={props.onRescreen} className="btn-ghost px-2 py-1 text-xs">
            Screen again
          </button>
        </li>
      </ol>
    </li>
  );
}

function SaleSelect({ name, required, onChange }: { name: string; required: boolean; onChange?: (id: string) => void }) {
  const { data: sales } = useLoad("sales:pick", listSales);
  const names = useNames(
    (sales ?? []).map((s) => s.buyer_id),
    (sales ?? []).map((s) => s.property_id),
  );
  if (!sales) return <select disabled className="input" aria-busy="true" />;
  return (
    <select name={name} required={required} defaultValue="" onChange={(e) => onChange?.(e.target.value)} className="input">
      <option value="">{required ? "Choose a sale" : "No sale"}</option>
      {sales.map((s) => (
        <option key={s.id} value={s.id}>
          {names.property(s.property_id)}, {names.customer(s.buyer_id)}
        </option>
      ))}
    </select>
  );
}

function KycForm({ onSaved }: { onSaved: () => void }) {
  const report = useReport();
  const { busy, run } = useRun();
  const { data: sales } = useLoad("sales:pick", listSales);
  const [company, setCompany] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const sale = sales?.find((s) => s.id === form.get("sale_id"));
    if (!sale) return;
    const party = form.get("party") === "seller" ? "seller" : "buyer";
    const owners = company ? readOwners(String(form.get("owners"))) : { owners: [] };
    if ("error" in owners) return report(new ApiError(owners.error, 422, null));
    const saved = await run(() =>
      recordKyc({
        sale_id: sale.id,
        customer_id: party === "seller" ? sale.seller_id : sale.buyer_id,
        party,
        document_type: form.get("document_type") as IdentityDocument,
        document_number: String(form.get("document_number")).trim(),
        nationality: String(form.get("nationality")).trim().toUpperCase(),
        address: String(form.get("address")).trim(),
        is_company: company,
        company_name: company ? String(form.get("company_name")).trim() : null,
        beneficial_owners: owners.owners,
        pep: form.get("pep") === "on",
      }),
    );
    if (saved) onSaved();
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-2 gap-4">
      <Field label="Sale" className="col-span-2">
        <SaleSelect name="sale_id" required />
      </Field>
      <Field label="Party">
        <select name="party" defaultValue="buyer" className="input">
          <option value="buyer">Buyer</option>
          <option value="seller">Seller</option>
        </select>
      </Field>
      <Field label="Nationality (country code)">
        <input
          name="nationality"
          required
          maxLength={2}
          pattern="[A-Za-z]{2}"
          title="Two letters, such as TN."
          defaultValue="TN"
          className="input uppercase"
        />
      </Field>
      <Field label="Identity document">
        <select name="document_type" defaultValue="cin" className="input">
          {IDENTITY_DOCUMENTS.map((d) => (
            <option key={d} value={d}>
              {DOCUMENT_NAMES[d]}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Document number">
        <input name="document_number" required minLength={3} maxLength={40} className="input tabular-nums" />
      </Field>
      <Field label="Address" className="col-span-2">
        <textarea name="address" required minLength={3} maxLength={500} rows={2} className="input" />
      </Field>
      <label className="col-span-2 flex items-center gap-2">
        <input type="checkbox" checked={company} onChange={(e) => setCompany(e.target.checked)} />
        This party is a company
      </label>
      {company && (
        <>
          <Field label="Company name" className="col-span-2">
            <input name="company_name" required maxLength={200} className="input" />
          </Field>
          <Field label="Beneficial owners, one a line" className="col-span-2">
            <textarea
              name="owners"
              required
              rows={3}
              placeholder="Sami Ben Ali, TN, cin, 01234567, 60"
              className="input font-mono text-[13px]"
            />
            <span className="mt-1 block text-xs text-neutral-500">
              Name, nationality, document ({IDENTITY_DOCUMENTS.join(", ")}), number, share in %.
            </span>
          </Field>
        </>
      )}
      <label className="col-span-2 flex items-center gap-2">
        <input type="checkbox" name="pep" />
        Politically exposed person (or a family member or close associate of one)
      </label>
      <p className="col-span-2 text-xs text-neutral-500">
        Saving screens the party and every beneficial owner against the sanctions lists. Records are kept for 10 years.
      </p>
      <button type="submit" disabled={busy || !sales} className="btn-primary col-span-2">
        Record and screen
      </button>
    </form>
  );
}

export function SuspicionButton({ customerId }: { customerId?: string }) {
  const { busy, run } = useRun();
  const [open, setOpen] = useState(false);
  const [raised, setRaised] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const done = await run(() =>
      raiseSuspicion({
        sale_id: String(form.get("sale_id") ?? "") || null,
        customer_id: customerId ?? null,
        reason: String(form.get("reason")).trim(),
      }),
    );
    if (done) setRaised(true);
  }

  const close = () => {
    setOpen(false);
    setRaised(false);
  };
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className="btn-ghost border border-neutral-200 py-1.5">
        Raise a suspicion
      </button>
      {open && (
        <Sheet title="Raise a suspicion" onClose={close}>
          {raised ? (
            <div className="space-y-4">
              <p>Raised. An owner, a manager or the compliance officer will review it.</p>
              <button type="button" onClick={close} className="btn-primary">
                Close
              </button>
            </div>
          ) : (
            <form onSubmit={submit} className="space-y-4">
              <Field label={customerId ? "Sale (optional)" : "Sale"}>
                <SaleSelect name="sale_id" required={!customerId} />
              </Field>
              <Field label="What looks wrong">
                <textarea name="reason" required minLength={10} maxLength={5000} rows={6} className="input" />
              </Field>
              <p className="text-xs text-neutral-500">Never tell the customer a suspicion was raised. Only reviewers read the register.</p>
              <button type="submit" disabled={busy} className="btn-primary w-full">
                Raise suspicion
              </button>
            </form>
          )}
        </Sheet>
      )}
    </>
  );
}

export function ComplianceScreen() {
  const [version, setVersion] = useState(0);
  const [adding, setAdding] = useState(false);
  return (
    <>
      <PageHeader title="Compliance">
        <SuspicionButton />
        <button type="button" onClick={() => setAdding(true)} className="btn-primary">
          <PlusIcon className="size-4" />
          Record KYC
        </button>
      </PageHeader>
      <Tabs tabs={TABS} current="/compliance" />
      <KycList version={version} />
      {adding && (
        <Sheet title="Record KYC" onClose={() => setAdding(false)}>
          <KycForm
            onSaved={() => {
              setAdding(false);
              setVersion((v) => v + 1);
            }}
          />
        </Sheet>
      )}
    </>
  );
}

const NOT_A_REVIEWER = 403;

export function SuspicionsScreen() {
  const [version, setVersion] = useState(0);
  const [status, setStatus] = useState<SuspicionStatus | "">("open");
  const [reviewing, setReviewing] = useState<Suspicion | null>(null);
  // A member who may not read the register sees why, rather than a failure banner.
  const { data } = useLoad(`suspicions:${status}:${version}`, () =>
    listSuspicions(status).catch((error: unknown) => {
      if (error instanceof ApiError && error.status === NOT_A_REVIEWER) return null;
      throw error;
    }),
  );
  const names = useNames((data ?? []).flatMap((s) => (s.customer_id ? [s.customer_id] : [])), []);
  const members = useMembers();

  return (
    <>
      <PageHeader title="Compliance">
        <SuspicionButton />
      </PageHeader>
      <Tabs tabs={TABS} current="/compliance/suspicions" />
      {data === null ? (
        <Empty>Only an owner, a manager or the compliance officer reads the suspicion register.</Empty>
      ) : (
        <>
          <div className="mb-3 flex justify-end">
            <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value as SuspicionStatus | "")} className="input w-auto py-1.5">
              <option value="">Every status</option>
              {SUSPICION_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {label(s)}
                </option>
              ))}
            </select>
          </div>
          {!data && <TableSkeleton columns={4} />}
          {data?.length === 0 && <Empty>No suspicions here.</Empty>}
          {data && data.length > 0 && (
            <ul className="card divide-y divide-neutral-100">
              {data.map((s) => (
                <li key={s.id} className="flex flex-wrap items-start gap-3 px-4 py-3">
                  <div className="min-w-0 flex-1 space-y-1">
                    <p className="flex flex-wrap items-center gap-2">
                      <Badge value={s.status} />
                      {s.customer_id && (
                        <Link href={`/customers/${s.customer_id}`} className="font-medium hover:underline">
                          {names.customer(s.customer_id)}
                        </Link>
                      )}
                      {s.sale_id && (
                        <Link href={`/sales?sale=${s.sale_id}`} className="text-xs text-primary-700 hover:underline">
                          Open the sale
                        </Link>
                      )}
                    </p>
                    <p className="break-words whitespace-pre-wrap">{s.reason}</p>
                    <p className="text-xs text-neutral-500">
                      Raised by {memberName(members, s.raised_by)} on {formatDate(s.created_at)}
                      {s.reviewed_by && `, reviewed by ${memberName(members, s.reviewed_by)}`}
                      {s.reported_to_ctaf_at && `, reported to the CTAF on ${formatDateTime(s.reported_to_ctaf_at)}`}.
                    </p>
                  </div>
                  <button type="button" onClick={() => setReviewing(s)} className="btn-ghost border border-neutral-200 py-1.5">
                    Review
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {reviewing && (
        <Sheet title="Review suspicion" onClose={() => setReviewing(null)}>
          <ReviewForm
            suspicion={reviewing}
            onSaved={() => {
              setReviewing(null);
              setVersion((v) => v + 1);
            }}
          />
        </Sheet>
      )}
    </>
  );
}

function ReviewForm({ suspicion, onSaved }: { suspicion: Suspicion; onSaved: () => void }) {
  const { busy, run } = useRun();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const reported = String(form.get("reported_to_ctaf_at"));
    const saved = await run(() =>
      reviewSuspicion(suspicion.id, {
        status: form.get("status") as SuspicionStatus,
        reported_to_ctaf_at: reported ? fromInputValue(reported) : null,
      }),
    );
    if (saved) onSaved();
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <p className="break-words whitespace-pre-wrap">{suspicion.reason}</p>
      <Field label="Status">
        <select name="status" defaultValue={suspicion.status} className="input">
          {SUSPICION_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s === "reported" ? "Reported to the CTAF" : label(s)}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Reported to the CTAF on">
        <input
          name="reported_to_ctaf_at"
          type="datetime-local"
          defaultValue={suspicion.reported_to_ctaf_at ? toInputValue(new Date(suspicion.reported_to_ctaf_at)) : ""}
          className="input"
        />
        <span className="mt-1 block text-xs text-neutral-500">Filing is done by a person with the CTAF; record here when it was sent.</span>
      </Field>
      <button type="submit" disabled={busy} className="btn-primary w-full">
        Save review
      </button>
    </form>
  );
}

// The register of foreign providers personal data is sent to (Law 2004-63 Art. 52).

async function downloadRegister() {
  const url = URL.createObjectURL(new Blob([await exportProcessors()], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "foreign-processors.csv";
  link.click();
  URL.revokeObjectURL(url);
}

export function ProvidersScreen() {
  const { agency } = useSession();
  const owner = agency.role === "owner";
  const { busy, run } = useRun();
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState<Processor | "new" | null>(null);
  const { data: providers } = useLoad(`processors:${version}`, listProcessors);
  const reload = () => setVersion((v) => v + 1);

  function remove(p: Processor) {
    if (!window.confirm(`Remove ${p.name} from the register?`)) return;
    void run(() => removeProcessor(p.id)).then((done) => done && reload());
  }

  return (
    <>
      <PageHeader title="Compliance">
        <button type="button" disabled={busy} onClick={() => void run(downloadRegister)} className="btn-ghost border border-neutral-200">
          <ArrowDownTrayIcon className="size-4" />
          Download CSV
        </button>
        {owner && (
          <button type="button" onClick={() => setEditing("new")} className="btn-primary">
            <PlusIcon className="size-4" />
            Add provider
          </button>
        )}
      </PageHeader>
      <Tabs tabs={TABS} current="/compliance/providers" />
      <p className="mb-3 text-neutral-600">
        Every provider outside Tunisia that receives personal data. Each is a transfer the INPDP must authorise.
        {!owner && " Only an owner can change the register."}
      </p>
      {!providers && <TableSkeleton columns={4} />}
      {providers?.length === 0 && <Empty>No providers in the register.</Empty>}
      {providers && providers.length > 0 && (
        <div className="card overflow-x-auto">
          <table className="w-full min-w-[760px] text-left">
            <thead className="border-b border-neutral-200 text-xs text-neutral-500">
              <tr>
                <th className="px-4 py-3 font-medium">Provider</th>
                <th className="px-4 py-3 font-medium">Country</th>
                <th className="px-4 py-3 font-medium">Data sent</th>
                <th className="px-4 py-3 font-medium">INPDP authorisation</th>
                {owner && <th className="px-4 py-3" />}
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100 align-top">
              {providers.map((p) => (
                <tr key={p.id}>
                  <td className="px-4 py-3">
                    <span className="font-medium">{p.name}</span>
                    <span className="block text-xs text-neutral-500">{p.purpose}</span>
                  </td>
                  <td className="px-4 py-3">{p.country}</td>
                  <td className="px-4 py-3">{p.data_sent}</td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    {p.inpdp_authorisation_ref ? (
                      <>
                        {p.inpdp_authorisation_ref}
                        {p.inpdp_authorised_on && <span className="block text-xs text-neutral-500">{formatDay(p.inpdp_authorised_on)}</span>}
                      </>
                    ) : (
                      <Badge value="pending" />
                    )}
                  </td>
                  {owner && (
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      <button type="button" onClick={() => setEditing(p)} className="btn-ghost px-2 py-1 text-xs">
                        Edit
                      </button>
                      <button type="button" disabled={busy} onClick={() => remove(p)} className="btn-ghost px-2 py-1 text-xs text-red-700">
                        Remove
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && (
        <Sheet title={editing === "new" ? "Add provider" : editing.name} onClose={() => setEditing(null)}>
          <ProcessorForm
            provider={editing === "new" ? null : editing}
            onSaved={() => {
              setEditing(null);
              reload();
            }}
          />
        </Sheet>
      )}
    </>
  );
}

function ProcessorForm({ provider, onSaved }: { provider: Processor | null; onSaved: () => void }) {
  const { busy, run } = useRun();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    const fields: ProcessorFields = {
      name: provider?.name ?? text("name"),
      country: text("country"),
      purpose: text("purpose"),
      data_sent: text("data_sent"),
      inpdp_authorisation_ref: text("inpdp_authorisation_ref") || null,
      inpdp_authorised_on: text("inpdp_authorised_on") || null,
    };
    // The name is the register's key and never changes, so it is never among the changed fields.
    const saved = await run(() =>
      provider ? changeProcessor(provider.id, changedFields<ProcessorFields>(provider, fields)) : addProcessor(fields),
    );
    if (saved) onSaved();
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-2 gap-4">
      {!provider && (
        <Field label="Provider" className="col-span-2">
          <input name="name" required maxLength={80} className="input" />
        </Field>
      )}
      <Field label="Country" className="col-span-2">
        <input name="country" required minLength={2} maxLength={80} defaultValue={provider?.country} className="input" />
      </Field>
      <Field label="Purpose" className="col-span-2">
        <textarea name="purpose" required maxLength={1000} rows={2} defaultValue={provider?.purpose} className="input" />
      </Field>
      <Field label="Data sent" className="col-span-2">
        <textarea name="data_sent" required maxLength={1000} rows={2} defaultValue={provider?.data_sent} className="input" />
      </Field>
      <Field label="INPDP authorisation reference">
        <input name="inpdp_authorisation_ref" maxLength={80} defaultValue={provider?.inpdp_authorisation_ref ?? ""} className="input" />
      </Field>
      <Field label="Authorised on">
        <input name="inpdp_authorised_on" type="date" defaultValue={provider?.inpdp_authorised_on ?? ""} className="input" />
      </Field>
      <button type="submit" disabled={busy} className="btn-primary col-span-2">
        {provider ? "Save changes" : "Add provider"}
      </button>
    </form>
  );
}
