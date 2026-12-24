"use client";

import { PlusIcon } from "@heroicons/react/24/outline";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import {
  ApiError,
  changeSalePrice,
  getSale,
  listExpenses,
  listSales,
  METHODS,
  moveSale,
  openSale,
  recordExpense,
  STAGES,
  type PaymentMethod,
  type Sale,
  type Stage,
} from "@/lib/api";
import { formatDate, formatDay, formatTnd, localDay, toPrice } from "@/lib/format";
import { useLoad, useReport } from "./feedback";
import { CustomerSelect, PropertySelect, useNames } from "./records";
import { Badge, Bar, Empty, Field, label, PageHeader, Sheet, TableSkeleton, Tabs } from "./ui";

const TABS = [
  { href: "/sales", name: "Pipeline" },
  { href: "/sales/expenses", name: "Expenses" },
];
const DONE: Stage[] = ["closed", "fallen_through"];
const DAY_MS = 86_400_000;

const rateOf = (form: FormData, name: string) => {
  const text = String(form.get(name) ?? "").trim();
  return text ? text.replace(",", ".") : null;
};

export function SalesScreen({ open }: { open?: string }) {
  const router = useRouter();
  const [version, setVersion] = useState(0);
  const [creating, setCreating] = useState(false);
  const { data: sales, loading } = useLoad(`sales:${version}`, listSales);
  const names = useNames(
    (sales ?? []).map((s) => s.buyer_id),
    (sales ?? []).map((s) => s.property_id),
  );
  const show = (id: string | null) => router.replace(id ? `/sales?sale=${id}` : "/sales", { scroll: false });

  return (
    <>
      <PageHeader title="Sales">
        <button type="button" onClick={() => setCreating(true)} className="btn-primary">
          <PlusIcon className="size-4" />
          New sale
        </button>
      </PageHeader>
      <Tabs tabs={TABS} current="/sales" />
      <div className={`flex gap-3 overflow-x-auto pb-2 transition-opacity ${loading && sales ? "opacity-60" : ""}`}>
        {STAGES.map((stage) => {
          const here = sales?.filter((s) => s.stage === stage);
          const total = (here ?? []).reduce((sum, s) => sum + Number(s.agreed_price), 0);
          return (
            <section key={stage} aria-label={label(stage)} className="w-64 min-w-64 shrink-0 rounded-xl bg-neutral-100 p-2">
              <h2 className="flex items-center justify-between px-1 pb-2 text-xs font-medium text-neutral-600">
                <span>
                  {label(stage)} {here && `(${here.length})`}
                </span>
                {here && here.length > 0 && <span className="tabular-nums">{formatTnd(total)}</span>}
              </h2>
              <ul className="space-y-2">
                {!here && <li className="card space-y-2 p-3"><Bar className="h-4 w-32" /><Bar className="h-3 w-24" /></li>}
                {here?.length === 0 && <li className="px-1 py-4 text-center text-xs text-neutral-500">No sales here.</li>}
                {here?.map((s) => (
                  <li key={s.id}>
                    <button type="button" onClick={() => show(s.id)} className="card block w-full p-3 text-left hover:border-primary-500">
                      <span className="block truncate font-medium">{names.property(s.property_id)}</span>
                      <span className="block truncate text-xs text-neutral-500">{names.customer(s.buyer_id)}</span>
                      <span className="mt-2 flex items-center justify-between text-xs">
                        <span className="font-medium tabular-nums">{formatTnd(s.agreed_price)}</span>
                        <span className="text-neutral-500">{Math.floor((Date.now() - Date.parse(s.stage_changed_at)) / DAY_MS)} days</span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
      </div>
      {creating && (
        <Sheet title="New sale" onClose={() => setCreating(false)}>
          <SaleForm
            onSaved={(sale) => {
              setCreating(false);
              setVersion((v) => v + 1);
              show(sale.id);
            }}
          />
        </Sheet>
      )}
      {open && (
        <Sheet title="Sale" onClose={() => show(null)}>
          <SaleDetailView id={open} onChanged={() => setVersion((v) => v + 1)} />
        </Sheet>
      )}
    </>
  );
}

function SaleForm({ onSaved }: { onSaved: (sale: Sale) => void }) {
  const report = useReport();
  const [busy, setBusy] = useState(false);
  const [price, setPrice] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      const agreed = toPrice(price);
      if (!agreed) throw new ApiError("Enter the agreed price in TND, with at most 3 decimals.", 422, null);
      onSaved(
        await openSale({
          property_id: String(form.get("property_id")),
          buyer_id: String(form.get("buyer_id")),
          seller_id: String(form.get("seller_id")) || null,
          agreed_price: agreed,
          seller_fee_rate: rateOf(form, "seller_fee_rate"),
          buyer_fee_rate: rateOf(form, "buyer_fee_rate"),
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
        <PropertySelect name="property_id" deal="sale" onChange={(p) => p && setPrice(p.price)} />
      </Field>
      <Field label="Buyer" className="col-span-2">
        <CustomerSelect name="buyer_id" />
      </Field>
      <Field label="Seller" className="col-span-2">
        <CustomerSelect name="seller_id" required={false} />
      </Field>
      <Field label="Agreed price (TND)" className="col-span-2">
        <input required inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} className="input tabular-nums" />
      </Field>
      <Field label="Seller's fee (%)">
        <input name="seller_fee_rate" inputMode="decimal" placeholder="Agency rate" className="input tabular-nums" />
      </Field>
      <Field label="Buyer's fee (%)">
        <input name="buyer_fee_rate" inputMode="decimal" placeholder="Agency rate" className="input tabular-nums" />
      </Field>
      <button type="submit" disabled={busy} className="btn-primary col-span-2">
        Open sale
      </button>
    </form>
  );
}

function SaleDetailView({ id, onChanged }: { id: string; onChanged: () => void }) {
  const report = useReport();
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const { data: sale, failed } = useLoad(`sale:${id}:${version}`, () => getSale(id));
  // Loaded here too, so a sale opened from a link has its names before the board does.
  const own = useNames(sale ? [sale.buyer_id, sale.seller_id] : [], sale ? [sale.property_id] : []);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    try {
      await action();
      setVersion((v) => v + 1);
      onChanged();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  if (!sale) {
    if (failed) return <p className="text-neutral-500">This sale could not be loaded.</p>;
    return (
      <div className="space-y-3" aria-busy="true">
        <Bar className="h-5 w-48" />
        <Bar className="h-4 w-64" />
        <Bar className="h-24 w-full" />
      </div>
    );
  }
  const fees = sale.fees.reduce((sum, f) => sum + Number(f.amount), 0);
  const final = DONE.includes(sale.stage);

  return (
    <div className="space-y-5">
      <div>
        <p className="font-semibold">{own.property(sale.property_id)}</p>
        <div className="mt-1 flex items-center gap-2 text-xs text-neutral-500">
          <Badge value={sale.stage} /> since {formatDate(sale.stage_changed_at)}
        </div>
      </div>
      <dl className="grid grid-cols-2 gap-3">
        <div>
          <dt className="text-xs text-neutral-500">Buyer</dt>
          <dd>{own.customer(sale.buyer_id)}</dd>
        </div>
        <div>
          <dt className="text-xs text-neutral-500">Seller</dt>
          <dd>{own.customer(sale.seller_id)}</dd>
        </div>
        <div>
          <dt className="text-xs text-neutral-500">Agreed price</dt>
          <dd className="font-medium tabular-nums">{formatTnd(sale.agreed_price)}</dd>
        </div>
        <div>
          <dt className="text-xs text-neutral-500">Opened</dt>
          <dd>{formatDate(sale.created_at)}</dd>
        </div>
      </dl>

      {!final && (
        <div>
          <p className="label">Move to</p>
          <div className="flex flex-wrap gap-2">
            {STAGES.filter((s) => s !== sale.stage).map((stage) => (
              <button
                key={stage}
                type="button"
                disabled={busy}
                onClick={() => void run(() => moveSale(id, stage))}
                className={stage === "fallen_through" ? "btn-ghost text-red-700" : "btn-ghost border border-neutral-200"}
              >
                {label(stage)}
              </button>
            ))}
          </div>
        </div>
      )}

      <section>
        <h3 className="mb-2 font-semibold">Fees</h3>
        <ul className="card divide-y divide-neutral-100">
          {sale.fees.map((f) => (
            <li key={f.id} className="flex items-center gap-3 px-3 py-2">
              <span className="min-w-0 flex-1">
                <span className="block font-medium">
                  {f.label ?? "Fee"}, {label(f.payer)}
                </span>
                <span className="block text-xs text-neutral-500">
                  {f.basis === "percent" ? `${Number(f.rate)}% of the price` : "Fixed"}, due {formatDay(f.due_on)}
                </span>
              </span>
              <span className="font-medium whitespace-nowrap tabular-nums">{formatTnd(f.amount)}</span>
            </li>
          ))}
          <li className="flex justify-between px-3 py-2 font-semibold">
            <span>Agency earns</span>
            <span className="tabular-nums">{formatTnd(fees)}</span>
          </li>
        </ul>
      </section>

      {!final && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const price = toPrice(String(new FormData(e.currentTarget).get("price")));
            if (!price) return report(new ApiError("Enter the new price in TND, with at most 3 decimals.", 422, null));
            void run(() => changeSalePrice(id, price));
          }}
          className="flex items-end gap-2"
        >
          <Field label="Change the agreed price (fees follow)" className="flex-1">
            <input name="price" required inputMode="decimal" className="input tabular-nums" />
          </Field>
          <button type="submit" disabled={busy} className="btn-ghost border border-neutral-200">
            Change
          </button>
        </form>
      )}
    </div>
  );
}

export function ExpensesScreen() {
  const report = useReport();
  const [version, setVersion] = useState(0);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const { data: expenses } = useLoad(`expenses:${version}`, listExpenses);
  const names = useNames([], (expenses ?? []).flatMap((e) => (e.property_id ? [e.property_id] : [])));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      const amount = toPrice(String(form.get("amount")));
      if (!amount) throw new ApiError("Enter the amount in TND, with at most 3 decimals.", 422, null);
      await recordExpense({
        category: String(form.get("category")).trim(),
        amount,
        spent_on: String(form.get("spent_on")),
        method: form.get("method") as PaymentMethod,
        property_id: String(form.get("property_id") ?? "") || null,
        charged_to_owner: form.get("charged_to_owner") === "on",
        description: String(form.get("description")).trim() || null,
      });
      setAdding(false);
      setVersion((v) => v + 1);
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader title="Sales">
        <button type="button" onClick={() => setAdding(true)} className="btn-primary">
          <PlusIcon className="size-4" />
          Add expense
        </button>
      </PageHeader>
      <Tabs tabs={TABS} current="/sales/expenses" />
      {!expenses && <TableSkeleton columns={5} />}
      {expenses?.length === 0 && <Empty>No expenses recorded yet.</Empty>}
      {expenses && expenses.length > 0 && (
        <div className="card overflow-x-auto">
          <table className="w-full min-w-[680px] text-left">
            <thead className="border-b border-neutral-200 text-xs text-neutral-500">
              <tr>
                <th className="px-4 py-3 font-medium">Date</th>
                <th className="px-4 py-3 font-medium">Category</th>
                <th className="px-4 py-3 font-medium">Property</th>
                <th className="px-4 py-3 font-medium">Paid by</th>
                <th className="px-4 py-3 text-right font-medium">Amount</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100">
              {expenses.map((e) => (
                <tr key={e.id}>
                  <td className="px-4 py-3 whitespace-nowrap">{formatDay(e.spent_on)}</td>
                  <td className="px-4 py-3">
                    <span className="font-medium">{e.category}</span>
                    {e.description && <span className="block text-xs text-neutral-500">{e.description}</span>}
                  </td>
                  <td className="px-4 py-3">{e.property_id ? names.property(e.property_id) : "Agency"}</td>
                  <td className="px-4 py-3">
                    {label(e.method)}
                    {e.charged_to_owner && <span className="block text-xs text-neutral-500">Charged to the owner</span>}
                  </td>
                  <td className="px-4 py-3 text-right whitespace-nowrap tabular-nums">{formatTnd(e.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {adding && (
        <Sheet title="Add expense" onClose={() => setAdding(false)}>
          <form onSubmit={submit} className="grid grid-cols-2 gap-4">
            <Field label="Category">
              <input name="category" required maxLength={40} list="expense-categories" className="input" />
              <datalist id="expense-categories">
                {["Repairs", "Advertising", "Rent", "Utilities", "Salaries", "Transport", "Taxes"].map((c) => (
                  <option key={c} value={c} />
                ))}
              </datalist>
            </Field>
            <Field label="Amount (TND)">
              <input name="amount" required inputMode="decimal" className="input tabular-nums" />
            </Field>
            <Field label="Spent on">
              <input name="spent_on" type="date" required defaultValue={localDay(new Date())} className="input" />
            </Field>
            <Field label="Method">
              <select name="method" defaultValue="cash" className="input">
                {METHODS.map((m) => (
                  <option key={m} value={m}>
                    {m === "d17" ? "D17" : label(m)}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Property (leave empty for the agency's own)" className="col-span-2">
              <OptionalProperty />
            </Field>
            <label className="col-span-2 flex items-center gap-2">
              <input type="checkbox" name="charged_to_owner" />
              Charge it to the property&apos;s owner (it shows on their statement)
            </label>
            <Field label="Description" className="col-span-2">
              <textarea name="description" rows={2} maxLength={2000} className="input" />
            </Field>
            <button type="submit" disabled={busy} className="btn-primary col-span-2">
              Add expense
            </button>
          </form>
        </Sheet>
      )}
    </>
  );
}

function OptionalProperty() {
  const [chosen, setChosen] = useState(false);
  if (!chosen)
    return (
      <button type="button" onClick={() => setChosen(true)} className="btn-ghost w-full justify-start border border-neutral-200">
        Agency expense. Choose a property instead
      </button>
    );
  return <PropertySelect name="property_id" />;
}
