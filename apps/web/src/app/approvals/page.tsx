import { ApprovalsScreen } from "@/components/approvals";

export default async function ApprovalsPage(props: PageProps<"/approvals">) {
  const { decided } = await props.searchParams;
  return <ApprovalsScreen decided={decided === "1"} />;
}
