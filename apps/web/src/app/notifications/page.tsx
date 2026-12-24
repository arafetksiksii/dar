import { NotificationsScreen } from "@/components/automation";

export default async function NotificationsPage(props: PageProps<"/notifications">) {
  const { all } = await props.searchParams;
  return <NotificationsScreen all={all === "1"} />;
}
