import { betterAuth } from "better-auth";
import { jwt } from "better-auth/plugins";
import { PostgresDialect } from "kysely";
import { Pool } from "pg";

// The API checks these against its AUTH_ISSUER and AUTH_AUDIENCE.
export const API_AUDIENCE = "dar-api";
const TOKEN_LIFETIME = "15m";

function createAuth(databaseUrl: string, baseURL: string) {
  return betterAuth({
    baseURL,
    database: {
      dialect: new PostgresDialect({ pool: new Pool({ connectionString: databaseUrl }) }),
      type: "postgres",
      // Its own schema, so its tables never meet the API's.
      schemaName: "auth",
    },
    emailAndPassword: { enabled: true },
    plugins: [
      jwt({
        jwt: {
          issuer: baseURL,
          audience: API_AUDIENCE,
          expirationTime: TOKEN_LIFETIME,
          // The API needs who and how to reach them, not the whole user row.
          definePayload: ({ user }) => ({ email: user.email, name: user.name }),
        },
      }),
    ],
  });
}

const { DATABASE_URL, BETTER_AUTH_SECRET, BETTER_AUTH_URL } = process.env;

/** Null when sign-in is not configured: the app then runs with the development sign-in. */
export const auth =
  DATABASE_URL && BETTER_AUTH_SECRET ? createAuth(DATABASE_URL, BETTER_AUTH_URL ?? "http://localhost:5000") : null;
