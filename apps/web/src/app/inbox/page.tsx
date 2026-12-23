import { Suspense } from "react";
import { InboxScreen, InboxSkeleton } from "@/components/inbox";

export default function InboxPage() {
  // The open conversation lives in the URL (?c=), which the screen reads with useSearchParams.
  return (
    <Suspense fallback={<InboxSkeleton />}>
      <InboxScreen />
    </Suspense>
  );
}
