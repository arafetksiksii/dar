"use client";

import {
  ArrowLeftIcon,
  ArrowPathIcon,
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  PencilSquareIcon,
  PhotoIcon,
  SparklesIcon,
  StarIcon,
  TrashIcon,
  XMarkIcon,
} from "@heroicons/react/24/outline";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import {
  changePhoto,
  decideContent,
  deletePhoto,
  DESTINATIONS,
  generateContent,
  getProperty,
  listContent,
  listPhotos,
  orderPhotos,
  propertyPublications,
  publish,
  resolvePublication,
  syncProperty,
  uploadPhoto,
  withdraw,
  type Destination,
  type ListingContent,
  type Photo,
  type Publication,
  type Resolution,
} from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { DESTINATION_RULES, moveTo, textProblems } from "@/lib/listings";
import { useLoad, useReport } from "./feedback";
import { ScheduleForm } from "./publishing";
import { memberName, propertyName, useMembers } from "./records";
import { Badge, Bar, Empty, Field, label, PageHeader, Sheet } from "./ui";

const destinationName = (d: Destination) => DESTINATION_RULES[d].label;

/** Runs a change, reports a failure, and says whether it went through. */
function useAction() {
  const report = useReport();
  const [busy, setBusy] = useState(false);
  async function run(work: () => Promise<unknown>): Promise<boolean> {
    setBusy(true);
    try {
      await work();
      return true;
    } catch (error) {
      report(error);
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { busy, run };
}

export function ListingScreen({ id }: { id: string }) {
  const { data: property, failed } = useLoad(`property:${id}`, () => getProperty(id));
  if (failed && !property) return <Empty>This property could not be loaded.</Empty>;
  return (
    <>
      <PageHeader title={property ? propertyName(property) : "Listing"}>
        <Link href="/properties" className="btn-ghost border border-neutral-200">
          <ArrowLeftIcon className="size-4" />
          Properties
        </Link>
      </PageHeader>
      {property ? (
        <p className="-mt-3 mb-5 flex items-center gap-2 text-neutral-600">
          <Badge value={property.status} />
          {label(property.kind)} for {property.deal}, {[property.area, property.city].filter(Boolean).join(", ")}
        </p>
      ) : (
        <Bar className="-mt-3 mb-5 h-5 w-72" />
      )}
      <div className="space-y-6">
        <Photos propertyId={id} />
        <Publications propertyId={id} />
        <Copy propertyId={id} />
      </div>
    </>
  );
}

function Photos({ propertyId }: { propertyId: string }) {
  const [version, setVersion] = useState(0);
  const { data: photos } = useLoad(`photos:${propertyId}:${version}`, () => listPhotos(propertyId));
  const [uploading, setUploading] = useState(0);
  const { busy, run } = useAction();
  const reload = () => setVersion((v) => v + 1);

  async function upload(files: File[]) {
    setUploading(files.length);
    // One at a time, so the photos keep the order they were picked in.
    for (const file of files) {
      await run(() => uploadPhoto(propertyId, file, null));
      setUploading((n) => n - 1);
      reload();
    }
  }

  async function move(photo: Photo, index: number) {
    if (!photos) return;
    const ids = moveTo(
      photos.map((p) => p.id),
      photo.id,
      index,
    );
    if (await run(() => orderPhotos(propertyId, ids))) reload();
  }

  return (
    <section className="card" aria-label="Photos">
      <div className="flex flex-wrap items-center gap-3 border-b border-neutral-200 px-4 py-3">
        <h2 className="font-semibold">Photos</h2>
        <span className="text-xs text-neutral-500">The first photo is the cover. JPEG, PNG or WebP, 20 MB at most.</span>
        <label className={`btn-primary ml-auto cursor-pointer ${uploading ? "pointer-events-none opacity-50" : ""}`}>
          <PhotoIcon className="size-4" />
          Add photos
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp"
            multiple
            className="sr-only"
            onChange={(e) => {
              const files = [...(e.target.files ?? [])];
              e.target.value = "";
              if (files.length) void upload(files);
            }}
          />
        </label>
      </div>
      <div className="p-4">
        {photos?.length === 0 && !uploading && <p className="py-8 text-center text-neutral-500">No photos yet. Most portals need at least one.</p>}
        <ul className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
          {!photos &&
            [0, 1, 2, 3].map((n) => (
              <li key={n} className="space-y-2">
                <Bar className="aspect-[4/3] w-full rounded-lg" />
                <Bar className="h-8 w-full" />
              </li>
            ))}
          {photos?.map((photo, index) => (
            <PhotoCard
              key={photo.id}
              photo={photo}
              index={index}
              last={index === photos.length - 1}
              busy={busy}
              onMove={(to) => void move(photo, to)}
              onCaption={(caption) => void run(() => changePhoto(propertyId, photo.id, caption)).then((ok) => ok && reload())}
              onDelete={() => void run(() => deletePhoto(propertyId, photo.id)).then((ok) => ok && reload())}
            />
          ))}
          {Array.from({ length: uploading }, (_, n) => (
            <li key={`uploading-${n}`} aria-busy="true">
              <Bar className="aspect-[4/3] w-full rounded-lg" />
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

function PhotoCard(props: {
  photo: Photo;
  index: number;
  last: boolean;
  busy: boolean;
  onMove: (index: number) => void;
  onCaption: (caption: string | null) => void;
  onDelete: () => void;
}) {
  const { photo, index } = props;
  return (
    <li className="space-y-2">
      <div className="relative overflow-hidden rounded-lg border border-neutral-200 bg-neutral-100">
        {/* Storage serves fixed sizes made at upload; Next's optimiser would only resize them again. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={photo.urls.medium} alt={photo.caption ?? `Photo ${index + 1}`} className="aspect-[4/3] w-full object-cover" loading="lazy" />
        {index === 0 && (
          <span className="absolute top-2 left-2 rounded-full bg-primary-700 px-2 py-0.5 text-xs font-medium text-white">Cover</span>
        )}
      </div>
      <input
        aria-label={`Caption of photo ${index + 1}`}
        placeholder="Caption"
        maxLength={300}
        defaultValue={photo.caption ?? ""}
        onBlur={(e) => {
          const caption = e.target.value.trim() || null;
          if (caption !== photo.caption) props.onCaption(caption);
        }}
        className="input py-1.5 text-sm"
      />
      <div className="flex items-center gap-1">
        <button type="button" disabled={props.busy || index === 0} onClick={() => props.onMove(index - 1)} className="btn-ghost p-1.5" aria-label="Move earlier" title="Move earlier">
          <ChevronLeftIcon className="size-4" />
        </button>
        <button type="button" disabled={props.busy || props.last} onClick={() => props.onMove(index + 1)} className="btn-ghost p-1.5" aria-label="Move later" title="Move later">
          <ChevronRightIcon className="size-4" />
        </button>
        {index > 0 && (
          <button type="button" disabled={props.busy} onClick={() => props.onMove(0)} className="btn-ghost p-1.5" aria-label="Make cover" title="Make cover">
            <StarIcon className="size-4" />
          </button>
        )}
        <button
          type="button"
          disabled={props.busy}
          onClick={() => window.confirm("Delete this photo from every listing?") && props.onDelete()}
          className="btn-ghost ml-auto p-1.5 text-red-700"
          aria-label="Delete photo"
          title="Delete photo"
        >
          <TrashIcon className="size-4" />
        </button>
      </div>
    </li>
  );
}

function Publications({ propertyId }: { propertyId: string }) {
  const [version, setVersion] = useState(0);
  const { data: publications } = useLoad(`publications:${propertyId}:${version}`, () => propertyPublications(propertyId));
  const { busy, run } = useAction();
  const [resolving, setResolving] = useState<Publication | null>(null);
  const reload = () => setVersion((v) => v + 1);
  const act = (work: () => Promise<unknown>) => void run(work).then(reload);

  return (
    <section className="card" aria-label="Publications">
      <div className="flex flex-wrap items-center gap-3 border-b border-neutral-200 px-4 py-3">
        <h2 className="font-semibold">Portals and social</h2>
        <button type="button" disabled={busy} onClick={() => act(() => syncProperty(propertyId))} className="btn-ghost ml-auto border border-neutral-200">
          <ArrowPathIcon className="size-4" />
          Sync now
        </button>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-left">
          <thead className="border-b border-neutral-200 text-xs text-neutral-500">
            <tr>
              <th className="px-4 py-3 font-medium">Destination</th>
              <th className="px-4 py-3 font-medium">Status</th>
              <th className="px-4 py-3 font-medium">Last sync</th>
              <th className="px-4 py-3 font-medium" />
            </tr>
          </thead>
          <tbody className="divide-y divide-neutral-100">
            {DESTINATIONS.map((d) => {
              const pub = publications?.find((p) => p.destination === d);
              const live = pub && (pub.status === "published" || pub.status === "manual_required" || pub.status === "queued");
              return (
                <tr key={d}>
                  <td className="px-4 py-3">
                    <div className="font-medium">{destinationName(d)}</div>
                    <div className="text-xs text-neutral-500">{KIND_NOTES[DESTINATION_RULES[d].kind]}</div>
                  </td>
                  <td className="px-4 py-3">
                    {!publications && <Bar className="h-5 w-20 rounded-full" />}
                    {publications && (pub ? <Badge value={pub.status} /> : <span className="text-neutral-400">Not listed</span>)}
                    {pub?.error && <p className="mt-1 max-w-xs text-xs text-red-700">{pub.error}</p>}
                    {pub?.external_url && (
                      <a href={pub.external_url} target="_blank" rel="noreferrer" className="mt-1 block text-xs text-primary-800 hover:underline">
                        View the ad
                      </a>
                    )}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-neutral-500">{pub?.last_synced_at ? formatDateTime(pub.last_synced_at) : ""}</td>
                  <td className="px-4 py-3">
                    <div className="flex justify-end gap-2">
                      {(pub?.status === "manual_required" || pub?.status === "queued") && (
                        <button type="button" onClick={() => setResolving(pub)} className="btn-primary">
                          {pub.status === "queued" ? "Check" : "Do it"}
                        </button>
                      )}
                      <button type="button" disabled={busy} onClick={() => act(() => publish(propertyId, d))} className="btn-ghost border border-neutral-200">
                        {pub?.status === "published" ? "Update" : "Publish"}
                      </button>
                      {live && (
                        <button type="button" disabled={busy} onClick={() => act(() => withdraw(propertyId, d))} className="btn-ghost text-red-700">
                          Unpublish
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {resolving && (
        <Sheet title={`${destinationName(resolving.destination)}: by hand`} onClose={() => setResolving(null)}>
          <ResolveForm
            publication={resolving}
            onDone={() => {
              setResolving(null);
              reload();
            }}
          />
        </Sheet>
      )}
    </section>
  );
}

const KIND_NOTES = {
  api: "Dar posts it",
  feed: "Reads Dar's feed",
  manual: "Posted by hand",
} as const;

function ResolveForm({ publication: pub, onDone }: { publication: Publication; onDone: () => void }) {
  const { busy, run } = useAction();
  const task = pub.manual_task;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim() || null;
    const resolution: Resolution = {
      status: form.get("status") as Resolution["status"],
      external_url: text("external_url"),
      external_id: text("external_id"),
    };
    if (await run(() => resolvePublication(pub.id, resolution))) onDone();
  }

  return (
    <form onSubmit={submit} className="space-y-5">
      {pub.status === "queued" && (
        <p className="rounded-lg bg-amber-50 p-3 text-amber-800">
          Dar sent this to {destinationName(pub.destination)} and got no clear answer. Check the site, then say what you found.
        </p>
      )}
      {pub.error && <p className="text-red-700">{pub.error}</p>}
      {task && (
        <>
          <div>
            <p className="label">What to do</p>
            <ol className="list-decimal space-y-1 pl-5">
              {task.checklist.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
          </div>
          {task.text && (
            <div>
              <div className="mb-1 flex items-center justify-between">
                <p className="label mb-0">Text</p>
                <button type="button" onClick={() => void navigator.clipboard.writeText(task.text)} className="btn-ghost px-2 py-1 text-xs">
                  Copy
                </button>
              </div>
              <p className="rounded-lg border border-neutral-200 bg-neutral-50 p-3 break-words whitespace-pre-wrap">{task.text}</p>
            </div>
          )}
          {task.photos.length > 0 && (
            <div>
              <p className="label">Photos, in order</p>
              <ul className="grid grid-cols-4 gap-2">
                {task.photos.map((url, n) => (
                  <li key={url}>
                    <a href={url} target="_blank" rel="noreferrer" download>
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={url} alt={`Photo ${n + 1}`} className="aspect-square w-full rounded-md border border-neutral-200 object-cover" />
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
      <Field label="What happened">
        <select name="status" defaultValue={task?.kind === "withdraw" ? "withdrawn" : "published"} className="input">
          <option value="published">It is live</option>
          <option value="withdrawn">It is down</option>
          <option value="failed">It could not be done</option>
        </select>
      </Field>
      <Field label="Link to the ad">
        <input name="external_url" type="url" defaultValue={pub.external_url ?? ""} placeholder="https://" className="input" />
      </Field>
      <Field label="The ad's id on the site (optional)">
        <input name="external_id" maxLength={200} defaultValue={pub.external_id ?? ""} className="input" />
      </Field>
      <div className="flex justify-end">
        <button type="submit" disabled={busy} className="btn-primary">
          <CheckIcon className="size-4" />
          Mark done
        </button>
      </div>
    </form>
  );
}

function Copy({ propertyId }: { propertyId: string }) {
  const [version, setVersion] = useState(0);
  const { data: contents } = useLoad(`content:${propertyId}:${version}`, () => listContent(propertyId));
  const { busy, run } = useAction();
  const [picked, setPicked] = useState<Destination[]>(["facebook", "instagram"]);
  const [writing, setWriting] = useState(0);
  const reload = () => setVersion((v) => v + 1);

  async function write() {
    setWriting(picked.length);
    await run(() => generateContent(propertyId, picked));
    setWriting(0);
    reload();
  }

  return (
    <section className="card" aria-label="Listing copy">
      <div className="space-y-3 border-b border-neutral-200 px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="font-semibold">Listing copy</h2>
          <span className="text-xs text-neutral-500">Dar writes the text for each destination from the property&apos;s record.</span>
          <button type="button" disabled={busy || picked.length === 0} onClick={() => void write()} className="btn-primary ml-auto">
            <SparklesIcon className="size-4" />
            Write copy
          </button>
        </div>
        <fieldset className="flex flex-wrap gap-x-4 gap-y-2" aria-label="Destinations to write for">
          {DESTINATIONS.map((d) => (
            <label key={d} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={picked.includes(d)}
                onChange={(e) => setPicked(e.target.checked ? [...picked, d] : picked.filter((x) => x !== d))}
                className="size-4 accent-primary-700"
              />
              {destinationName(d)}
            </label>
          ))}
        </fieldset>
      </div>
      <div className="space-y-4 p-4">
        {(!contents || writing > 0) &&
          Array.from({ length: writing || 2 }, (_, n) => (
            <div key={n} className="space-y-3 rounded-lg border border-neutral-200 p-4" aria-busy="true">
              <Bar className="h-4 w-40" />
              <Bar className="h-16 w-full" />
              <Bar className="h-9 w-56" />
            </div>
          ))}
        {contents?.length === 0 && !writing && <p className="py-8 text-center text-neutral-500">No copy yet. Pick the destinations and let Dar write it.</p>}
        {contents?.map((c) => (
          <ContentCard key={c.id} content={c} propertyId={propertyId} onDecided={reload} />
        ))}
      </div>
    </section>
  );
}

function ContentCard({ content: c, propertyId, onDecided }: { content: ListingContent; propertyId: string; onDecided: () => void }) {
  const members = useMembers();
  const { busy, run } = useAction();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(c.body);
  const [scheduling, setScheduling] = useState(false);
  const problems = editing ? textProblems(c.destination, text) : (c.checks.problems ?? []);

  async function decide(decision: "approve" | "reject", edited?: string) {
    if (await run(() => decideContent(c.id, decision, edited))) onDecided();
  }

  return (
    <article className="rounded-lg border border-neutral-200 p-4">
      <header className="mb-3 flex flex-wrap items-center gap-2">
        <span className="font-semibold">{destinationName(c.destination)}</span>
        <span className="text-xs text-neutral-500">
          {label(c.language)}
          {c.script ? `, ${c.script} script` : ""}
        </span>
        <Badge value={c.status} />
        {c.status === "pending" && <Badge value={c.level} />}
        <span className="ml-auto text-xs text-neutral-500">{formatDateTime(c.created_at)}</span>
      </header>
      {c.checks.derja && <p className="mb-2 text-amber-800">{c.checks.derja}</p>}
      {problems.length > 0 && <p className="mb-2 text-red-700">Fix the text first: {problems.join("; ")}.</p>}
      {editing ? (
        <>
          <textarea
            aria-label="Edited copy"
            rows={8}
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="input mb-1"
          />
          <p className="mb-3 text-right text-xs text-neutral-500 tabular-nums">
            {[...text].length} / {DESTINATION_RULES[c.destination].maxChars}
          </p>
        </>
      ) : (
        <p className="mb-3 rounded-lg border border-primary-100 bg-primary-50 p-3 break-words whitespace-pre-wrap">{c.body}</p>
      )}
      {c.draft && (
        <details className="mb-3 text-neutral-600">
          <summary className="cursor-pointer text-xs font-medium">Before translation</summary>
          <p className="mt-2 rounded-lg bg-neutral-50 p-3 break-words whitespace-pre-wrap">{c.draft}</p>
        </details>
      )}
      {c.status === "pending" && (
        <div className="flex flex-wrap gap-2">
          {editing ? (
            <>
              <button type="button" disabled={busy || problems.length > 0} onClick={() => void decide("approve", text)} className="btn-primary">
                <CheckIcon className="size-4" />
                Approve my version
              </button>
              <button type="button" onClick={() => setEditing(false)} className="btn-ghost">
                Cancel
              </button>
            </>
          ) : (
            <>
              <button type="button" disabled={busy || problems.length > 0} onClick={() => void decide("approve")} className="btn-primary">
                <CheckIcon className="size-4" />
                Approve
              </button>
              <button type="button" disabled={busy} onClick={() => setEditing(true)} className="btn-ghost border border-neutral-200">
                <PencilSquareIcon className="size-4" />
                Edit
              </button>
              <button type="button" disabled={busy} onClick={() => void decide("reject")} className="btn-ghost text-red-700">
                <XMarkIcon className="size-4" />
                Reject
              </button>
            </>
          )}
        </div>
      )}
      {c.status !== "pending" && (
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-xs text-neutral-500">
            {label(c.status)} by {c.decided_by ? memberName(members, c.decided_by) : "the agent rules"}
            {c.decided_at && `, ${formatDateTime(c.decided_at)}`}
          </p>
          {c.status === "approved" && (
            <button type="button" onClick={() => setScheduling(true)} className="btn-ghost ml-auto border border-neutral-200">
              Schedule a post
            </button>
          )}
        </div>
      )}
      {scheduling && (
        <Sheet title="Schedule a post" onClose={() => setScheduling(false)}>
          <ScheduleForm propertyId={propertyId} destination={c.destination} contentId={c.id} onScheduled={() => setScheduling(false)} />
        </Sheet>
      )}
    </article>
  );
}
