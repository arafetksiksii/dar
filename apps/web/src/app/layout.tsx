import type { Metadata } from "next";
import { Geist } from "next/font/google";
import { connection } from "next/server";
import { Feedback } from "@/components/feedback";
import { SessionGate } from "@/components/session";
import { auth } from "@/lib/auth";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Dar",
  description: "The operating system of your real estate agency.",
};

export default async function RootLayout({ children }: LayoutProps<"/">) {
  // Whether sign-in is configured is read when the page is served, not frozen at build time.
  await connection();
  return (
    <html lang="en" className={`${geistSans.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col font-sans">
        <Feedback>
          <SessionGate mode={auth ? "auth" : "dev"}>{children}</SessionGate>
        </Feedback>
      </body>
    </html>
  );
}
