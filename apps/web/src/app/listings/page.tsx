import { PublishingScreen } from "@/components/publishing";

export default async function ListingsPage(props: PageProps<"/listings">) {
  const { tab } = await props.searchParams;
  return <PublishingScreen tab={typeof tab === "string" ? tab : undefined} />;
}
