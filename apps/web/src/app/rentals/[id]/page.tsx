import { LeaseScreen } from "@/components/rentals";

export default async function LeasePage(props: PageProps<"/rentals/[id]">) {
  const { id } = await props.params;
  return <LeaseScreen id={id} />;
}
