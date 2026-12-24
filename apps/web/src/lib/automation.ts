/**
 * The dashboard page for a notification's link. Jobs write API-shaped paths ("/leases/<id>"),
 * some of which the web app names differently.
 */
export function notificationHref(link: string | null): string | null {
  if (!link) return null;
  const [, section, id] = link.split("/");
  if (!id) return link;
  switch (section) {
    case "leases":
      return `/rentals/${id}`;
    case "inbox":
      return `/inbox?c=${id}`;
    case "viewings":
      return "/viewings";
    default:
      return link;
  }
}

/** "3, 7, 15" as the overdue notice days the API takes: 1 to 10 distinct days from 1 to 365, in order. */
export function readDays(text: string): { days: number[] } | { error: string } {
  const parts = text.split(/[\s,;]+/).filter(Boolean);
  if (parts.length === 0) return { error: "Give at least one day." };
  const days = [...new Set(parts.map(Number))].sort((a, b) => a - b);
  if (days.some((d) => !Number.isInteger(d) || d < 1 || d > 365)) return { error: "Each day is a whole number from 1 to 365." };
  if (days.length > 10) return { error: "At most 10 notices." };
  return { days };
}
