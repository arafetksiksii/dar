"use client";

import { PlusIcon } from "@heroicons/react/24/outline";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import {
  ApiError,
  changedFields,
  changeProperty,
  createProperty,
  DEALS,
  KINDS,
  listCustomers,
  listMembers,
  listProperties,
  STATUSES,
  type Property,
  type PropertyFields,
  type PropertyFilters,
  type Status,
} from "@/lib/api";
import { formatDate, formatTnd, toPrice } from "@/lib/format";
import { useLoad, useReport } from "./feedback";
import { Badge, Bar, Empty, Field, label, PageHeader, Sheet, TableSkeleton } from "./ui";

type Editing = Property | "new" | null;

export function PropertiesScreen() {
  const report = useReport();
  const [filters, setFilters] = useState<PropertyFilters>({});
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState<Editing>(null);
  // An unreadable max price is left out rather than sent for the API to refuse on every keystroke.
  const query = { ...filters, max_price: filters.max_price ? (toPrice(filters.max_price) ?? "") : "" };
  const { data: properties, loading } = useLoad(`properties:${JSON.stringify(query)}:${version}`, () =>
    listProperties(query),
  );
  const filter = (key: keyof PropertyFilters) => (event: { target: { value: string } }) =>
    setFilters({ ...filters, [key]: event.target.value });

  async function changeStatus(property: Property, status: Status) {
    try {
      await changeProperty(property.id, { status });
      setVersion((v) => v + 1);
    } catch (error) {
      report(error);
    }
  }

  return (
    <>
      <PageHeader title="Properties">
        <button type="button" onClick={() => setEditing("new")} className="btn-primary">
          <PlusIcon className="size-4" />
          New property
        </button>
      </PageHeader>

      <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
        <select aria-label="Deal" value={filters.deal ?? ""} onChange={filter("deal")} className="input">
          <option value="">Sale and rent</option>
          {DEALS.map((d) => (
            <option key={d} value={d}>
              {label(d)}
            </option>
          ))}
        </select>
        <select aria-label="Status" value={filters.status ?? ""} onChange={filter("status")} className="input">
          <option value="">Any status</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {label(s)}
            </option>
          ))}
        </select>
        <input aria-label="City" placeholder="City" value={filters.city ?? ""} onChange={filter("city")} className="input" />
        <input
          aria-label="Max price (TND)"
          placeholder="Max price (TND)"
          inputMode="decimal"
          value={filters.max_price ?? ""}
          onChange={filter("max_price")}
          className="input"
        />
        <input
          aria-label="Min rooms"
          placeholder="Min rooms"
          type="number"
          min={0}
          value={filters.min_rooms ?? ""}
          onChange={filter("min_rooms")}
          className="input"
        />
      </div>

      {!properties && loading && <TableSkeleton columns={6} />}
      {properties?.length === 0 && <Empty>No properties match. Add one to get started.</Empty>}
      {properties && properties.length > 0 && (
        <div className={`card overflow-x-auto transition-opacity ${loading ? "opacity-60" : ""}`}>
          <table className="w-full min-w-[760px] text-left">
            <thead className="border-b border-neutral-200 text-xs text-neutral-500">
              <tr>
                <th className="px-4 py-3 font-medium">Reference</th>
                <th className="px-4 py-3 font-medium">Property</th>
                <th className="px-4 py-3 font-medium">Deal</th>
                <th className="px-4 py-3 text-right font-medium">Price</th>
                <th className="px-4 py-3 text-right font-medium">Rooms</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium">Updated</th>
                <th className="px-4 py-3 font-medium" aria-label="Listing" />
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100">
              {properties.map((p) => (
                <tr key={p.id} onClick={() => setEditing(p)} className="cursor-pointer hover:bg-neutral-50">
                  <td className="px-4 py-3 font-mono text-xs text-neutral-600">{p.reference}</td>
                  <td className="px-4 py-3">
                    <div className="font-medium">{p.title}</div>
                    <div className="text-xs text-neutral-500">
                      {label(p.kind)}, {[p.area, p.city].filter(Boolean).join(", ")}
                    </div>
                  </td>
                  <td className="px-4 py-3">{label(p.deal)}</td>
                  <td className="px-4 py-3 text-right whitespace-nowrap tabular-nums">
                    {formatTnd(p.price)}
                    {p.deal === "rent" && <span className="text-neutral-500"> /month</span>}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums">{p.rooms ?? ""}</td>
                  <td className="px-4 py-3" onClick={(e) => e.stopPropagation()}>
                    <label className="relative inline-flex">
                      <Badge value={p.status} />
                      <select
                        aria-label={`Status of ${p.reference}`}
                        value={p.status}
                        onChange={(e) => void changeStatus(p, e.target.value as Status)}
                        className="absolute inset-0 cursor-pointer opacity-0"
                      >
                        {STATUSES.map((s) => (
                          <option key={s} value={s}>
                            {label(s)}
                          </option>
                        ))}
                      </select>
                    </label>
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-neutral-500">{formatDate(p.updated_at)}</td>
                  <td className="px-4 py-3 text-right" onClick={(e) => e.stopPropagation()}>
                    <Link href={`/properties/${p.id}`} className="btn-ghost border border-neutral-200 px-2.5 py-1 text-xs">
                      Listing
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {editing && (
        <Sheet title={editing === "new" ? "New property" : `Edit ${editing.reference}`} onClose={() => setEditing(null)}>
          <PropertyForm
            property={editing === "new" ? null : editing}
            onSaved={() => {
              setEditing(null);
              setVersion((v) => v + 1);
            }}
          />
        </Sheet>
      )}
    </>
  );
}

const number = (value: FormDataEntryValue | null) => (value === null || value === "" ? null : Number(value));
const text = (value: FormDataEntryValue | null) => (typeof value === "string" && value.trim() ? value.trim() : null);

/** The form as the API's fields; throws ApiError for a price it cannot read. */
function readForm(form: FormData): PropertyFields {
  const price = toPrice(String(form.get("price") ?? ""));
  if (!price) throw new ApiError("Enter the price in TND, with at most 3 decimals.", 422, null);
  return {
    reference: String(form.get("reference")).trim(),
    title: String(form.get("title")).trim(),
    deal: form.get("deal") as PropertyFields["deal"],
    kind: form.get("kind") as PropertyFields["kind"],
    status: form.get("status") as PropertyFields["status"],
    price,
    city: String(form.get("city")).trim(),
    area: text(form.get("area")),
    address: text(form.get("address")),
    rooms: number(form.get("rooms")),
    bathrooms: number(form.get("bathrooms")),
    surface_m2: number(form.get("surface_m2")),
    floor: number(form.get("floor")),
    features: String(form.get("features") ?? "")
      .split(",")
      .map((f) => f.trim())
      .filter(Boolean),
    description: text(form.get("description")),
    agent_id: text(form.get("agent_id")),
    owner_id: text(form.get("owner_id")),
  };
}

function PropertyForm({ property, onSaved }: { property: Property | null; onSaved: () => void }) {
  const report = useReport();
  const [busy, setBusy] = useState(false);
  const { data: members } = useLoad("members", listMembers);
  // ponytail: the 50 most recent customers; a search box when agencies outgrow that.
  const { data: customers } = useLoad("owners", () => listCustomers(""));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      const form = new FormData(event.currentTarget);
      const fields = readForm(form);
      // A picker whose list failed to load is not in the form: keep what was there.
      if (!form.has("agent_id")) fields.agent_id = property?.agent_id ?? null;
      if (!form.has("owner_id")) fields.owner_id = property?.owner_id ?? null;
      if (!property) await createProperty(fields);
      else {
        const changes = changedFields<PropertyFields>(property, fields);
        if (Object.keys(changes).length > 0) await changeProperty(property.id, changes);
      }
      onSaved();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  const p = property;
  return (
    <form onSubmit={submit} className="grid grid-cols-2 gap-4">
      <Field label="Reference">
        <input name="reference" required maxLength={40} defaultValue={p?.reference} placeholder="A-102" className="input" />
      </Field>
      <Field label="Status">
        <select name="status" defaultValue={p?.status ?? "draft"} className="input">
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {label(s)}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Title" className="col-span-2">
        <input name="title" required maxLength={200} defaultValue={p?.title} className="input" />
      </Field>
      <Field label="Deal">
        <select name="deal" defaultValue={p?.deal ?? "sale"} className="input">
          {DEALS.map((d) => (
            <option key={d} value={d}>
              {label(d)}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Kind">
        <select name="kind" defaultValue={p?.kind ?? "apartment"} className="input">
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {label(k)}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Price (TND; monthly for rent)" className="col-span-2">
        <input
          name="price"
          required
          inputMode="decimal"
          defaultValue={p ? p.price : ""}
          placeholder="250 000,000"
          className="input tabular-nums"
        />
      </Field>
      <Field label="City">
        <input name="city" required maxLength={80} defaultValue={p?.city} className="input" />
      </Field>
      <Field label="Area">
        <input name="area" defaultValue={p?.area ?? ""} placeholder="La Marsa" className="input" />
      </Field>
      <Field label="Address" className="col-span-2">
        <input name="address" defaultValue={p?.address ?? ""} className="input" />
      </Field>
      <Field label="Rooms">
        <input name="rooms" type="number" min={0} max={100} defaultValue={p?.rooms ?? ""} className="input" />
      </Field>
      <Field label="Bathrooms">
        <input name="bathrooms" type="number" min={0} max={100} defaultValue={p?.bathrooms ?? ""} className="input" />
      </Field>
      <Field label="Surface (m²)">
        <input name="surface_m2" type="number" min={1} defaultValue={p?.surface_m2 ?? ""} className="input" />
      </Field>
      <Field label="Floor">
        <input name="floor" type="number" min={-5} max={200} defaultValue={p?.floor ?? ""} className="input" />
      </Field>
      <Field label="Features (comma-separated)" className="col-span-2">
        <input
          name="features"
          defaultValue={p?.features.join(", ")}
          placeholder="Sea view, parking, lift"
          className="input"
        />
      </Field>
      <Field label="Description" className="col-span-2">
        <textarea name="description" rows={4} maxLength={10_000} defaultValue={p?.description ?? ""} className="input" />
      </Field>
      <Field label="Agent in charge">
        {members ? (
          <select name="agent_id" defaultValue={p?.agent_id ?? ""} className="input">
            <option value="">Nobody</option>
            {members.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {m.email ?? m.user_id}
              </option>
            ))}
          </select>
        ) : (
          <Bar className="h-9.5 w-full" />
        )}
      </Field>
      <Field label="Owner">
        {customers ? (
          <select name="owner_id" defaultValue={p?.owner_id ?? ""} className="input">
            <option value="">Not recorded</option>
            {customers.map((c) => (
              <option key={c.id} value={c.id}>
                {c.full_name}
              </option>
            ))}
          </select>
        ) : (
          <Bar className="h-9.5 w-full" />
        )}
      </Field>
      <div className="col-span-2 flex justify-end pt-2">
        <button type="submit" disabled={busy} className="btn-primary">
          {p ? "Save changes" : "Create property"}
        </button>
      </div>
    </form>
  );
}
