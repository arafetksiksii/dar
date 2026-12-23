"use client";

import { ExclamationTriangleIcon, XMarkIcon } from "@heroicons/react/24/outline";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiError } from "@/lib/api";

type Failure = { message: string; requestId: string | null };
type Report = (error: unknown) => void;

const ReportContext = createContext<Report>(() => {});

/** Every failure in the app lands in the one banner this renders. */
export function Feedback({ children }: { children: ReactNode }) {
  const [failure, setFailure] = useState<Failure | null>(null);
  const report = useCallback<Report>((error) => {
    if (error instanceof ApiError) setFailure({ message: error.message, requestId: error.requestId });
    else setFailure({ message: "Something went wrong. Try again.", requestId: null });
  }, []);
  return (
    <ReportContext value={report}>
      {children}
      {failure && (
        <div
          role="alert"
          className="fixed inset-x-3 bottom-3 z-50 mx-auto flex max-w-lg items-start gap-3 rounded-xl border border-red-200 bg-red-50 p-3 text-red-800 shadow-lg"
        >
          <ExclamationTriangleIcon className="mt-0.5 size-5 shrink-0" />
          <div className="min-w-0 flex-1">
            <p>{failure.message}</p>
            {failure.requestId && <p className="mt-1 text-xs break-all text-red-700">Reference: {failure.requestId}</p>}
          </div>
          <button type="button" onClick={() => setFailure(null)} aria-label="Dismiss" className="shrink-0">
            <XMarkIcon className="size-5" />
          </button>
        </div>
      )}
    </ReportContext>
  );
}

export function useReport(): Report {
  return useContext(ReportContext);
}

/**
 * Loads data for `key` and reloads whenever the key changes. A failure goes to the banner and
 * leaves `failed` set. Callers remount per agency, so stale data is never another agency's.
 */
export function useLoad<T>(key: string, load: () => Promise<T>) {
  const report = useReport();
  const [result, setResult] = useState<{ key: string; data?: T; failed?: boolean } | null>(null);
  useEffect(() => {
    let current = true;
    load().then(
      (data) => current && setResult({ key, data }),
      (error: unknown) => {
        if (!current) return;
        report(error);
        setResult({ key, failed: true });
      },
    );
    return () => {
      current = false;
    };
    // The key names everything the load depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  // The last data stays on screen while a new key loads, so a reload after a save does not flash.
  const fresh = result?.key === key ? result : null;
  return { data: result?.data, loading: !fresh, failed: fresh?.failed ?? false };
}
