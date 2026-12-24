"use client";

import { ChevronLeftIcon, ChevronRightIcon, PlusIcon } from "@heroicons/react/24/outline";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import {
  bookViewing,
  freeSlots,
  listViewings,
  moveViewing,
  OUTCOMES,
  rescheduleViewing,
  viewingFeedback,
  type Member,
  type Outcome,
  type Times,
  type Viewing,
} from "@/lib/api";
import { layoutDay, visibleHours, type Span } from "@/lib/calendar";
import {
  addDays,
  formatDay,
  formatDateTime,
  formatTime,
  formatWeekday,
  localDay,
  minutesOfDay,
  mondayOf,
  zonedIso,
} from "@/lib/format";
import { useLoad, useReport } from "./feedback";
import { CustomerSelect, memberName, MemberSelect, PropertySelect, useMembers, useNames } from "./records";
import { Badge, Bar, Field, label, PageHeader, Sheet } from "./ui";

const HOUR_PX = 56;
const LENGTHS = [30, 45, 60, 90];

type View = "day" | "week";
type Names = ReturnType<typeof useNames>;

const hm = (minutes: number) => `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
const lengthOf = (v: Viewing) => Math.round((Date.parse(v.ends_at) - Date.parse(v.starts_at)) / 60_000);
const spanOf = (v: Viewing): Span => {
  const start = minutesOfDay(v.starts_at);
  return { id: v.id, start, end: start + lengthOf(v) };
};

export function ViewingsScreen(props: { day?: string; view?: string; agent?: string }) {
  const router = useRouter();
  const members = useMembers();
  const today = localDay(new Date());
  const day = props.day && /^\d{4}-\d{2}-\d{2}$/.test(props.day) ? props.day : today;
  const view: View = props.view === "week" ? "week" : "day";
  const agent = props.agent ?? members?.[0]?.user_id ?? "";
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState<Viewing | "new" | null>(null);

  const days = view === "week" ? Array.from({ length: 7 }, (_, i) => addDays(mondayOf(day), i)) : [day];
  const { data: viewings, loading } = useLoad(
    `viewings:${view}:${days[0]}:${view === "week" ? agent : ""}:${version}`,
    async () =>
      view === "week"
        ? agent
          ? (await Promise.all(days.map((d) => listViewings({ day: d, agent_id: agent })))).flat()
          : []
        : listViewings({ day }),
  );
  const names = useNames(
    (viewings ?? []).map((v) => v.customer_id),
    (viewings ?? []).map((v) => v.property_id),
  );
  const go = (changes: { day?: string; view?: View; agent?: string }) => {
    const next = { day, view, agent: props.agent ?? "", ...changes };
    const query = new URLSearchParams({ day: next.day, view: next.view, ...(next.agent ? { agent: next.agent } : {}) });
    router.replace(`/viewings?${query}`, { scroll: false });
  };
  const step = view === "week" ? 7 : 1;

  return (
    <>
      <PageHeader title="Viewings">
        <button type="button" onClick={() => setOpen("new")} className="btn-primary">
          <PlusIcon className="size-4" />
          New viewing
        </button>
      </PageHeader>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="flex items-center">
          <button type="button" onClick={() => go({ day: addDays(day, -step) })} className="btn-ghost p-2" aria-label="Earlier">
            <ChevronLeftIcon className="size-5" />
          </button>
          <button type="button" onClick={() => go({ day: addDays(day, step) })} className="btn-ghost p-2" aria-label="Later">
            <ChevronRightIcon className="size-5" />
          </button>
        </div>
        <button type="button" onClick={() => go({ day: today })} className="btn-ghost border border-neutral-200 py-1.5">
          Today
        </button>
        <input
          type="date"
          aria-label="Day"
          value={day}
          onChange={(e) => e.target.value && go({ day: e.target.value })}
          className="input w-auto py-1.5"
        />
        <h2 className="font-semibold">
          {view === "week" ? `Week of ${formatDay(days[0])}` : formatWeekday(day)}
        </h2>
        <div className="ml-auto flex items-center gap-2">
          {view === "week" && (
            <select aria-label="Agent" value={agent} onChange={(e) => go({ agent: e.target.value })} className="input w-auto max-w-56 py-1.5">
              {members?.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.email ?? m.user_id}
                </option>
              ))}
            </select>
          )}
          <div className="flex rounded-lg border border-neutral-200 p-0.5" role="group" aria-label="View">
            {(["day", "week"] as const).map((v) => (
              <button
                key={v}
                type="button"
                aria-pressed={view === v}
                onClick={() => go({ view: v })}
                className={`rounded-md px-3 py-1 text-xs font-medium ${view === v ? "bg-primary-700 text-white" : "text-neutral-600 hover:bg-neutral-100"}`}
              >
                {label(v)}
              </button>
            ))}
          </div>
        </div>
      </div>

      {!viewings || !members ? (
        <CalendarSkeleton />
      ) : (
        <Calendar
          columns={
            view === "week"
              ? days.map((d) => ({ key: d, title: formatWeekday(d), today: d === today, items: viewings.filter((v) => localDay(v.starts_at) === d) }))
              : members.map((m) => ({ key: m.user_id, title: m.email ?? m.user_id, today: false, items: viewings.filter((v) => v.agent_id === m.user_id) }))
          }
          all={viewings}
          names={names}
          dim={loading}
          onOpen={setOpen}
        />
      )}

      {open === "new" && (
        <Sheet title="New viewing" onClose={() => setOpen(null)}>
          <BookingForm
            members={members}
            day={day}
            agent={agent}
            onSaved={() => {
              setOpen(null);
              setVersion((v) => v + 1);
            }}
          />
        </Sheet>
      )}
      {open && open !== "new" && (
        <Sheet title="Viewing" onClose={() => setOpen(null)}>
          <ViewingDetail
            viewing={open}
            names={names}
            members={members}
            onChanged={(changed) => {
              setOpen(changed);
              setVersion((v) => v + 1);
            }}
          />
        </Sheet>
      )}
    </>
  );
}

type Column = { key: string; title: string; today: boolean; items: Viewing[] };

function Calendar(props: { columns: Column[]; all: Viewing[]; names: Names; dim: boolean; onOpen: (v: Viewing) => void }) {
  const hours = visibleHours(props.all.map(spanOf));
  const height = ((hours.end - hours.start) / 60) * HOUR_PX;
  const marks = Array.from({ length: (hours.end - hours.start) / 60 + 1 }, (_, i) => hours.start + i * 60);
  const y = (minutes: number) => ((minutes - hours.start) / 60) * HOUR_PX;
  if (props.columns.length === 0) return <p className="card px-4 py-12 text-center text-neutral-500">No agents in this agency yet.</p>;
  return (
    <div className={`card overflow-x-auto transition-opacity ${props.dim ? "opacity-60" : ""}`}>
      <div className="flex min-w-fit">
        <div className="sticky left-0 z-10 w-14 shrink-0 border-r border-neutral-200 bg-white">
          <div className="h-10 border-b border-neutral-200" />
          <div className="relative" style={{ height }}>
            {marks.slice(0, -1).map((m) => (
              <span key={m} className="absolute right-2 -translate-y-1/2 text-[11px] text-neutral-400 tabular-nums" style={{ top: y(m) }}>
                {m > hours.start && hm(m)}
              </span>
            ))}
          </div>
        </div>
        {props.columns.map((column) => (
          <div key={column.key} className="w-44 min-w-44 flex-1 border-r border-neutral-100 last:border-r-0">
            <div
              className={`flex h-10 items-center justify-center truncate border-b border-neutral-200 px-2 text-xs font-medium ${
                column.today ? "text-primary-700" : "text-neutral-600"
              }`}
            >
              {column.title}
            </div>
            <div className="relative" style={{ height }}>
              {marks.slice(1, -1).map((m) => (
                <div key={m} className="absolute inset-x-0 border-t border-neutral-100" style={{ top: y(m) }} />
              ))}
              {layoutDay(column.items.map(spanOf)).map((placed) => {
                const v = column.items.find((item) => item.id === placed.id);
                if (!v) return null;
                const muted = v.status === "cancelled" || v.status === "no_show";
                return (
                  <button
                    key={v.id}
                    type="button"
                    onClick={() => props.onOpen(v)}
                    className={`absolute overflow-hidden rounded-md border px-1.5 py-1 text-left text-xs leading-tight ${
                      muted
                        ? "border-neutral-200 bg-neutral-50 text-neutral-500 line-through"
                        : v.status === "confirmed"
                          ? "border-primary-500 bg-primary-50 text-primary-800"
                          : "border-amber-300 bg-amber-50 text-amber-900"
                    }`}
                    style={{
                      top: y(placed.start) + 1,
                      height: Math.max(((placed.end - placed.start) / 60) * HOUR_PX - 2, 20),
                      left: `calc(${(placed.lane / placed.lanes) * 100}% + 2px)`,
                      width: `calc(${100 / placed.lanes}% - 4px)`,
                    }}
                  >
                    <span className="block font-medium tabular-nums">{formatTime(v.starts_at)}</span>
                    <span className="block truncate">{props.names.customer(v.customer_id)}</span>
                    <span className="block truncate opacity-75">{props.names.property(v.property_id)}</span>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

type When = { day: string; time: string; minutes: number; outside: boolean };

/** Day, length and start: the agent's free slots from the API, or any time typed by hand. */
function WhenFields({ agentId, when, onChange }: { agentId: string; when: When; onChange: (when: When) => void }) {
  const { data: slots } = useLoad(`slots:${agentId}:${when.day}:${when.minutes}`, () =>
    agentId && when.day ? freeSlots(agentId, when.day, when.minutes) : Promise.resolve([]),
  );
  return (
    <div className="col-span-2 grid grid-cols-2 gap-4">
      <Field label="Day">
        <input type="date" required value={when.day} onChange={(e) => onChange({ ...when, day: e.target.value, time: "" })} className="input" />
      </Field>
      <Field label="Length">
        <select value={when.minutes} onChange={(e) => onChange({ ...when, minutes: Number(e.target.value) })} className="input">
          {LENGTHS.map((m) => (
            <option key={m} value={m}>
              {m} minutes
            </option>
          ))}
        </select>
      </Field>
      <div className="col-span-2">
        <span className="label">Free times</span>
        <div className="flex flex-wrap gap-1.5">
          {!slots && [0, 1, 2, 3].map((i) => <Bar key={i} className="h-7 w-14 rounded-full" />)}
          {slots?.length === 0 && <p className="text-neutral-500">No free time in the agent&apos;s hours that day.</p>}
          {slots?.map((slot) => {
            const time = hm(minutesOfDay(slot));
            return (
              <button
                key={slot}
                type="button"
                aria-pressed={when.time === time}
                onClick={() => onChange({ ...when, time, outside: false })}
                className={`rounded-full px-2.5 py-1 text-xs font-medium tabular-nums ${
                  when.time === time ? "bg-primary-700 text-white" : "bg-neutral-100 text-neutral-700 hover:bg-neutral-200"
                }`}
              >
                {time}
              </button>
            );
          })}
        </div>
      </div>
      <Field label="Start">
        <input type="time" required value={when.time} onChange={(e) => onChange({ ...when, time: e.target.value })} className="input" />
      </Field>
      <label className="flex items-end gap-2 pb-2">
        <input type="checkbox" checked={when.outside} onChange={(e) => onChange({ ...when, outside: e.target.checked })} />
        Outside working hours
      </label>
    </div>
  );
}

function timesOf(when: When): Times {
  const starts = zonedIso(when.day, when.time);
  const ends = new Date(Date.parse(starts) + when.minutes * 60_000).toISOString();
  return { starts_at: starts, ends_at: ends, outside_hours: when.outside };
}

function BookingForm(props: { members: Member[] | undefined; day: string; agent: string; onSaved: () => void }) {
  const report = useReport();
  const [agentId, setAgentId] = useState(props.agent);
  const [when, setWhen] = useState<When>({ day: props.day, time: "", minutes: 45, outside: false });
  const [busy, setBusy] = useState(false);
  const agent = agentId || props.members?.[0]?.user_id || "";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    try {
      await bookViewing({
        property_id: String(form.get("property_id")),
        customer_id: String(form.get("customer_id")),
        agent_id: agent,
        ...timesOf(when),
      });
      props.onSaved();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-2 gap-4">
      <Field label="Property" className="col-span-2">
        <PropertySelect name="property_id" />
      </Field>
      <Field label="Customer" className="col-span-2">
        <CustomerSelect name="customer_id" />
      </Field>
      <Field label="Agent" className="col-span-2">
        <MemberSelect name="agent_id" members={props.members} value={agent} onChange={setAgentId} />
      </Field>
      <WhenFields agentId={agent} when={when} onChange={setWhen} />
      <button type="submit" disabled={busy || !when.time} className="btn-primary col-span-2">
        Book viewing
      </button>
    </form>
  );
}

function ViewingDetail(props: { viewing: Viewing; names: Names; members: Member[] | undefined; onChanged: (v: Viewing) => void }) {
  const { viewing: v, names } = props;
  const report = useReport();
  const [mode, setMode] = useState<"reschedule" | "feedback" | null>(null);
  const [busy, setBusy] = useState(false);
  const live = v.status === "scheduled" || v.status === "confirmed";

  async function run(action: () => Promise<Viewing>) {
    setBusy(true);
    try {
      props.onChanged(await action());
      setMode(null);
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  const details: [string, string][] = [
    ["Customer", names.customer(v.customer_id)],
    ["Property", names.property(v.property_id)],
    ["Agent", memberName(props.members, v.agent_id)],
    ["When", `${formatDateTime(v.starts_at)} to ${formatTime(v.ends_at)}`],
  ];
  return (
    <div className="space-y-5">
      <div className="flex items-center gap-2">
        <Badge value={v.status} />
        {v.outcome && <Badge value={v.outcome} />}
      </div>
      <dl className="space-y-3">
        {details.map(([name, value]) => (
          <div key={name}>
            <dt className="text-xs text-neutral-500">{name}</dt>
            <dd>{value}</dd>
          </div>
        ))}
        {v.feedback && (
          <div>
            <dt className="text-xs text-neutral-500">Feedback</dt>
            <dd className="whitespace-pre-wrap">{v.feedback}</dd>
          </div>
        )}
      </dl>
      {live && (
        <div className="flex flex-wrap gap-2">
          {v.status === "scheduled" && (
            <button type="button" disabled={busy} onClick={() => void run(() => moveViewing(v.id, "confirm"))} className="btn-primary">
              Confirm
            </button>
          )}
          <button type="button" disabled={busy} onClick={() => setMode("feedback")} className="btn-ghost border border-neutral-200">
            Record feedback
          </button>
          <button type="button" disabled={busy} onClick={() => setMode("reschedule")} className="btn-ghost border border-neutral-200">
            Reschedule
          </button>
          <button type="button" disabled={busy} onClick={() => void run(() => moveViewing(v.id, "no-show"))} className="btn-ghost">
            No-show
          </button>
          <button type="button" disabled={busy} onClick={() => void run(() => moveViewing(v.id, "cancel"))} className="btn-ghost text-red-700">
            Cancel viewing
          </button>
        </div>
      )}
      {mode === "reschedule" && <RescheduleForm viewing={v} busy={busy} onSubmit={(times) => void run(() => rescheduleViewing(v.id, times))} />}
      {mode === "feedback" && (
        <FeedbackForm busy={busy} onSubmit={(fields) => void run(() => viewingFeedback(v.id, fields))} />
      )}
    </div>
  );
}

function RescheduleForm({ viewing, busy, onSubmit }: { viewing: Viewing; busy: boolean; onSubmit: (times: Times) => void }) {
  const [when, setWhen] = useState<When>({
    day: localDay(viewing.starts_at),
    time: "",
    minutes: LENGTHS.includes(lengthOf(viewing)) ? lengthOf(viewing) : 45,
    outside: false,
  });
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(timesOf(when));
      }}
      className="grid grid-cols-2 gap-4 border-t border-neutral-200 pt-4"
    >
      <WhenFields agentId={viewing.agent_id} when={when} onChange={setWhen} />
      <button type="submit" disabled={busy || !when.time} className="btn-primary col-span-2">
        Move viewing
      </button>
    </form>
  );
}

function FeedbackForm(props: {
  busy: boolean;
  onSubmit: (fields: { outcome: Outcome; feedback: string | null; rejected_features: string[] }) => void;
}) {
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        props.onSubmit({
          outcome: form.get("outcome") as Outcome,
          feedback: String(form.get("feedback")).trim() || null,
          rejected_features: String(form.get("rejected"))
            .split(",")
            .map((f) => f.trim())
            .filter(Boolean),
        });
      }}
      className="space-y-4 border-t border-neutral-200 pt-4"
    >
      <Field label="Outcome">
        <select name="outcome" required defaultValue="interested" className="input">
          {OUTCOMES.map((o) => (
            <option key={o} value={o}>
              {label(o)}
            </option>
          ))}
        </select>
      </Field>
      <Field label="What the customer said">
        <textarea name="feedback" rows={3} maxLength={5000} className="input" />
      </Field>
      <Field label="What put them off (comma separated)">
        <input name="rejected" placeholder="no lift, no parking" className="input" />
        <span className="mt-1 block text-xs text-neutral-500">Remembered so the agent stops offering it.</span>
      </Field>
      <button type="submit" disabled={props.busy} className="btn-primary w-full">
        Save feedback
      </button>
    </form>
  );
}

function CalendarSkeleton() {
  return (
    <div className="card flex gap-4 p-4" aria-busy="true">
      <div className="w-10 space-y-10 pt-10">
        {[0, 1, 2, 3, 4].map((i) => (
          <Bar key={i} className="h-3 w-8" />
        ))}
      </div>
      {[0, 1, 2].map((c) => (
        <div key={c} className="flex-1 space-y-3">
          <Bar className="mx-auto h-4 w-24" />
          <Bar className={`h-16 w-full ${c === 1 ? "mt-20" : "mt-6"}`} />
          <Bar className="h-12 w-full" />
        </div>
      ))}
    </div>
  );
}
