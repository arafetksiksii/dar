"use client";

import { ArrowLeftIcon, PrinterIcon } from "@heroicons/react/24/outline";
import Link from "next/link";
import { useState } from "react";
import {
  aiUsage,
  getStatement,
  issueStatement,
  listStatements,
  previewStatement,
  revenueReport,
  type Revenue,
  type StatementFigures,
} from "@/lib/api";
import { formatDateTime, formatMonth, formatTnd, localDay } from "@/lib/format";
import { barHeight, chartScale } from "@/lib/money";
import { useLoad, useReport } from "./feedback";
import { CustomerSelect, memberName, useMembers, useNames } from "./records";
import { useSession } from "./session";
import { Bar, Empty, Field, label, PageHeader, Stat, TableSkeleton, Tabs } from "./ui";

const TABS = [
  { href: "/reports", name: "Revenue" },
  { href: "/reports/statements", name: "Owner statements" },
  { href: "/reports/usage", name: "AI usage" },
];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function RevenueScreen() {
  const thisYear = Number(localDay(new Date()).slice(0, 4));
  const [year, setYear] = useState(thisYear);
  const { data: report, loading } = useLoad(`revenue:${year}`, () => revenueReport(year));

  return (
    <>
      <PageHeader title="Reports">
        <select aria-label="Year" value={year} onChange={(e) => setYear(Number(e.target.value))} className="input w-auto">
          {[0, 1, 2, 3, 4].map((back) => (
            <option key={back} value={thisYear - back}>
              {thisYear - back}
            </option>
          ))}
        </select>
      </PageHeader>
      <Tabs tabs={TABS} current="/reports" />
      {!report ? (
        <TableSkeleton columns={4} rows={8} />
      ) : (
        <div className={`space-y-6 transition-opacity ${loading ? "opacity-60" : ""}`}>
          <div className="grid gap-3 sm:grid-cols-3">
            <Stat name={`Income in ${report.period}`} value={formatTnd(report.income)} />
            <Stat name="Agency expenses" value={formatTnd(report.expenses)} />
            <Stat name="Net" value={formatTnd(report.net)} tone={Number(report.net) < 0 ? "text-red-700" : "text-primary-700"} />
          </div>
          <section className="card p-4" aria-label="Monthly revenue">
            <div className="mb-2 flex flex-wrap items-center gap-4">
              <h2 className="font-semibold">Month by month</h2>
              <span className="flex items-center gap-1.5 text-xs text-neutral-600">
                <span className="size-2.5 rounded-sm bg-primary-600" /> Income
              </span>
              <span className="flex items-center gap-1.5 text-xs text-neutral-600">
                <span className="size-2.5 rounded-sm bg-neutral-300" /> Expenses
              </span>
            </div>
            <RevenueChart report={report} />
          </section>
          <div className="grid gap-6 lg:grid-cols-[1fr_18rem]">
            <YearTable report={report} />
            <div className="space-y-6">
              <Breakdown title="Income by kind" sums={report.income_by_kind} empty="No income recorded." />
              <Breakdown title="Expenses by category" sums={report.expenses_by_category} empty="No expenses recorded." />
            </div>
          </div>
        </div>
      )}
    </>
  );
}

/** Paired bars per month, in plain SVG: a library would be most of the page's weight for 24 rectangles. */
function RevenueChart({ report }: { report: Revenue }) {
  const months = report.months ?? [];
  const { top, ticks } = chartScale(months.flatMap((m) => [Number(m.income), Number(m.expenses)]));
  const [width, height, left, bottom] = [720, 220, 64, 24];
  const plot = height - bottom - 8;
  const slot = (width - left) / 12;
  const bar = Math.min(16, slot / 3);
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-auto w-full" role="img" aria-label="Income and expenses per month">
      {ticks.map((tick) => {
        const y = 8 + plot - barHeight(tick, top, plot);
        return (
          <g key={tick}>
            <line x1={left} x2={width} y1={y} y2={y} className="stroke-neutral-200" />
            <text x={left - 8} y={y + 4} textAnchor="end" className="fill-neutral-500 text-[11px] tabular-nums">
              {new Intl.NumberFormat("fr-TN", { notation: "compact" }).format(tick)}
            </text>
          </g>
        );
      })}
      {months.map((m, i) => {
        const x = left + i * slot + slot / 2;
        const income = barHeight(Number(m.income), top, plot);
        const spent = barHeight(Number(m.expenses), top, plot);
        return (
          <g key={m.month}>
            <rect x={x - bar - 1} y={8 + plot - income} width={bar} height={income} rx={2} className="fill-primary-600">
              <title>{`${MONTHS[i]}: income ${formatTnd(m.income)}`}</title>
            </rect>
            <rect x={x + 1} y={8 + plot - spent} width={bar} height={spent} rx={2} className="fill-neutral-300">
              <title>{`${MONTHS[i]}: expenses ${formatTnd(m.expenses)}`}</title>
            </rect>
            <text x={x} y={height - 6} textAnchor="middle" className="fill-neutral-500 text-[11px]">
              {MONTHS[i]}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function YearTable({ report }: { report: Revenue }) {
  return (
    <section className="card overflow-x-auto" aria-label="Year table">
      <table className="w-full min-w-[480px] text-left">
        <thead className="border-b border-neutral-200 text-xs text-neutral-500">
          <tr>
            <th className="px-4 py-2 font-medium">Month</th>
            <th className="px-4 py-2 text-right font-medium">Income</th>
            <th className="px-4 py-2 text-right font-medium">Expenses</th>
            <th className="px-4 py-2 text-right font-medium">Net</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-neutral-100 tabular-nums">
          {(report.months ?? []).map((m) => (
            <tr key={m.month}>
              <td className="px-4 py-2">{formatMonth(`${report.period}-${String(m.month).padStart(2, "0")}`)}</td>
              <td className="px-4 py-2 text-right whitespace-nowrap">{formatTnd(m.income)}</td>
              <td className="px-4 py-2 text-right whitespace-nowrap">{formatTnd(m.expenses)}</td>
              <td className={`px-4 py-2 text-right whitespace-nowrap ${Number(m.net) < 0 ? "text-red-700" : ""}`}>{formatTnd(m.net)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot className="border-t border-neutral-200 font-semibold tabular-nums">
          <tr>
            <td className="px-4 py-2">{report.period}</td>
            <td className="px-4 py-2 text-right whitespace-nowrap">{formatTnd(report.income)}</td>
            <td className="px-4 py-2 text-right whitespace-nowrap">{formatTnd(report.expenses)}</td>
            <td className="px-4 py-2 text-right whitespace-nowrap">{formatTnd(report.net)}</td>
          </tr>
        </tfoot>
      </table>
    </section>
  );
}

function Breakdown({ title, sums, empty }: { title: string; sums: Record<string, string>; empty: string }) {
  const rows = Object.entries(sums);
  return (
    <section className="card" aria-label={title}>
      <h2 className="border-b border-neutral-200 px-4 py-3 font-semibold">{title}</h2>
      <ul className="divide-y divide-neutral-100">
        {rows.length === 0 && <li className="px-4 py-4 text-neutral-500">{empty}</li>}
        {rows.map(([kind, sum]) => (
          <li key={kind} className="flex justify-between gap-3 px-4 py-2">
            <span>{label(kind)}</span>
            <span className="whitespace-nowrap tabular-nums">{formatTnd(sum)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The month before the agency's current one, as "2026-11": the usual month to issue. */
function lastMonth(): string {
  const [year, month] = localDay(new Date()).split("-").map(Number);
  return month === 1 ? `${year - 1}-12` : `${year}-${String(month - 1).padStart(2, "0")}`;
}

export function StatementsScreen() {
  const report = useReport();
  const [query, setQuery] = useState<{ owner: string; month: string } | null>(null);
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const { data: preview, loading } = useLoad(`preview:${query?.owner}:${query?.month}:${version}`, () =>
    query ? previewStatement(query.owner, query.month) : Promise.resolve(null),
  );
  const { data: issued } = useLoad(`statements:${version}`, listStatements);
  const names = useNames((issued ?? []).map((s) => s.owner_id).concat(query ? [query.owner] : []), []);

  async function issue() {
    if (!query) return;
    setBusy(true);
    try {
      await issueStatement(query.owner, query.month);
      setVersion((v) => v + 1);
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader title="Reports" />
      <Tabs tabs={TABS} current="/reports/statements" />
      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <div className="min-w-0 space-y-4">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const form = new FormData(e.currentTarget);
              setQuery({ owner: String(form.get("owner_id")), month: String(form.get("month")) });
            }}
            className="card grid gap-4 p-4 sm:grid-cols-[1fr_11rem_auto] sm:items-end"
          >
            <Field label="Owner">
              <CustomerSelect name="owner_id" />
            </Field>
            <Field label="Month">
              <input name="month" type="month" required defaultValue={lastMonth()} className="input" />
            </Field>
            <button type="submit" className="btn-ghost border border-neutral-200">
              Preview
            </button>
          </form>
          {query && !preview && loading && <TableSkeleton columns={5} rows={3} />}
          {query && preview && (
            <section className="card p-4" aria-label="Preview">
              <div className="mb-3 flex flex-wrap items-center gap-3">
                <h2 className="font-semibold">
                  {names.customer(query.owner)}, {formatMonth(query.month)}
                </h2>
                <span className="text-xs text-neutral-500">Preview: figures as they stand now</span>
                <button type="button" disabled={busy} onClick={() => void issue()} className="btn-primary ml-auto">
                  Issue statement
                </button>
              </div>
              <StatementTable figures={preview} />
            </section>
          )}
        </div>
        <section className="card h-fit" aria-label="Issued statements">
          <h2 className="border-b border-neutral-200 px-4 py-3 font-semibold">Issued</h2>
          <ul className="divide-y divide-neutral-100">
            {!issued && [0, 1].map((i) => <li key={i} className="space-y-2 px-4 py-3"><Bar className="h-4 w-32" /><Bar className="h-3 w-20" /></li>)}
            {issued?.length === 0 && <li className="px-4 py-8 text-center text-neutral-500">No statement issued yet.</li>}
            {issued?.map((s) => (
              <li key={s.id}>
                <Link href={`/reports/statements/${s.id}`} className="flex items-center gap-3 px-4 py-3 hover:bg-neutral-50">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{names.customer(s.owner_id)}</span>
                    <span className="block text-xs text-neutral-500">{formatMonth(s.month.slice(0, 7))}</span>
                  </span>
                  <span className="font-medium whitespace-nowrap tabular-nums">{formatTnd(s.net_due)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </>
  );
}

function StatementTable({ figures }: { figures: StatementFigures }) {
  if (figures.properties.length === 0) return <p className="py-6 text-center text-neutral-500">Nothing collected or spent for this owner that month.</p>;
  const columns = [
    ["rent_collected", "Rent collected"],
    ["management_fee", "Management fee"],
    ["fees", "Other fees"],
    ["expenses", "Expenses"],
  ] as const;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[600px] text-left">
        <thead className="border-b border-neutral-200 text-xs text-neutral-500">
          <tr>
            <th className="py-2 pr-4 font-medium">Property</th>
            {columns.map(([key, name]) => (
              <th key={key} className="px-2 py-2 text-right font-medium">
                {name}
              </th>
            ))}
            <th className="py-2 pl-2 text-right font-medium">Net</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-neutral-100 tabular-nums">
          {figures.properties.map((p) => (
            <tr key={p.property_id}>
              <td className="py-2 pr-4 font-mono text-xs">{p.reference}</td>
              {columns.map(([key]) => (
                <td key={key} className="px-2 py-2 text-right whitespace-nowrap">
                  {formatTnd(p[key])}
                </td>
              ))}
              <td className="py-2 pl-2 text-right whitespace-nowrap">{formatTnd(p.net)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot className="border-t border-neutral-300 font-semibold tabular-nums">
          <tr>
            <td className="py-2 pr-4">Total</td>
            {columns.map(([key]) => (
              <td key={key} className="px-2 py-2 text-right whitespace-nowrap">
                {formatTnd(figures.totals[key])}
              </td>
            ))}
            <td className="py-2 pl-2 text-right whitespace-nowrap">{formatTnd(figures.net_due)}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

export function StatementScreen({ id }: { id: string }) {
  const { agency } = useSession();
  const members = useMembers();
  const { data: statement, failed } = useLoad(`statement:${id}`, () => getStatement(id));
  const names = useNames(statement ? [statement.owner_id] : [], []);
  if (!statement) return failed ? <Empty>This statement could not be loaded.</Empty> : <TableSkeleton columns={5} rows={4} />;
  return (
    <>
      <div className="mb-4 flex items-center justify-between print:hidden">
        <Link href="/reports/statements" className="inline-flex items-center gap-1 text-neutral-600 hover:text-neutral-900">
          <ArrowLeftIcon className="size-4" />
          Owner statements
        </Link>
        <button type="button" onClick={() => window.print()} className="btn-primary">
          <PrinterIcon className="size-4" />
          Print
        </button>
      </div>
      <article className="card mx-auto max-w-3xl p-8 print:border-0 print:p-0">
        <header className="mb-6 flex flex-wrap justify-between gap-4">
          <div>
            <p className="text-xs text-neutral-500">{agency.name}</p>
            <h1 className="text-xl font-semibold">Owner statement</h1>
            <p className="text-neutral-600">{formatMonth(statement.month.slice(0, 7))}</p>
          </div>
          <div className="text-right">
            <p className="text-xs text-neutral-500">Owner</p>
            <p className="font-medium">{names.customer(statement.owner_id)}</p>
          </div>
        </header>
        <StatementTable figures={statement.figures} />
        <div className="mt-6 flex justify-end">
          <div className="rounded-lg bg-primary-50 px-4 py-3 text-right print:bg-transparent">
            <p className="text-xs text-neutral-600">Due to the owner</p>
            <p className="text-lg font-semibold tabular-nums">{formatTnd(statement.net_due)}</p>
          </div>
        </div>
        <p className="mt-8 text-xs text-neutral-500">
          Issued {formatDateTime(statement.issued_at)} by {memberName(members, statement.issued_by)}. The figures are fixed at issue.
        </p>
      </article>
    </>
  );
}

export function UsageScreen() {
  const [days, setDays] = useState(30);
  const { data: usage, loading } = useLoad(`usage:${days}`, () => aiUsage(days));
  const runs = (usage ?? []).reduce((sum, u) => sum + u.runs, 0);
  const errors = (usage ?? []).reduce((sum, u) => sum + u.errors, 0);
  const cost = (usage ?? []).reduce((sum, u) => sum + Number(u.cost_usd), 0);
  const usd = new Intl.NumberFormat("en-GB", { style: "currency", currency: "USD", maximumFractionDigits: 4 });
  const PURPOSES = { operator: "Answering customers", derja: "Writing in Derja", extract_facts: "Learning facts" } as const;

  return (
    <>
      <PageHeader title="Reports">
        <select aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))} className="input w-auto">
          {[7, 30, 90, 365].map((d) => (
            <option key={d} value={d}>
              Last {d} days
            </option>
          ))}
        </select>
      </PageHeader>
      <Tabs tabs={TABS} current="/reports/usage" />
      {!usage ? (
        <TableSkeleton columns={6} rows={3} />
      ) : (
        <div className={`space-y-6 transition-opacity ${loading ? "opacity-60" : ""}`}>
          <div className="grid gap-3 sm:grid-cols-3">
            <Stat name="Model runs" value={runs.toLocaleString("fr-TN")} />
            <Stat name="Errors" value={errors.toLocaleString("fr-TN")} tone={errors > 0 ? "text-red-700" : ""} />
            <Stat name="Cost" value={usd.format(cost)} />
          </div>
          {usage.length === 0 ? (
            <Empty>The agent has not run in this period.</Empty>
          ) : (
            <div className="card overflow-x-auto">
              <table className="w-full min-w-[640px] text-left">
                <thead className="border-b border-neutral-200 text-xs text-neutral-500">
                  <tr>
                    <th className="px-4 py-3 font-medium">Purpose</th>
                    <th className="px-4 py-3 text-right font-medium">Runs</th>
                    <th className="px-4 py-3 text-right font-medium">Errors</th>
                    <th className="px-4 py-3 text-right font-medium">Tokens in</th>
                    <th className="px-4 py-3 text-right font-medium">Tokens out</th>
                    <th className="px-4 py-3 text-right font-medium">Cost</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-neutral-100 tabular-nums">
                  {usage.map((u) => (
                    <tr key={u.purpose}>
                      <td className="px-4 py-3 font-medium">{PURPOSES[u.purpose] ?? label(u.purpose)}</td>
                      <td className="px-4 py-3 text-right">{u.runs.toLocaleString("fr-TN")}</td>
                      <td className={`px-4 py-3 text-right ${u.errors > 0 ? "text-red-700" : ""}`}>{u.errors.toLocaleString("fr-TN")}</td>
                      <td className="px-4 py-3 text-right">{u.input_tokens.toLocaleString("fr-TN")}</td>
                      <td className="px-4 py-3 text-right">{u.output_tokens.toLocaleString("fr-TN")}</td>
                      <td className="px-4 py-3 text-right">{usd.format(Number(u.cost_usd))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </>
  );
}
