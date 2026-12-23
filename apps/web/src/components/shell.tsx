"use client";

import {
  ArrowRightStartOnRectangleIcon,
  BuildingOffice2Icon,
  ChatBubbleLeftRightIcon,
  Cog6ToothIcon,
  CpuChipIcon,
  HomeModernIcon,
  UserGroupIcon,
  UsersIcon,
} from "@heroicons/react/24/outline";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { CreateAgency, useSession } from "./session";
import { label, Sheet } from "./ui";

const NAV = [
  { href: "/inbox", name: "Inbox", Icon: ChatBubbleLeftRightIcon },
  { href: "/customers", name: "Customers", Icon: UsersIcon },
  { href: "/properties", name: "Properties", Icon: HomeModernIcon },
  { href: "/memory", name: "Memory", Icon: CpuChipIcon },
  { href: "/team", name: "Team", Icon: UserGroupIcon },
  { href: "/settings", name: "Settings", Icon: Cog6ToothIcon },
] as const;

const NEW_AGENCY = "new";

export function Shell({ children }: { children: ReactNode }) {
  const { name, agency, agencies, chooseAgency, addAgency, signOut, mode } = useSession();
  const pathname = usePathname();
  const [creating, setCreating] = useState(false);
  return (
    <>
      <header className="sticky top-0 z-30 border-b border-neutral-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center gap-3 px-4 py-3">
          <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-primary-700 text-white">
            <BuildingOffice2Icon className="size-5" />
          </span>
          <select
            aria-label="Agency"
            value={agency.id}
            onChange={(e) => (e.target.value === NEW_AGENCY ? setCreating(true) : chooseAgency(e.target.value))}
            className="min-w-0 max-w-56 truncate rounded-lg border-0 bg-transparent py-1.5 pr-8 pl-2 font-semibold hover:bg-neutral-100 focus:ring-2 focus:ring-primary-100"
          >
            {agencies.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
            <option value={NEW_AGENCY}>+ New agency</option>
          </select>
          <span className="hidden text-xs text-neutral-500 sm:inline">{label(agency.role)}</span>
          <nav className="ml-4 hidden gap-1 md:flex">
            {NAV.map(({ href, name: title, Icon }) => (
              <NavLink key={href} href={href} active={pathname.startsWith(href)}>
                <Icon className="size-4" />
                {title}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            {mode === "dev" && (
              <span className="hidden rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800 sm:inline">
                development sign-in
              </span>
            )}
            <span className="hidden max-w-40 truncate text-neutral-600 sm:inline">{name}</span>
            <button type="button" onClick={signOut} className="btn-ghost p-2" aria-label="Sign out" title="Sign out">
              <ArrowRightStartOnRectangleIcon className="size-5" />
            </button>
          </div>
        </div>
        <nav className="flex gap-1 overflow-x-auto px-3 pb-2 md:hidden">
          {NAV.map(({ href, name: title, Icon }) => (
            <NavLink key={href} href={href} active={pathname.startsWith(href)}>
              <Icon className="size-4" />
              {title}
            </NavLink>
          ))}
        </nav>
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6">{children}</main>
      {creating && (
        <Sheet title="New agency" onClose={() => setCreating(false)}>
          <CreateAgency
            onCreated={(created) => {
              setCreating(false);
              addAgency(created);
            }}
          />
        </Sheet>
      )}
    </>
  );
}

function NavLink({ href, active, children }: { href: string; active: boolean; children: ReactNode }) {
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition-colors ${
        active ? "bg-primary-50 text-primary-800" : "text-neutral-600 hover:bg-neutral-100"
      }`}
    >
      {children}
    </Link>
  );
}

