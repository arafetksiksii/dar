import { ViewingsScreen } from "@/components/viewings";

export default async function ViewingsPage(props: PageProps<"/viewings">) {
  const { day, view, agent } = await props.searchParams;
  const one = (value: string | string[] | undefined) => (typeof value === "string" ? value : undefined);
  return <ViewingsScreen day={one(day)} view={one(view)} agent={one(agent)} />;
}
