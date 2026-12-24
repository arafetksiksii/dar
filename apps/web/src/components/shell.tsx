"use client";

import {
  ArrowRightStartOnRectangleIcon,
  Bars3Icon,
  BanknotesIcon,
  BuildingOffice2Icon,
  CalendarDaysIcon,
  ChartBarIcon,
  ChatBubbleLeftRightIcon,
  CheckBadgeIcon,
  Cog6ToothIcon,
  CpuChipIcon,
  HomeModernIcon,
  KeyIcon,
  MegaphoneIcon,
  ShieldCheckIcon,
  SunIcon,
  UserGroupIcon,
  UsersIcon,
} from "@heroicons/react/24/outline";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { getSettings } from "@/lib/api";
import { setTimeZone } from "@/lib/format";
import { NotificationBell } from "./automation";
import { useLoad } from "./feedback";
import { CreateAgency, useSession } from "./session";
import { Bar, label, Sheet } from "./ui";

const NAV = [
  {
    group: "Work",
    items: [
      { href: "/", name: "Today", Icon: SunIcon },
      { href: "/inbox", name: "Inbox", Icon: ChatBubbleLeftRightIcon },
      { href: "/approvals", name: "Approvals", Icon: CheckBadgeIcon },
      { href: "/viewings", name: "Viewings", Icon: CalendarDaysIcon },
    ],
  },
  {
    group: "Records",
    items: [
      { href: "/properties", name: "Properties", Icon: HomeModernIcon },
      { href: "/listings", name: "Listings", Icon: MegaphoneIcon },
      { href: "/customers", name: "Customers", Icon: UsersIcon },
      { href: "/rentals", name: "Rentals", Icon: KeyIcon },
      { href: "/sales", name: "Sales", Icon: BanknotesIcon },
    ],
  },
  {
    group: "Agency",
    items: [
      { href: "/reports", name: "Reports", Icon: ChartBarIcon },
      { href: "/memory", name: "Memory", Icon: CpuChipIcon },
      { href: "/team", name: "Team", Icon: UserGroupIcon },
      { href: "/compliance", name: "Compliance", Icon: ShieldCheckIcon },
      { href: "/settings", name: "Settings", Icon: Cog6ToothIcon },
    ],
  },
] as const;

const NEW_AGENCY = "new";

const isActive = (pathname: string, href: string) =>
  href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);

export function Shell({ children }: { children: ReactNode }) {
  const { name, agency, agencies, chooseAgency, addAgency, signOut, mode } = useSession();
  const pathname = usePathname();
  const [creating, setCreating] = useState(false);
  const [menu, setMenu] = useState(false);
  // Screens format times on the agency's clock, so they wait for its zone; a failed load keeps Tunis.
  const { data: settings, failed } = useLoad("settings", getSettings);
  if (settings) setTimeZone(settings.time_zone);
  const ready = Boolean(settings) || failed;

  return (
    <>
      <header className="sticky top-0 z-30 h-[57px] border-b border-neutral-200 bg-white print:hidden">
        <div className="flex items-center gap-3 px-4 py-3">
          <button type="button" onClick={() => setMenu(true)} className="btn-ghost -ml-2 p-2 lg:hidden" aria-label="Menu">
            <Bars3Icon className="size-5" />
          </button>
          <span className="hidden size-8 shrink-0 items-center justify-center rounded-lg bg-primary-700 text-white sm:flex">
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
          <div className="ml-auto flex items-center gap-2">
            {mode === "dev" && (
              <span className="hidden rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800 sm:inline">
                development sign-in
              </span>
            )}
            <NotificationBell />
            <span className="hidden max-w-40 truncate text-neutral-600 sm:inline">{name}</span>
            <button type="button" onClick={signOut} className="btn-ghost p-2" aria-label="Sign out" title="Sign out">
              <ArrowRightStartOnRectangleIcon className="size-5" />
            </button>
          </div>
        </div>
      </header>
      <div className="flex flex-1">
        <aside className="sticky top-[57px] hidden h-[calc(100dvh-57px)] w-52 shrink-0 overflow-y-auto border-r border-neutral-200 bg-white px-3 py-4 lg:block print:hidden">
          <Nav pathname={pathname} />
        </aside>
        <main className="mx-auto w-full max-w-7xl min-w-0 flex-1 px-4 py-6 print:p-0">
          {ready ? children : <PageSkeleton />}
        </main>
      </div>
      {menu && (
        <Sheet title="Menu" onClose={() => setMenu(false)}>
          <Nav pathname={pathname} onPick={() => setMenu(false)} />
        </Sheet>
      )}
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

function Nav({ pathname, onPick }: { pathname: string; onPick?: () => void }) {
  return (
    <nav className="space-y-5">
      {NAV.map(({ group, items }) => (
        <div key={group}>
          <p className="mb-1 px-3 text-xs font-medium text-neutral-400">{group}</p>
          <ul className="space-y-0.5">
            {items.map(({ href, name, Icon }) => {
              const active = isActive(pathname, href);
              return (
                <li key={href}>
                  <Link
                    href={href}
                    onClick={onPick}
                    aria-current={active ? "page" : undefined}
                    className={`flex items-center gap-2.5 rounded-lg px-3 py-2 font-medium transition-colors ${
                      active ? "bg-primary-50 text-primary-800" : "text-neutral-600 hover:bg-neutral-100"
                    }`}
                  >
                    <Icon className="size-5" />
                    {name}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function PageSkeleton() {
  return (
    <div className="space-y-4" aria-busy="true">
      <Bar className="h-7 w-40" />
      <Bar className="h-4 w-72" />
      <Bar className="h-32 w-full" />
    </div>
  );
}
