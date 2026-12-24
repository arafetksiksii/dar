import { StatementScreen } from "@/components/reports";

export default async function StatementPage(props: PageProps<"/reports/statements/[id]">) {
  const { id } = await props.params;
  return <StatementScreen id={id} />;
}
