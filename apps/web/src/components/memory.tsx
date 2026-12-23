"use client";

import { ClockIcon, MagnifyingGlassIcon, PencilSquareIcon } from "@heroicons/react/24/outline";
import { useState, type FormEvent } from "react";
import { getDocument, listVersions, revertDocument, searchMemory, writeDocument, type Hit, type MemoryDocument } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useLoad, useReport } from "./feedback";
import { Bar, Field, label, Markdown, PageHeader } from "./ui";

// The API's limit, so every document the agent reads fits its prompt whole.
const MAX_DOC_CHARS = 8000;

const AGENCY_DOCUMENTS = [
  { path: "agency/rules.md", name: "Rules", hint: "What the agent must and must never do: prices, viewings, deposits, hand-offs." },
  { path: "agency/style.md", name: "Style", hint: "How the agency sounds: greetings, tone, which language and script to answer in." },
] as const;

export function MemoryScreen() {
  const [tab, setTab] = useState(0);
  const doc = AGENCY_DOCUMENTS[tab];
  return (
    <>
      <PageHeader title="Memory" />
      <div className="grid gap-6 lg:grid-cols-[1fr_24rem]">
        <div className="min-w-0 space-y-3">
          <div role="tablist" aria-label="Agency documents" className="flex gap-1">
            {AGENCY_DOCUMENTS.map((d, index) => (
              <button
                key={d.path}
                type="button"
                role="tab"
                aria-selected={index === tab}
                onClick={() => setTab(index)}
                className={`rounded-lg px-3 py-1.5 font-medium transition-colors ${
                  index === tab ? "bg-primary-50 text-primary-800" : "text-neutral-600 hover:bg-neutral-100"
                }`}
              >
                {d.name}
              </button>
            ))}
          </div>
          <DocumentEditor key={doc.path} path={doc.path} title={doc.name} hint={doc.hint} />
        </div>
        <MemorySearch />
      </div>
    </>
  );
}

type Mode = "read" | "edit" | "history";

/** One markdown memory document: read it, edit it as a new version, or go back to an earlier one. */
export function DocumentEditor({ path, title, hint }: { path: string; title: string; hint: string }) {
  const [version, setVersion] = useState(0);
  const [mode, setMode] = useState<Mode>("read");
  const { data: doc, loading } = useLoad(`document:${path}:${version}`, () => getDocument(path));
  const done = () => {
    setMode("read");
    setVersion((v) => v + 1);
  };

  return (
    <section className="card" aria-label={title}>
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-neutral-200 px-4 py-3">
        <div className="min-w-0">
          <h2 className="font-semibold">{title}</h2>
          <p className="text-xs text-neutral-500">
            {doc ? `Version ${doc.version}, ${label(doc.author_kind)} on ${formatDateTime(doc.created_at)}` : hint}
          </p>
        </div>
        {mode === "read" && (
          <div className="flex gap-1">
            <button type="button" onClick={() => setMode("history")} className="btn-ghost py-1.5" disabled={!doc}>
              <ClockIcon className="size-4" />
              History
            </button>
            <button type="button" onClick={() => setMode("edit")} className="btn-ghost py-1.5" disabled={loading && !doc}>
              <PencilSquareIcon className="size-4" />
              Edit
            </button>
          </div>
        )}
      </header>
      <div className="px-4 py-4">
        {doc === undefined && <DocumentSkeleton />}
        {doc !== undefined && mode === "read" && <Markdown source={doc?.body ?? ""} />}
        {doc !== undefined && mode === "edit" && (
          <DocumentForm path={path} body={doc?.body ?? ""} onCancel={() => setMode("read")} onSaved={done} />
        )}
        {doc && mode === "history" && <History path={path} head={doc} onClose={() => setMode("read")} onReverted={done} />}
      </div>
    </section>
  );
}

function DocumentForm(props: { path: string; body: string; onCancel: () => void; onSaved: () => void }) {
  const report = useReport();
  const [body, setBody] = useState(props.body);
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const saved = await writeDocument(props.path, body, reason.trim() || undefined);
      if (saved) props.onSaved();
      else setNote("Nothing changed, so no new version was saved.");
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-3">
      <div role="tablist" aria-label="Editor" className="flex gap-1 text-xs">
        {["Write", "Preview"].map((name, index) => (
          <button
            key={name}
            type="button"
            role="tab"
            aria-selected={preview === (index === 1)}
            onClick={() => setPreview(index === 1)}
            className={`rounded-md px-2.5 py-1 font-medium ${preview === (index === 1) ? "bg-neutral-900 text-white" : "bg-neutral-100 text-neutral-700"}`}
          >
            {name}
          </button>
        ))}
      </div>
      {preview ? (
        <div className="min-h-64 rounded-lg border border-neutral-200 p-3">
          <Markdown source={body} />
        </div>
      ) : (
        <textarea
          aria-label="Document text (markdown)"
          value={body}
          onChange={(e) => {
            setBody(e.target.value);
            setNote(null);
          }}
          rows={16}
          maxLength={MAX_DOC_CHARS}
          className="input font-mono text-[13px] leading-relaxed"
          placeholder={"## Viewings\n- Only between 9:00 and 18:00, never on Sunday"}
        />
      )}
      <p className="text-right text-xs text-neutral-500 tabular-nums">
        {body.length} / {MAX_DOC_CHARS} characters
      </p>
      <Field label="Why (optional, kept in the history)">
        <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} className="input" />
      </Field>
      {note && <p className="text-neutral-600">{note}</p>}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={props.onCancel} className="btn-ghost">
          Cancel
        </button>
        <button type="submit" disabled={busy} className="btn-primary">
          Save version
        </button>
      </div>
    </form>
  );
}

function History(props: { path: string; head: MemoryDocument; onClose: () => void; onReverted: () => void }) {
  const report = useReport();
  const { data: versions } = useLoad(`versions:${props.path}:${props.head.version}`, () => listVersions(props.path));
  const [chosen, setChosen] = useState(props.head.version);
  const [busy, setBusy] = useState(false);
  const shown = versions?.find((v) => v.version === chosen);

  async function restore(version: number) {
    setBusy(true);
    try {
      await revertDocument(props.path, version);
      props.onReverted();
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-4 md:grid-cols-[14rem_1fr]">
      <ol className="space-y-1" aria-label="Versions">
        {!versions && [0, 1, 2].map((row) => <Bar key={row} className="h-12 w-full" />)}
        {versions?.map((v) => (
          <li key={v.id}>
            <button
              type="button"
              aria-current={v.version === chosen || undefined}
              onClick={() => setChosen(v.version)}
              className={`w-full rounded-lg px-3 py-2 text-left ${v.version === chosen ? "bg-primary-50" : "hover:bg-neutral-50"}`}
            >
              <span className="block font-medium">
                Version {v.version}
                {v.version === props.head.version && <span className="text-neutral-500"> (current)</span>}
              </span>
              <span className="block text-xs text-neutral-500">
                {label(v.author_kind)}, {formatDateTime(v.created_at)}
              </span>
              <span className="block truncate text-xs text-neutral-500">{v.reason}</span>
            </button>
          </li>
        ))}
      </ol>
      <div className="min-w-0 space-y-3">
        {shown ? <Markdown source={shown.body} /> : <DocumentSkeleton />}
        <div className="flex justify-end gap-2 border-t border-neutral-100 pt-3">
          <button type="button" onClick={props.onClose} className="btn-ghost">
            Back
          </button>
          {shown && shown.version !== props.head.version && (
            <button type="button" disabled={busy} onClick={() => void restore(shown.version)} className="btn-primary">
              Restore version {shown.version}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

function MemorySearch() {
  const [q, setQ] = useState("");
  const [asked, setAsked] = useState("");
  const { data: hits, loading } = useLoad(`search:${asked}`, () => (asked ? searchMemory(asked) : Promise.resolve(null)));
  return (
    <section className="card h-fit" aria-label="Search memory">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setAsked(q.trim());
        }}
        className="border-b border-neutral-200 p-3"
      >
        <h2 className="mb-2 font-semibold">Search memory</h2>
        <div className="relative">
          <MagnifyingGlassIcon className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-neutral-400" />
          <input
            type="search"
            aria-label="Search memory"
            placeholder="S+2 near La Marsa, budget, villa with pool"
            value={q}
            maxLength={500}
            onChange={(e) => setQ(e.target.value)}
            className="input pl-9"
          />
        </div>
      </form>
      <ul className="divide-y divide-neutral-100" aria-busy={loading && Boolean(asked)}>
        {asked && loading && <SearchSkeleton />}
        {!loading && hits?.length === 0 && <li className="px-4 py-8 text-center text-neutral-500">Nothing in memory matches.</li>}
        {!loading && hits?.map((hit) => <HitRow key={hit.chunk_id} hit={hit} />)}
        {!asked && (
          <li className="px-4 py-8 text-center text-neutral-500">
            Finds what customers said and what the agency wrote, by meaning and by exact words.
          </li>
        )}
      </ul>
    </section>
  );
}

function HitRow({ hit }: { hit: Hit }) {
  return (
    <li className="space-y-1 px-4 py-3">
      <p className="line-clamp-4 break-words whitespace-pre-wrap">{hit.body}</p>
      <p className="flex flex-wrap gap-x-2 text-xs text-neutral-500">
        <time dateTime={hit.occurred_at}>{formatDateTime(hit.occurred_at)}</time>
        <span>{label(hit.source_kind)}</span>
      </p>
    </li>
  );
}

function SearchSkeleton() {
  return [0, 1, 2].map((row) => (
    <li key={row} className="space-y-2 px-4 py-3">
      <Bar className="h-4 w-full" />
      <Bar className={`h-4 ${row % 2 ? "w-3/5" : "w-4/5"}`} />
      <Bar className="h-3 w-28" />
    </li>
  ));
}

function DocumentSkeleton() {
  return (
    <div className="space-y-3" aria-busy="true">
      <Bar className="h-5 w-32" />
      <Bar className="h-4 w-4/5" />
      <Bar className="h-4 w-3/5" />
      <Bar className="h-4 w-2/3" />
    </div>
  );
}
