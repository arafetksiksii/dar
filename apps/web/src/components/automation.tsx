"use client";

import { BellIcon, CheckIcon } from "@heroicons/react/24/outline";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import {
  ApiError,
  changeAutomation,
  getAutomation,
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  type AutomationSettings,
  type Notification,
} from "@/lib/api";
import { notificationHref, readDays } from "@/lib/automation";
import { formatDateTime } from "@/lib/format";
import { useLoad, useReport, useTick } from "./feedback";
import { useSession } from "./session";
import { Badge, Bar, Empty, Field, label, PageHeader, Tabs } from "./ui";

const POLL_MS = 30_000;
// Marking read on the notifications page tells the bell to count again now, not at its next poll.
const CHANGED = "dar:notifications";
const changed = () => window.dispatchEvent(new Event(CHANGED));

/** The header's bell: how many notifications the member has not read yet. */
export function NotificationBell() {
  const tick = useTick(POLL_MS);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const bump = () => setVersion((v) => v + 1);
    window.addEventListener(CHANGED, bump);
    return () => window.removeEventListener(CHANGED, bump);
  }, []);
  // ponytail: counts up to 100 unread; a count endpoint when agencies routinely pass that.
  const { data: unread } = useLoad(`bell:${tick}:${version}`, () => listNotifications(true, 100));
  const count = unread?.length ?? 0;
  return (
    <Link
      href="/notifications"
      className="btn-ghost relative p-2"
      aria-label={count ? `Notifications, ${count} unread` : "Notifications"}
      title="Notifications"
    >
      <BellIcon className="size-5" />
      {count > 0 && (
        <span className="absolute top-0.5 right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-semibold text-white tabular-nums">
          {count > 99 ? "99+" : count}
        </span>
      )}
    </Link>
  );
}

export function NotificationsScreen({ all }: { all: boolean }) {
  const report = useReport();
  const tick = useTick(POLL_MS);
  const [version, setVersion] = useState(0);
  const { data: notifications } = useLoad(`notifications:${all}:${tick}:${version}`, () => listNotifications(!all, 200));
  const [busy, setBusy] = useState(false);

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    try {
      await work();
      setVersion((v) => v + 1);
      changed();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader title="Notifications">
        <Link href="/settings/automation" className="btn-ghost border border-neutral-200">
          Automation
        </Link>
        <button type="button" disabled={busy || !notifications?.some((n) => !n.read_at)} onClick={() => void act(markAllNotificationsRead)} className="btn-primary">
          <CheckIcon className="size-4" />
          Mark all read
        </button>
      </PageHeader>
      <Tabs
        current={all ? "/notifications?all=1" : "/notifications"}
        tabs={[
          { href: "/notifications", name: "Unread" },
          { href: "/notifications?all=1", name: "All" },
        ]}
      />
      {!notifications && <RowsSkeleton />}
      {notifications?.length === 0 && <Empty>{all ? "Nothing yet. Dar writes here when something needs a person." : "All caught up."}</Empty>}
      {notifications && notifications.length > 0 && (
        <ul className="card divide-y divide-neutral-100">
          {notifications.map((n) => (
            <NotificationRow key={n.id} notification={n} busy={busy} onRead={() => void act(() => markNotificationRead(n.id))} />
          ))}
        </ul>
      )}
    </>
  );
}

function NotificationRow({ notification: n, busy, onRead }: { notification: Notification; busy: boolean; onRead: () => void }) {
  const href = notificationHref(n.link);
  return (
    <li className={`flex flex-wrap items-start gap-x-4 gap-y-2 px-4 py-3 ${n.read_at ? "" : "bg-primary-50/40"}`}>
      <span className={`mt-1.5 size-2 shrink-0 rounded-full ${n.read_at ? "bg-transparent" : "bg-primary-700"}`} aria-hidden />
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{n.title}</span>
          <span className="text-xs text-neutral-500">{label(n.kind)}</span>
          {!n.user_id && <Badge value="team" />}
        </span>
        <span className="mt-0.5 block break-words whitespace-pre-wrap text-neutral-600">{n.body}</span>
        <span className="mt-1 block text-xs text-neutral-500">{formatDateTime(n.created_at)}</span>
      </span>
      <span className="flex items-center gap-2">
        {href && (
          <Link href={href} onClick={() => !n.read_at && onRead()} className="btn-ghost border border-neutral-200">
            Open
          </Link>
        )}
        {!n.read_at && (
          <button type="button" disabled={busy} onClick={onRead} className="btn-ghost">
            Mark read
          </button>
        )}
      </span>
    </li>
  );
}

type Job = {
  name: string;
  note: string;
  switch: keyof AutomationSettings;
  fields: { key: keyof AutomationSettings; label: string; min: number; max: number }[];
};

const JOBS: Job[] = [
  {
    name: "Rent reminders",
    note: "Tenants hear before rent is due, then again on each overdue day; staff are told too.",
    switch: "auto_rent_reminders",
    fields: [{ key: "rent_reminder_days_before", label: "Days before it is due", min: 0, max: 60 }],
  },
  {
    name: "Viewing reminders",
    note: "Customers are reminded the day before and asked to confirm; staff hear of visits still unconfirmed.",
    switch: "auto_viewing_reminders",
    fields: [{ key: "viewing_confirm_hours", label: "Alert staff this many hours before an unconfirmed visit", min: 1, max: 168 }],
  },
  {
    name: "Lease renewals",
    note: "Tenants are asked whether they will renew, and staff act on the answer.",
    switch: "auto_renewals",
    fields: [{ key: "renewal_lead_days", label: "Days before the lease ends", min: 1, max: 365 }],
  },
  {
    name: "Lead recovery",
    note: "When a property frees up or gets cheaper, it is offered to past enquirers it fits.",
    switch: "auto_lead_recovery",
    fields: [{ key: "lead_recovery_limit", label: "Customers offered each property", min: 1, max: 50 }],
  },
  {
    name: "Unanswered enquiries",
    note: "Staff hear of a customer still waiting for a reply.",
    switch: "auto_unanswered_alerts",
    fields: [{ key: "unanswered_minutes", label: "Minutes without a reply", min: 5, max: 10_080 }],
  },
  {
    name: "Stale listings",
    note: "Staff hear of an available property nobody has visited.",
    switch: "auto_stale_listings",
    fields: [{ key: "stale_listing_days", label: "Days without a viewing", min: 1, max: 365 }],
  },
];

export function AutomationScreen() {
  const { agency } = useSession();
  const report = useReport();
  const [version, setVersion] = useState(0);
  const { data: settings } = useLoad(`automation:${version}`, getAutomation);
  const [busy, setBusy] = useState(false);
  const admin = agency.role === "owner" || agency.role === "manager";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const overdue = readDays(String(form.get("rent_overdue_days") ?? ""));
    if ("error" in overdue) return report(new ApiError(`Overdue notices: ${overdue.error}`, 422, null));
    const changes: Partial<AutomationSettings> = { rent_overdue_days: overdue.days };
    for (const job of JOBS) {
      Object.assign(changes, { [job.switch]: form.get(job.switch) === "on" });
      for (const field of job.fields) Object.assign(changes, { [field.key]: Number(form.get(field.key)) });
    }
    setBusy(true);
    try {
      await changeAutomation(changes);
      setVersion((v) => v + 1);
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader title="Automation">
        <Link href="/settings" className="btn-ghost border border-neutral-200">
          Settings
        </Link>
      </PageHeader>
      <p className="mb-4 max-w-2xl text-neutral-600">
        What Dar does on its own, and when. Each job runs by itself unless it is switched off here.
        {!admin && " Only an owner or a manager can change these."}
      </p>
      {!settings ? (
        <div className="card divide-y divide-neutral-100" aria-busy="true">
          {JOBS.map((job) => (
            <div key={job.name} className="flex items-center gap-4 px-4 py-4">
              <span className="flex-1 space-y-2">
                <Bar className="h-4 w-40" />
                <Bar className="h-3 w-72" />
              </span>
              <Bar className="h-9 w-24" />
            </div>
          ))}
        </div>
      ) : (
        <form key={version} onSubmit={submit} aria-label="Automation">
          <fieldset disabled={!admin} className="card divide-y divide-neutral-100">
            {JOBS.map((job) => (
              <div key={job.name} className="grid gap-3 px-4 py-4 sm:grid-cols-[1fr_18rem]">
                <label className="flex items-start gap-3">
                  <input name={job.switch} type="checkbox" defaultChecked={Boolean(settings[job.switch])} className="mt-1 size-4 accent-primary-700" />
                  <span>
                    <span className="block font-medium">{job.name}</span>
                    <span className="block text-xs text-neutral-500">{job.note}</span>
                  </span>
                </label>
                <div className="space-y-3">
                  {job.fields.map((field) => (
                    <Field key={field.key} label={field.label}>
                      <input
                        name={field.key}
                        type="number"
                        required
                        min={field.min}
                        max={field.max}
                        defaultValue={Number(settings[field.key])}
                        className="input tabular-nums"
                      />
                    </Field>
                  ))}
                  {job.switch === "auto_rent_reminders" && (
                    <Field label="Overdue notices, days after it is due">
                      <input name="rent_overdue_days" required defaultValue={settings.rent_overdue_days.join(", ")} placeholder="3, 10, 30" className="input tabular-nums" />
                    </Field>
                  )}
                </div>
              </div>
            ))}
          </fieldset>
          {admin && (
            <div className="mt-4 flex justify-end">
              <button type="submit" disabled={busy} className="btn-primary">
                Save automation
              </button>
            </div>
          )}
        </form>
      )}
    </>
  );
}

function RowsSkeleton() {
  return (
    <div className="card divide-y divide-neutral-100" aria-busy="true">
      {[0, 1, 2, 3].map((row) => (
        <div key={row} className="space-y-2 px-4 py-4">
          <Bar className={`h-4 ${row % 2 ? "w-56" : "w-40"}`} />
          <Bar className={`h-3 ${row % 2 ? "w-72" : "w-96"}`} />
        </div>
      ))}
    </div>
  );
}
