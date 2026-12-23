"use client";

import { XMarkIcon } from "@heroicons/react/24/outline";
import type { ReactNode } from "react";
import { renderMarkdown } from "@/lib/markdown";

export function Bar({ className = "" }: { className?: string }) {
  return <div className={`animate-pulse rounded-md bg-neutral-200 ${className}`} />;
}

/** Rows of bars shaped like the table they stand in for. */
export function TableSkeleton({ columns = 5, rows = 6 }: { columns?: number; rows?: number }) {
  const widths = ["w-24", "w-40", "w-16", "w-28", "w-20", "w-32"];
  return (
    <div className="card divide-y divide-neutral-100" aria-busy="true">
      {Array.from({ length: rows }, (_, row) => (
        <div key={row} className="flex items-center gap-6 px-4 py-3.5">
          {Array.from({ length: columns }, (_, column) => (
            <Bar key={column} className={`h-4 ${widths[(row + column) % widths.length]}`} />
          ))}
        </div>
      ))}
    </div>
  );
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-xl font-semibold">{title}</h1>
      <div className="flex items-center gap-2">{children}</div>
    </div>
  );
}

export function Field({ label, children, className = "" }: { label: string; children: ReactNode; className?: string }) {
  return (
    <label className={`block ${className}`}>
      <span className="label">{label}</span>
      {children}
    </label>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="card px-4 py-12 text-center text-neutral-500">{children}</div>;
}

const TONES: Record<string, string> = {
  draft: "bg-neutral-100 text-neutral-700",
  available: "bg-primary-50 text-primary-800",
  reserved: "bg-amber-50 text-amber-800",
  rented: "bg-sky-50 text-sky-800",
  sold: "bg-violet-50 text-violet-800",
  withdrawn: "bg-red-50 text-red-700",
  open: "bg-primary-50 text-primary-800",
  closed: "bg-neutral-100 text-neutral-700",
  pending: "bg-amber-50 text-amber-800",
  active: "bg-primary-50 text-primary-800",
  pinned: "bg-violet-50 text-violet-800",
};

export function Badge({ value }: { value: string }) {
  return (
    <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${TONES[value] ?? TONES.draft}`}>
      {label(value)}
    </span>
  );
}

/** "tn_derja" reads "Tn derja": enum values become words. */
export function label(value: string): string {
  const words = value.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** A side panel over the page; a full screen on small widths. Escape or the cross closes it. */
export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <dialog
      ref={(element) => {
        if (element && !element.open) element.showModal();
      }}
      onClose={onClose}
      className="m-0 ml-auto h-dvh max-h-none w-full max-w-xl bg-white p-0 backdrop:bg-neutral-900/30"
    >
      <div className="flex h-full flex-col">
        <div className="flex items-center justify-between border-b border-neutral-200 px-5 py-4">
          <h2 className="text-base font-semibold">{title}</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="btn-ghost -mr-2 p-1.5">
            <XMarkIcon className="size-5" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-5">{children}</div>
      </div>
    </dialog>
  );
}

/** A memory document's markdown, rendered from escaped text (see lib/markdown). */
export function Markdown({ source }: { source: string }) {
  if (!source.trim()) return <p className="text-neutral-500">Nothing written yet.</p>;
  return <div className="markdown" dangerouslySetInnerHTML={{ __html: renderMarkdown(source) }} />;
}
