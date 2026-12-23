"use client";

import { listMembers } from "@/lib/api";
import { useLoad } from "./feedback";
import { Bar, label, PageHeader } from "./ui";

export function TeamScreen() {
  const { data: members } = useLoad("members", listMembers);
  return (
    <>
      <PageHeader title="Team" />
      <ul className="card divide-y divide-neutral-100">
        {members
          ? members.map((m) => (
              <li key={m.user_id} className="flex items-center gap-3 px-4 py-3">
                <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-primary-50 font-semibold text-primary-800 uppercase">
                  {(m.email ?? m.user_id).charAt(0)}
                </span>
                <span className="min-w-0 flex-1 truncate font-medium">{m.email ?? m.user_id}</span>
                <span className="rounded-full bg-neutral-100 px-2 py-0.5 text-xs font-medium text-neutral-700">
                  {label(m.role)}
                </span>
              </li>
            ))
          : [0, 1, 2].map((row) => (
              <li key={row} className="flex items-center gap-3 px-4 py-3" aria-busy="true">
                <Bar className="size-9 rounded-full" />
                <Bar className={`h-4 ${row % 2 ? "w-40" : "w-56"}`} />
                <Bar className="ml-auto h-5 w-14 rounded-full" />
              </li>
            ))}
      </ul>
    </>
  );
}
