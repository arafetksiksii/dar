"use client";

import {
  getCustomer,
  getProperty,
  listCustomers,
  listMembers,
  listProperties,
  type Customer,
  type Deal,
  type Member,
  type Property,
} from "@/lib/api";
import { useLoad, useLookup } from "./feedback";

/** Names for the customers and properties a screen lists beside its rows, loaded once each. */
export function useNames(customerIds: string[], propertyIds: string[]) {
  const customers = useLookup(customerIds, getCustomer);
  const properties = useLookup(propertyIds, getProperty);
  return {
    customer: (id: string) => nameOf(customers[id]),
    property: (id: string) => propertyName(properties[id]),
  };
}

function nameOf(customer: Customer | null | undefined): string {
  if (customer === undefined) return "…";
  return customer?.full_name ?? "Unknown customer";
}

export function propertyName(property: Property | null | undefined): string {
  if (property === undefined) return "…";
  return property ? `${property.reference}, ${property.title}` : "Unknown property";
}

export function memberName(members: Member[] | undefined, userId: string | null): string {
  if (!userId) return "Nobody";
  return members?.find((m) => m.user_id === userId)?.email ?? userId;
}

export function useMembers() {
  return useLoad("members", listMembers).data;
}

// ponytail: the 50 most recent customers and the first page of properties; a search picker when agencies outgrow that.
export function CustomerSelect({ name, defaultValue, required = true }: { name: string; defaultValue?: string; required?: boolean }) {
  const { data } = useLoad("customers:all", () => listCustomers(""));
  if (!data) return <select disabled className="input" aria-busy="true" />;
  return (
    <select name={name} required={required} defaultValue={defaultValue ?? ""} className="input">
      <option value="">{required ? "Choose a customer" : "The property's owner"}</option>
      {data.map((c) => (
        <option key={c.id} value={c.id}>
          {c.full_name}
          {c.phone ? ` (${c.phone})` : ""}
        </option>
      ))}
    </select>
  );
}

export function PropertySelect(props: {
  name: string;
  deal?: Deal;
  defaultValue?: string;
  onChange?: (property: Property | undefined) => void;
}) {
  const { data } = useLoad(`properties:${props.deal ?? "all"}`, () => listProperties({ deal: props.deal }));
  if (!data) return <select disabled className="input" aria-busy="true" />;
  return (
    <select
      name={props.name}
      required
      defaultValue={props.defaultValue ?? ""}
      onChange={(e) => props.onChange?.(data.find((p) => p.id === e.target.value))}
      className="input"
    >
      <option value="">Choose a property</option>
      {data.map((p) => (
        <option key={p.id} value={p.id}>
          {p.reference}, {p.title}
        </option>
      ))}
    </select>
  );
}

export function MemberSelect(props: { name: string; value?: string; onChange?: (id: string) => void; members: Member[] | undefined }) {
  if (!props.members) return <select disabled className="input" aria-busy="true" />;
  return (
    <select
      name={props.name}
      required
      value={props.value}
      onChange={(e) => props.onChange?.(e.target.value)}
      className="input"
    >
      {props.members.map((m) => (
        <option key={m.user_id} value={m.user_id}>
          {m.email ?? m.user_id}
        </option>
      ))}
    </select>
  );
}
