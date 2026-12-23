import { toNextJsHandler } from "better-auth/next-js";
import { auth } from "@/lib/auth";

const notConfigured = () => Response.json({ message: "Sign-in is not configured." }, { status: 404 });

export const { GET, POST } = auth ? toNextJsHandler(auth) : { GET: notConfigured, POST: notConfigured };
