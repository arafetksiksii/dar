// Creates or updates Better Auth's tables in the `auth` schema. Run: pnpm auth:migrate
import { getMigrations } from "better-auth/db/migration";
import { auth } from "../src/lib/auth.ts";

if (!auth) throw new Error("Set DATABASE_URL and BETTER_AUTH_SECRET in .env first.");
const { toBeCreated, toBeAdded, runMigrations } = await getMigrations(auth.options);
console.info(`Creating ${toBeCreated.length} table(s), adding to ${toBeAdded.length}.`);
await runMigrations();
process.exit(0);
