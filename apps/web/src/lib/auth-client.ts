import { createAuthClient } from "better-auth/react";
import { jwtClient } from "better-auth/client/plugins";

// Same origin: Better Auth answers on this app's /api/auth.
export const authClient = createAuthClient({ plugins: [jwtClient()] });

/** A short-lived JWT for the API, or null when there is no session. */
export async function fetchApiToken(): Promise<string | null> {
  const { data } = await authClient.token();
  return data?.token ?? null;
}
