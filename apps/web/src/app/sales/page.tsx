import { SalesScreen } from "@/components/sales";

export default async function SalesPage(props: PageProps<"/sales">) {
  const { sale } = await props.searchParams;
  return <SalesScreen open={typeof sale === "string" ? sale : undefined} />;
}
