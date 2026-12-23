import { CustomerScreen } from "@/components/customer";

export default async function CustomerPage(props: PageProps<"/customers/[id]">) {
  const { id } = await props.params;
  return <CustomerScreen id={id} />;
}
