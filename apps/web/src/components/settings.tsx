"use client";

import { useState, type FormEvent } from "react";
import { connectWhatsApp, listChannels } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useLoad, useReport } from "./feedback";
import { useSession } from "./session";
import { Badge, Bar, Field, PageHeader } from "./ui";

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
      <PageHeader title="Settings" />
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
