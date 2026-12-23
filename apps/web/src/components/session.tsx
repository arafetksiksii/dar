"use client";

import { BuildingOffice2Icon } from "@heroicons/react/24/outline";
import { createContext, useContext, useState, useSyncExternalStore, type FormEvent, type ReactNode } from "react";
import { ApiError, configureApi, createAgency, devUserId, forgetToken, listAgencies, setAgency, type Agency } from "@/lib/api";
import { authClient, fetchApiToken } from "@/lib/auth-client";
import { useLoad, useReport } from "./feedback";
import { Shell } from "./shell";
import { Bar, Field } from "./ui";

export type AuthMode = "auth" | "dev";

type Session = {
  mode: AuthMode;
  name: string;
  agency: Agency;
  agencies: Agency[];
  chooseAgency: (id: string) => void;
  addAgency: (agency: Agency) => void;
  signOut: () => void;
};

const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession must be used inside SessionGate");
  return session;
}

/** Shows sign-in until someone is signed in, then the first-run agency step, then the app. */
export function SessionGate({ mode, children }: { mode: AuthMode; children: ReactNode }) {
  return mode === "auth" ? <AuthGate>{children}</AuthGate> : <DevGate>{children}</DevGate>;
}

function AuthGate({ children }: { children: ReactNode }) {
  const { data, isPending, refetch } = authClient.useSession();
  if (isPending) return <GateSkeleton />;
  if (!data) {
    configureApi({ credentials: null, onSignedOut: () => {} });
    return <SignIn onSignedIn={() => void refetch()} />;
  }
  configureApi({ credentials: { mode: "auth", fetchToken: fetchApiToken }, onSignedOut: () => void refetch() });
  const signOut = () => {
    forgetToken();
    void authClient.signOut().then(() => refetch());
  };
  return (
    <Workspace mode="auth" userKey={data.user.id} name={data.user.name || data.user.email} signOut={signOut}>
      {children}
    </Workspace>
  );
}

function SignIn({ onSignedIn }: { onSignedIn: () => void }) {
  const report = useReport();
  const [signingUp, setSigningUp] = useState(false);
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email"));
    const password = String(form.get("password"));
    setBusy(true);
    const { error } = signingUp
      ? await authClient.signUp.email({ email, password, name: String(form.get("name")) })
      : await authClient.signIn.email({ email, password });
    setBusy(false);
    if (error) report(new ApiError(error.message ?? "Sign-in failed.", error.status, null));
    else onSignedIn();
  }
  return (
    <Welcome subtitle={signingUp ? "Create your account." : "Sign in to your agency."}>
      <form onSubmit={submit} className="space-y-4">
        {signingUp && (
          <Field label="Your name">
            <input name="name" required autoComplete="name" className="input" />
          </Field>
        )}
        <Field label="Email">
          <input name="email" type="email" required autoComplete="email" className="input" />
        </Field>
        <Field label="Password">
          <input
            name="password"
            type="password"
            required
            minLength={8}
            autoComplete={signingUp ? "new-password" : "current-password"}
            className="input"
          />
        </Field>
        <button type="submit" disabled={busy} className="btn-primary w-full">
          {signingUp ? "Create account" : "Sign in"}
        </button>
      </form>
      <p className="text-center text-neutral-600">
        {signingUp ? "Already have an account?" : "New to Dar?"}{" "}
        <button type="button" onClick={() => setSigningUp(!signingUp)} className="font-medium text-primary-700">
          {signingUp ? "Sign in" : "Create an account"}
        </button>
      </p>
    </Welcome>
  );
}

// localStorage is the store; `storage` events keep other tabs in step.
const DEV_NAME_KEY = "dar.devName";
const listeners = new Set<() => void>();
function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}
function saveDevName(name: string | null) {
  if (name) localStorage.setItem(DEV_NAME_KEY, name);
  else localStorage.removeItem(DEV_NAME_KEY);
  listeners.forEach((listener) => listener());
}

function DevGate({ children }: { children: ReactNode }) {
  // undefined on the server, where localStorage does not exist.
  const name = useSyncExternalStore(subscribe, () => localStorage.getItem(DEV_NAME_KEY), () => undefined);
  if (name === undefined) return <GateSkeleton />;
  if (!name) {
    configureApi({ credentials: null, onSignedOut: () => {} });
    return <DevSignIn />;
  }
  configureApi({ credentials: { mode: "dev", userId: devUserId(name) }, onSignedOut: () => saveDevName(null) });
  return (
    <Workspace mode="dev" userKey={devUserId(name)} name={name} signOut={() => saveDevName(null)}>
      {children}
    </Workspace>
  );
}

function DevSignIn() {
  const [name, setName] = useState("");
  const valid = devUserId(name).length > 0;
  return (
    <Welcome subtitle="Development sign-in: sign-in is not configured.">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (valid) saveDevName(name.trim());
        }}
        className="space-y-4"
      >
        <Field label="Your name">
          <input autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={64} className="input" />
        </Field>
        <button type="submit" disabled={!valid} className="btn-primary w-full">
          Continue
        </button>
      </form>
    </Welcome>
  );
}

const AGENCY_KEY = "dar.agency";

function Workspace(props: { mode: AuthMode; userKey: string; name: string; signOut: () => void; children: ReactNode }) {
  const [version, setVersion] = useState(0);
  const [chosen, setChosen] = useState<string | null>(() =>
    typeof window === "undefined" ? null : localStorage.getItem(AGENCY_KEY),
  );
  const { data: agencies, failed } = useLoad(`agencies:${props.userKey}:${version}`, listAgencies);
  if (!agencies) {
    if (!failed) return <GateSkeleton />;
    return (
      <Welcome subtitle="Your agencies could not be loaded.">
        <button type="button" onClick={() => setVersion(version + 1)} className="btn-primary w-full">
          Try again
        </button>
      </Welcome>
    );
  }
  const choose = (id: string) => {
    localStorage.setItem(AGENCY_KEY, id);
    setChosen(id);
  };
  const addAgency = (agency: Agency) => {
    choose(agency.id);
    setVersion(version + 1);
  };
  if (agencies.length === 0) {
    setAgency(null);
    return (
      <Welcome subtitle="Create your agency to get started.">
        <CreateAgency onCreated={addAgency} />
      </Welcome>
    );
  }
  const agency = agencies.find((a) => a.id === chosen) ?? agencies[0];
  setAgency(agency.id);
  const session: Session = {
    mode: props.mode,
    name: props.name,
    agency,
    agencies,
    chooseAgency: choose,
    addAgency,
    signOut: props.signOut,
  };
  return (
    <SessionContext value={session}>
      {/* Remount the page per agency so nothing from one agency shows in another. */}
      <Shell key={agency.id}>{props.children}</Shell>
    </SessionContext>
  );
}

export function CreateAgency({ onCreated }: { onCreated: (agency: Agency) => void }) {
  const report = useReport();
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      onCreated(await createAgency(String(new FormData(event.currentTarget).get("name")).trim()));
    } catch (error) {
      report(error);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="Agency name">
        <input name="name" required minLength={2} maxLength={120} autoFocus className="input" placeholder="Dar El Bahr Immobilier" />
      </Field>
      <button type="submit" disabled={busy} className="btn-primary w-full">
        Create agency
      </button>
    </form>
  );
}

function Welcome({ subtitle, children }: { subtitle: string; children: ReactNode }) {
  return (
    <main className="flex flex-1 items-center justify-center px-4 py-16">
      <div className="card w-full max-w-sm space-y-6 p-8">
        <div className="space-y-3 text-center">
          <span className="mx-auto flex size-11 items-center justify-center rounded-xl bg-primary-700 text-white">
            <BuildingOffice2Icon className="size-6" />
          </span>
          <h1 className="text-2xl font-semibold">Dar</h1>
          <p className="text-neutral-600">{subtitle}</p>
        </div>
        {children}
      </div>
    </main>
  );
}

function GateSkeleton() {
  return (
    <main className="flex flex-1 items-center justify-center px-4 py-16" aria-busy="true">
      <div className="card w-full max-w-sm space-y-4 p-8">
        <Bar className="mx-auto size-11 rounded-xl" />
        <Bar className="mx-auto h-7 w-20" />
        <Bar className="mx-auto h-4 w-48" />
        <Bar className="h-10 w-full" />
      </div>
    </main>
  );
}
