"use client";

import { ArrowPathIcon, ChevronLeftIcon, ChevronRightIcon, PlayIcon, PlusIcon } from "@heroicons/react/24/outline";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import {
  ApiError,
  cancelPost,
  connectDestination,
  DESTINATIONS,
  disconnectDestination,
  listCalendar,
  listContent,
  listPublications,
  listPublishingConnections,
  PUBLICATION_STATUSES,
  runDuePosts,
  schedulePost,
  syncAll,
  type Destination,
  type PublicationStatus,
  type PublishingConnection,
} from "@/lib/api";
import { addDays, formatDateTime, formatTime, formatWeekday, localDay, mondayOf, zonedIso } from "@/lib/format";
import { DESTINATION_RULES } from "@/lib/listings";
import { useLoad, useReport } from "./feedback";
import { PropertySelect, useNames } from "./records";
import { useSession } from "./session";
import { Badge, Bar, Empty, Field, label, PageHeader, Sheet, TableSkeleton, Tabs } from "./ui";

const destinationName = (d: Destination) => DESTINATION_RULES[d].label;

export function PublishingScreen({ tab }: { tab: string | undefined }) {
  const current = tab === "calendar" || tab === "connections" ? tab : "publications";
  return (
    <>
      <PageHeader title="Listings" />
      <Tabs
        current={current === "publications" ? "/listings" : `/listings?tab=${current}`}
        tabs={[
          { href: "/listings", name: "Publications" },
          { href: "/listings?tab=calendar", name: "Calendar" },
          { href: "/listings?tab=connections", name: "Connections" },
        ]}
      />
      {current === "publications" && <PublicationsTab />}
      {current === "calendar" && <CalendarTab />}
      {current === "connections" && <ConnectionsTab />}
    </>
  );
}

function PublicationsTab() {
  const report = useReport();
  const [destination, setDestination] = useState<Destination | "">("");
  const [status, setStatus] = useState<PublicationStatus | "">("");
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const { data: publications, loading } = useLoad(`all-publications:${destination}:${status}:${version}`, () =>
    listPublications({ destination, status }),
  );
  const names = useNames([], (publications ?? []).map((p) => p.property_id));

  async function sync() {
    setBusy(true);
    try {
      await syncAll();
      setVersion((v) => v + 1);
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="mb-4 flex flex-wrap gap-2">
        <select aria-label="Destination" value={destination} onChange={(e) => setDestination(e.target.value as Destination | "")} className="input w-auto">
          <option value="">Every destination</option>
          {DESTINATIONS.map((d) => (
            <option key={d} value={d}>
              {destinationName(d)}
            </option>
          ))}
        </select>
        <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value as PublicationStatus | "")} className="input w-auto">
          <option value="">Any status</option>
          {PUBLICATION_STATUSES.map((s) => (
            <option key={s} value={s}>
              {label(s)}
            </option>
          ))}
        </select>
        <button type="button" disabled={busy} onClick={() => void sync()} className="btn-ghost ml-auto border border-neutral-200">
          <ArrowPathIcon className="size-4" />
          Sync every listing
        </button>
      </div>
      {!publications && <TableSkeleton columns={4} />}
      {publications?.length === 0 && <Empty>Nothing published yet. Publish a property from its page.</Empty>}
      {publications && publications.length > 0 && (
        <div className={`card overflow-x-auto transition-opacity ${loading ? "opacity-60" : ""}`}>
          <table className="w-full min-w-[720px] text-left">
            <thead className="border-b border-neutral-200 text-xs text-neutral-500">
              <tr>
                <th className="px-4 py-3 font-medium">Property</th>
                <th className="px-4 py-3 font-medium">Destination</th>
                <th className="px-4 py-3 font-medium">Status</th>
                <th className="px-4 py-3 font-medium">Updated</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100">
              {publications.map((p) => (
                <tr key={p.id} className="hover:bg-neutral-50">
                  <td className="px-4 py-3">
                    <Link href={`/properties/${p.property_id}`} className="font-medium hover:underline">
                      {names.property(p.property_id)}
                    </Link>
                  </td>
                  <td className="px-4 py-3">{destinationName(p.destination)}</td>
                  <td className="px-4 py-3">
                    <Badge value={p.status} />
                    {p.error && <p className="mt-1 max-w-sm text-xs text-red-700">{p.error}</p>}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-neutral-500">{formatDateTime(p.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function CalendarTab() {
  const report = useReport();
  const [monday, setMonday] = useState(() => mondayOf(localDay(new Date())));
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(false);
  const [scheduling, setScheduling] = useState(false);
  const days = Array.from({ length: 7 }, (_, n) => addDays(monday, n));
  const { data: posts } = useLoad(`calendar:${monday}:${version}`, () =>
    listCalendar(zonedIso(monday, "00:00"), zonedIso(addDays(monday, 7), "00:00")),
  );
  const names = useNames([], (posts ?? []).map((p) => p.property_id));

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    try {
      await work();
      setVersion((v) => v + 1);
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => setMonday(addDays(monday, -7))} className="btn-ghost p-2" aria-label="Previous week">
          <ChevronLeftIcon className="size-5" />
        </button>
        <span className="font-medium">
          {formatWeekday(days[0])} to {formatWeekday(days[6])}
        </span>
        <button type="button" onClick={() => setMonday(addDays(monday, 7))} className="btn-ghost p-2" aria-label="Next week">
          <ChevronRightIcon className="size-5" />
        </button>
        <div className="ml-auto flex gap-2">
          <button type="button" disabled={busy} onClick={() => void act(runDuePosts)} className="btn-ghost border border-neutral-200" title="Post everything whose time has come">
            <PlayIcon className="size-4" />
            Post what is due
          </button>
          <button type="button" onClick={() => setScheduling(true)} className="btn-primary">
            <PlusIcon className="size-4" />
            Schedule a post
          </button>
        </div>
      </div>
      <ol className="card divide-y divide-neutral-100">
        {days.map((day) => {
          const today = posts?.filter((p) => localDay(p.run_at) === day);
          return (
            <li key={day} className="grid gap-2 px-4 py-3 sm:grid-cols-[9rem_1fr]">
              <span className={`font-medium ${day === localDay(new Date()) ? "text-primary-800" : "text-neutral-600"}`}>{formatWeekday(day)}</span>
              <ul className="space-y-2">
                {!posts && <Bar className="h-4 w-56" />}
                {today?.length === 0 && <li className="text-neutral-400">Nothing planned</li>}
                {today?.map((p) => (
                  <li key={p.id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    <span className="tabular-nums text-neutral-500">{formatTime(p.run_at)}</span>
                    <span className="font-medium">{destinationName(p.destination)}</span>
                    <Link href={`/properties/${p.property_id}`} className="min-w-0 truncate hover:underline">
                      {names.property(p.property_id)}
                    </Link>
                    <Badge value={p.status} />
                    {p.error && <span className="text-xs text-red-700">{p.error}</span>}
                    {p.status === "scheduled" && (
                      <button type="button" disabled={busy} onClick={() => void act(() => cancelPost(p.id))} className="btn-ghost ml-auto px-2 py-1 text-xs text-red-700">
                        Cancel
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </li>
          );
        })}
      </ol>
      {scheduling && (
        <Sheet title="Schedule a post" onClose={() => setScheduling(false)}>
          <ScheduleForm
            onScheduled={() => {
              setScheduling(false);
              setVersion((v) => v + 1);
            }}
          />
        </Sheet>
      )}
    </>
  );
}

/** A post for the calendar; from a copy card it arrives with the property, destination and copy chosen. */
export function ScheduleForm(props: { propertyId?: string; destination?: Destination; contentId?: string; onScheduled: () => void }) {
  const report = useReport();
  const [busy, setBusy] = useState(false);
  const [propertyId, setPropertyId] = useState(props.propertyId ?? "");
  const [destination, setDestination] = useState<Destination>(props.destination ?? "facebook");
  const { data: approved } = useLoad(`approved:${propertyId}:${destination}`, () =>
    propertyId ? listContent(propertyId, { destination, status: "approved" }) : Promise.resolve([]),
  );

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const runAt = zonedIso(String(form.get("day")), String(form.get("time")));
    if (Date.parse(runAt) < Date.now()) return report(new ApiError("Pick a time that has not passed.", 422, null));
    setBusy(true);
    try {
      await schedulePost({
        property_id: propertyId,
        destination,
        content_id: String(form.get("content_id") ?? "") || null,
        run_at: runAt,
      });
      props.onScheduled();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-2 gap-4">
      <Field label="Property" className="col-span-2">
        <PropertySelect name="property_id" defaultValue={props.propertyId} onChange={(p) => setPropertyId(p?.id ?? "")} />
      </Field>
      <Field label="Destination" className="col-span-2">
        <select name="destination" value={destination} onChange={(e) => setDestination(e.target.value as Destination)} className="input">
          {DESTINATIONS.map((d) => (
            <option key={d} value={d}>
              {destinationName(d)}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Copy" className="col-span-2">
        {approved ? (
          <select key={`${propertyId}:${destination}`} name="content_id" defaultValue={props.contentId ?? ""} className="input">
            <option value="">The latest approved copy when it posts</option>
            {approved.map((c) => (
              <option key={c.id} value={c.id}>
                {formatDateTime(c.created_at)}: {c.body.slice(0, 60)}
              </option>
            ))}
          </select>
        ) : (
          <Bar className="h-9.5 w-full" />
        )}
      </Field>
      <Field label="Day">
        <input name="day" type="date" required defaultValue={localDay(new Date())} className="input" />
      </Field>
      <Field label="Time">
        <input name="time" type="time" required defaultValue="10:00" className="input" />
      </Field>
      <div className="col-span-2 flex justify-end pt-2">
        <button type="submit" disabled={busy || !propertyId} className="btn-primary">
          Schedule
        </button>
      </div>
    </form>
  );
}

function ConnectionsTab() {
  const { agency } = useSession();
  const [version, setVersion] = useState(0);
  const { data: connections } = useLoad(`publishing-connections:${version}`, listPublishingConnections);
  const admin = agency.role === "owner" || agency.role === "manager";
  const connectable = DESTINATIONS.filter((d) => DESTINATION_RULES[d].kind !== "manual");

  return (
    <>
      <p className="mb-4 max-w-2xl text-neutral-600">
        Dar posts to these for you. Portals with no connection are posted by hand from each property&apos;s page.
        {!admin && " Only an owner or a manager can connect them."}
      </p>
      <ul className="space-y-4">
        {connectable.map((d) => (
          <ConnectionCard
            key={d}
            destination={d}
            connection={connections?.find((c) => c.destination === d)}
            loading={!connections}
            admin={admin}
            onChanged={() => setVersion((v) => v + 1)}
          />
        ))}
      </ul>
    </>
  );
}

function ConnectionCard(props: {
  destination: Destination;
  connection: PublishingConnection | undefined;
  loading: boolean;
  admin: boolean;
  onChanged: () => void;
}) {
  const report = useReport();
  const [busy, setBusy] = useState(false);
  // A feed URL carries its token and is only ever shown in the answer that made it.
  const [feedUrl, setFeedUrl] = useState<string | null>(null);
  const { destination: d, connection: c } = props;
  const feed = DESTINATION_RULES[d].kind === "feed";

  async function act(work: () => Promise<PublishingConnection | void>) {
    setBusy(true);
    try {
      const saved = await work();
      setFeedUrl(saved?.feed_url ?? null);
      props.onChanged();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    const settingsText = String(form.get("settings") ?? "").trim();
    let settings: Record<string, unknown> = {};
    if (settingsText) {
      try {
        settings = JSON.parse(settingsText) as Record<string, unknown>;
      } catch {
        return report(new ApiError("Settings must be JSON, like {\"phone\": \"+216...\"}.", 422, null));
      }
    }
    void act(async () => {
      const saved = await connectDestination(d, {
        account_id: String(form.get("account_id")).trim(),
        token: String(form.get("token")).trim(),
        settings,
      });
      element.reset();
      return saved;
    });
  }

  return (
    <li className="card p-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className="font-semibold">{destinationName(d)}</span>
        {props.loading ? <Bar className="h-5 w-20 rounded-full" /> : <Badge value={c?.connected ? "connected" : "not_connected"} />}
        {c?.account_id && <span className="text-xs text-neutral-500">Account {c.account_id}</span>}
        {props.admin && c && (
          <button type="button" disabled={busy} onClick={() => void act(() => disconnectDestination(d))} className="btn-ghost ml-auto text-red-700">
            Disconnect
          </button>
        )}
      </div>
      {feedUrl && (
        <div className="mt-3 rounded-lg border border-primary-100 bg-primary-50 p-3">
          <p className="text-xs text-primary-800">Give this address to {destinationName(d)}. It is shown only now; making a new one cuts off the old.</p>
          <p className="mt-1 font-mono text-xs break-all">{feedUrl}</p>
        </div>
      )}
      {props.admin &&
        (feed ? (
          <button type="button" disabled={busy} onClick={() => void act(() => connectDestination(d, { account_id: null, token: null, settings: {} }))} className="btn-ghost mt-3 border border-neutral-200">
            {c?.connected ? "Make a new feed address" : "Make the feed address"}
          </button>
        ) : (
          <form onSubmit={submit} className="mt-3 grid gap-3 sm:grid-cols-2">
            <Field label={ACCOUNT_LABELS[d] ?? "Account id"}>
              <input name="account_id" required maxLength={64} defaultValue={c?.account_id ?? ""} className="input" />
            </Field>
            <Field label={d === "tayara" ? "App token" : "Page token"}>
              <input name="token" type="password" required minLength={8} maxLength={2000} autoComplete="off" spellCheck={false} className="input" />
            </Field>
            {d === "tayara" && (
              <Field label="Settings (JSON: subcategory ids, phone)" className="sm:col-span-2">
                <textarea name="settings" rows={3} defaultValue={c ? JSON.stringify(c.settings) : ""} className="input font-mono text-xs" />
              </Field>
            )}
            <div className="flex items-end justify-between gap-3 sm:col-span-2">
              <span className="text-xs text-neutral-500">The token is stored encrypted and never shown again.</span>
              <button type="submit" disabled={busy} className="btn-primary">
                {c?.connected ? "Replace" : "Connect"}
              </button>
            </div>
          </form>
        ))}
    </li>
  );
}

const ACCOUNT_LABELS: Partial<Record<Destination, string>> = {
  tayara: "User id",
  facebook: "Page id",
  instagram: "Professional account id",
};
