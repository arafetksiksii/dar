import { ListingScreen } from "@/components/listings";

export default async function ListingPage(props: PageProps<"/properties/[id]">) {
  const { id } = await props.params;
  return <ListingScreen id={id} />;
}
