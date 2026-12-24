"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { ApiError, changeSettings, connectWhatsApp, getSettings, listChannels, type AgencySettings, type Week } from "@/lib/api";
import { formatDate, setTimeZone } from "@/lib/format";
import { readWindows, WEEKDAY_NAMES, WEEKDAYS, windowsText } from "@/lib/hours";
import { useLoad, useReport } from "./feedback";
import { useMembers } from "./records";
import { useSession } from "./session";
import { Badge, Bar, Field, PageHeader } from "./ui";

const DEFAULT = "default";

function AgencySection({ admin }: { admin: boolean }) {
  const report = useReport();
  const [version, setVersion] = useState(0);
  const { data: settings } = useLoad(`agency-settings:${version}`, getSettings);
  const [busy, setBusy] = useState(false);

  async function save(changes: Partial<AgencySettings>) {
    setBusy(true);
    try {
      const saved = await changeSettings(changes);
      setTimeZone(saved.time_zone);
      setVersion((v) => v + 1);
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  if (!settings)
    return (
      <div className="mb-6 grid gap-6 lg:grid-cols-[1fr_24rem]" aria-busy="true">
        <div className="card space-y-3 p-4">
          <Bar className="h-5 w-32" />
          {WEEKDAYS.map((d) => (
            <Bar key={d} className="h-9 w-full" />
          ))}
        </div>
        <div className="card h-fit space-y-3 p-4">
          <Bar className="h-5 w-24" />
          <Bar className="h-9 w-full" />
          <Bar className="h-9 w-full" />
        </div>
      </div>
    );
  return (
    <div className="mb-6 grid gap-6 lg:grid-cols-[1fr_24rem]">
      <HoursForm key={`hours:${version}`} settings={settings} admin={admin} busy={busy} onSave={(hours) => void save({ working_hours: hours })} />
      <AgencyForm key={`agency:${version}`} settings={settings} admin={admin} busy={busy} onSave={(changes) => void save(changes)} />
    </div>
  );
}

function AgencyForm(props: { settings: AgencySettings; admin: boolean; busy: boolean; onSave: (changes: Partial<AgencySettings>) => void }) {
  const report = useReport();
  const zones = Intl.supportedValuesOf("timeZone");
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        const rate = (name: string) => String(form.get(name)).trim().replace(",", ".");
        const rates = ["seller_fee_rate", "buyer_fee_rate", "management_fee_rate"].map(rate);
        if (rates.some((r) => !/^\d{1,3}(\.\d{1,3})?$/.test(r) || Number(r) > 100))
          return report(new ApiError("Rates are percentages from 0 to 100, with at most 3 decimals.", 422, null));
        props.onSave({
          time_zone: String(form.get("time_zone")),
          seller_fee_rate: rates[0],
          buyer_fee_rate: rates[1],
          management_fee_rate: rates[2],
        });
      }}
      className="card h-fit space-y-4 p-4"
      aria-label="Agency"
    >
      <h2 className="font-semibold">Agency</h2>
      <fieldset disabled={!props.admin} className="space-y-4">
        <Field label="Time zone">
          <select name="time_zone" defaultValue={props.settings.time_zone} className="input">
            {(zones.includes(props.settings.time_zone) ? zones : [props.settings.time_zone, ...zones]).map((z) => (
              <option key={z} value={z}>
                {z.replace(/_/g, " ")}
              </option>
            ))}
          </select>
        </Field>
        <div className="grid grid-cols-3 gap-3">
          <Field label="Seller's fee (%)">
            <input name="seller_fee_rate" required inputMode="decimal" defaultValue={Number(props.settings.seller_fee_rate)} className="input tabular-nums" />
          </Field>
          <Field label="Buyer's fee (%)">
            <input name="buyer_fee_rate" required inputMode="decimal" defaultValue={Number(props.settings.buyer_fee_rate)} className="input tabular-nums" />
          </Field>
          <Field label="Management (%)">
            <input
              name="management_fee_rate"
              required
              inputMode="decimal"
              defaultValue={Number(props.settings.management_fee_rate)}
              className="input tabular-nums"
            />
          </Field>
        </div>
        <p className="text-xs text-neutral-500">New sales and leases start from these rates; each deal can agree its own.</p>
        {props.admin && (
          <button type="submit" disabled={props.busy} className="btn-primary w-full">
            Save agency settings
          </button>
        )}
      </fieldset>
      {!props.admin && <p className="text-xs text-neutral-500">Only an owner or a manager can change these.</p>}
    </form>
  );
}

function HoursForm(props: { settings: AgencySettings; admin: boolean; busy: boolean; onSave: (hours: Record<string, Week>) => void }) {
  const report = useReport();
  const members = useMembers();
  const [who, setWho] = useState(DEFAULT);
  const hours = props.settings.working_hours;
  const own = who === DEFAULT || who in hours;
  const week = hours[who] ?? hours[DEFAULT] ?? {};

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const next: Week = {};
    for (const day of WEEKDAYS) {
      const read = readWindows(String(form.get(day) ?? ""));
      if ("error" in read) return report(new ApiError(`${WEEKDAY_NAMES[day]}: ${read.error}`, 422, null));
      next[day] = read.windows;
    }
    props.onSave({ ...hours, [who]: next });
  }

  function followAgency() {
    const rest = { ...hours };
    delete rest[who];
    props.onSave(rest);
  }

  return (
    <form key={who} onSubmit={submit} className="card space-y-4 p-4" aria-label="Working hours">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-semibold">Working hours</h2>
        <select aria-label="Whose hours" value={who} onChange={(e) => setWho(e.target.value)} className="input ml-auto w-auto max-w-64 py-1.5">
          <option value={DEFAULT}>The agency (everyone)</option>
          {members?.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.email ?? m.user_id}
              {m.user_id in hours ? " (own hours)" : ""}
            </option>
          ))}
        </select>
      </div>
      <p className="text-xs text-neutral-500">
        Viewings are offered inside these hours. Write each day as 09:00-13:00, 14:00-18:00; leave it empty for a day off.
        {!own && " This member follows the agency's hours; saving gives them their own."}
      </p>
      <fieldset disabled={!props.admin} className="space-y-2">
        {WEEKDAYS.map((day) => (
          <label key={day} className="grid grid-cols-[7rem_1fr] items-center gap-3">
            <span className="text-neutral-600">{WEEKDAY_NAMES[day]}</span>
            <input name={day} defaultValue={windowsText(week[day])} placeholder="Day off" className="input tabular-nums" />
          </label>
        ))}
        {props.admin && (
          <div className="flex flex-wrap gap-2 pt-2">
            <button type="submit" disabled={props.busy} className="btn-primary">
              Save hours
            </button>
            {who !== DEFAULT && who in hours && (
              <button type="button" disabled={props.busy} onClick={followAgency} className="btn-ghost border border-neutral-200">
                Use the agency&apos;s hours
              </button>
            )}
          </div>
        )}
      </fieldset>
    </form>
  );
}

const WEBHOOK_NOTES = {
  pending: "Waiting for the first event from Meta",
  active: "Receiving messages",
} as const;

export function SettingsScreen() {
  const { agency } = useSession();
  const [version, setVersion] = useState(0);
  const { data: connections } = useLoad(`channels:${version}`, listChannels);
  const admin = agency.role === "owner" || agency.role === "manager";

  return (
    <>
      <PageHeader title="Settings">
        <Link href="/settings/automation" className="btn-ghost border border-neutral-200">
          Automation
        </Link>
        <Link href="/approvals/policies" className="btn-ghost border border-neutral-200">
          Agent rules
        </Link>
      </PageHeader>
      <AgencySection admin={admin} />
      <div className="grid gap-6 lg:grid-cols-[1fr_24rem]">
        <section className="card h-fit" aria-label="WhatsApp numbers">
          <h2 className="border-b border-neutral-200 px-4 py-3 font-semibold">WhatsApp numbers</h2>
          <ul className="divide-y divide-neutral-100">
            {!connections &&
              [0, 1].map((row) => (
                <li key={row} className="flex items-center gap-4 px-4 py-3">
                  <span className="flex-1 space-y-2">
                    <Bar className="h-4 w-36" />
                    <Bar className="h-3 w-52" />
                  </span>
                  <Bar className="h-5 w-16 rounded-full" />
                </li>
              ))}
            {connections?.length === 0 && (
              <li className="px-4 py-8 text-center text-neutral-500">No number connected yet. Connect one to start the inbox.</li>
            )}
            {connections?.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
                <span className="min-w-0 flex-1">
                  <span className="block font-medium tabular-nums">{c.display_phone}</span>
                  <span className="block text-xs text-neutral-500">
                    Phone number ID {c.phone_number_id}, WABA {c.waba_id}, connected {formatDate(c.created_at)}
                  </span>
                </span>
                <span className="flex items-center gap-2 text-xs text-neutral-500">
                  {WEBHOOK_NOTES[c.webhook_status]}
                  <Badge value={c.webhook_status} />
                </span>
              </li>
            ))}
          </ul>
        </section>
        {admin ? (
          <ConnectForm onConnected={() => setVersion((v) => v + 1)} />
        ) : (
          <p className="card h-fit p-4 text-neutral-600">Only an owner or a manager can connect a WhatsApp number.</p>
        )}
      </div>
    </>
  );
}

function ConnectForm({ onConnected }: { onConnected: () => void }) {
  const report = useReport();
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    const field = (name: string) => String(form.get(name)).trim();
    setBusy(true);
    try {
      await connectWhatsApp({
        phone_number_id: field("phone_number_id"),
        waba_id: field("waba_id"),
        display_phone: field("display_phone"),
        access_token: field("access_token"),
      });
      // The token is sealed on the server and never sent back; clear it here too.
      element.reset();
      onConnected();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="card h-fit space-y-4 p-4" aria-label="Connect a WhatsApp number">
      <div>
        <h2 className="font-semibold">Connect a number</h2>
        <p className="text-xs text-neutral-500">From the WhatsApp Manager in Meta Business Suite.</p>
      </div>
      <Field label="Number as customers see it">
        <input name="display_phone" required minLength={6} maxLength={32} placeholder="+216 71 000 000" className="input tabular-nums" />
      </Field>
      <Field label="Phone number ID">
        <input name="phone_number_id" required inputMode="numeric" pattern="\d{5,32}" title="Digits only." className="input tabular-nums" />
      </Field>
      <Field label="WhatsApp Business Account (WABA) ID">
        <input name="waba_id" required inputMode="numeric" pattern="\d{5,32}" title="Digits only." className="input tabular-nums" />
      </Field>
      <Field label="Access token">
        <input
          name="access_token"
          type="password"
          required
          minLength={20}
          maxLength={1000}
          autoComplete="off"
          spellCheck={false}
          className="input"
        />
        <span className="mt-1 block text-xs text-neutral-500">Stored encrypted and never shown again.</span>
      </Field>
      <button type="submit" disabled={busy} className="btn-primary w-full">
        Connect number
      </button>
    </form>
  );
}
