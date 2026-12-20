import type { Metadata } from "next";
import { Geist } from "next/font/google";
import Link from "next/link";
import { Nav } from "@/components/nav";
import "./globals.css";

const sans = Geist({ variable: "--font-sans", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "Pilgrim GEO engine", template: "%s | Pilgrim GEO engine" },
  description: "What shoppers ask about hair fall, what to write next, and how often AI answers mention Pilgrim.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${sans.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col bg-[#faf9f7]">
        <header className="border-b bg-white">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-3 sm:px-6">
            <Link href="/" className="font-semibold tracking-tight">
              Pilgrim GEO engine
            </Link>
            <Nav />
          </div>
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6">{children}</main>
        <footer className="mx-auto w-full max-w-6xl px-4 py-6 text-xs text-muted-foreground sm:px-6">
          Unofficial prototype for the Pilgrim AI Intern Challenge. Questions come from public YouTube comments.
        </footer>
      </body>
    </html>
  );
}
