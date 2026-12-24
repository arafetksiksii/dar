"use client";

import { ChevronRightIcon } from "@heroicons/react/24/outline";
import Link from "next/link";
import type { ReactNode } from "react";
import {
  leasesEnding,
  listApprovals,
  listConversations,
  overdueRent,
  stuckDeals,
  viewingsTomorrow,
} from "@/lib/api";
import { formatDate, formatDay, formatTime, formatTnd, localDay } from "@/lib/format";
import { useLoad, useTick } from "./feedback";
import { memberName, useMembers, useNames } from "./records";
import { Badge, Bar, label, PageHeader } from "./ui";

const POLL_MS = 30_000;

export function TodayScreen() {
  const tick = useTick(POLL_MS);
  const approvals = useLoad(`today:approvals:${tick}`, () => listApprovals("pending")).data;
  const unanswered = useLoad(`today:unanswered:${tick}`, () => listConversations({ open: true, unanswered: true })).data;
  const overdue = useLoad("today:overdue", overdueRent).data;
  const ending = useLoad("today:ending", () => leasesEnding(60)).data;
  const tomorrow = useLoad("today:tomorrow", viewingsTomorrow).data;
  const stuck = useLoad("today:stuck", () => stuckDeals(30)).data;
  const members = useMembers();
  const names = useNames(
    [
      ...(overdue ?? []).map((o) => o.tenant_id),
      ...(ending ?? []).map((l) => l.tenant_id),
      ...(tomorrow ?? []).map((v) => v.customer_id),
      ...(stuck ?? []).map((s) => s.buyer_id),
      ...(unanswered ?? []).map((c) => c.customer_id),
    ],
    [
      ...(overdue ?? []).map((o) => o.property_id),
      ...(ending ?? []).map((l) => l.property_id),
      ...(tomorrow ?? []).map((v) => v.property_id),
      ...(stuck ?? []).map((s) => s.property_id),
    ],
  );

  return (
    <>
      <PageHeader title="Today" />
      <div className="mb-6 grid gap-3 sm:grid-cols-2">
        <Count href="/approvals" name="Drafts waiting for approval" count={approvals?.length} />
        <Count href="/inbox" name="Conversations waiting for a reply" count={unanswered?.length} />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel title="Overdue rent" items={overdue} empty="No rent is overdue.">
          {(overdue ?? []).map((o) => (
            <Row key={o.rent_due_id} href={`/rentals/${o.lease_id}`}>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{names.customer(o.tenant_id)}</span>
                <span className="block truncate text-xs text-neutral-500">
                  {names.property(o.property_id)}, due {formatDay(o.due_on)}
                </span>
              </span>
              <span className="text-right">
                <span className="block font-medium whitespace-nowrap text-red-700 tabular-nums">{formatTnd(o.outstanding)}</span>
                <span className="block text-xs text-neutral-500">{o.days_late} days late</span>
              </span>
            </Row>
          ))}
        </Panel>

        <Panel title="Viewings tomorrow" items={tomorrow} empty="No viewings tomorrow.">
          {(tomorrow ?? []).map((v) => (
            <Row key={v.id} href={`/viewings?day=${localDay(v.starts_at)}`}>
              <span className="w-12 shrink-0 font-medium tabular-nums">{formatTime(v.starts_at)}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{names.customer(v.customer_id)}</span>
                <span className="block truncate text-xs text-neutral-500">
                  {names.property(v.property_id)}, with {memberName(members, v.agent_id)}
                </span>
              </span>
              <Badge value={v.status} />
            </Row>
          ))}
        </Panel>

        <Panel title="Leases ending in the next 60 days" items={ending} empty="No lease ends soon.">
          {(ending ?? []).map((l) => (
            <Row key={l.id} href={`/rentals/${l.id}`}>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{names.customer(l.tenant_id)}</span>
                <span className="block truncate text-xs text-neutral-500">{names.property(l.property_id)}</span>
              </span>
              <span className="text-right text-xs whitespace-nowrap text-neutral-600">Ends {formatDay(l.ends_on)}</span>
              <Badge value={l.status} />
            </Row>
          ))}
        </Panel>

        <Panel title="Sales with no move in 30 days" items={stuck} empty="Every sale is moving.">
          {(stuck ?? []).map((s) => (
            <Row key={s.id} href={`/sales?sale=${s.id}`}>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{names.property(s.property_id)}</span>
                <span className="block truncate text-xs text-neutral-500">
                  {names.customer(s.buyer_id)}, at {label(s.stage)} since {formatDate(s.stage_changed_at)}
                </span>
              </span>
              <span className="font-medium whitespace-nowrap tabular-nums">{formatTnd(s.agreed_price)}</span>
            </Row>
          ))}
        </Panel>
      </div>
    </>
  );
}

function Count({ href, name, count }: { href: string; name: string; count: number | undefined }) {
  return (
    <Link href={href} className="card flex items-center gap-4 p-4 transition-colors hover:bg-neutral-50">
      {count === undefined ? (
        <Bar className="h-8 w-10" />
      ) : (
        <span className={`text-2xl font-semibold tabular-nums ${count > 0 ? "text-primary-700" : "text-neutral-400"}`}>{count}</span>
      )}
      <span className="flex-1 font-medium">{name}</span>
      <ChevronRightIcon className="size-5 text-neutral-400" />
    </Link>
  );
}

function Panel({ title, items, empty, children }: { title: string; items: unknown[] | undefined; empty: string; children: ReactNode }) {
  return (
    <section className="card h-fit" aria-label={title}>
      <h2 className="flex items-center gap-2 border-b border-neutral-200 px-4 py-3 font-semibold">
        {title}
        {items && items.length > 0 && <span className="rounded-full bg-neutral-100 px-2 text-xs text-neutral-600">{items.length}</span>}
      </h2>
      <ul className="divide-y divide-neutral-100">
        {!items &&
          [0, 1, 2].map((row) => (
            <li key={row} className="flex items-center gap-4 px-4 py-3">
              <span className="flex-1 space-y-2">
                <Bar className="h-4 w-36" />
                <Bar className="h-3 w-52" />
              </span>
              <Bar className="h-4 w-20" />
            </li>
          ))}
        {items?.length === 0 && <li className="px-4 py-8 text-center text-neutral-500">{empty}</li>}
        {children}
      </ul>
    </section>
  );
}

function Row({ href, children }: { href: string; children: ReactNode }) {
  return (
    <li>
      <Link href={href} className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-neutral-50">
        {children}
      </Link>
    </li>
  );
}
