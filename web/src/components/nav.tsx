"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense } from "react";

const PAGES = [
  ["/", "This week"],
  ["/questions", "Questions"],
  ["/content", "Content"],
  ["/share-of-voice", "Share of voice"],
  ["/runs", "Runs (admin)"],
] as const;

function Links({ path }: { path: string | null }) {
  return (
    <nav className="-mx-2 flex flex-wrap gap-1 text-sm" aria-label="Main">
      {PAGES.map(([href, label]) => {
        const active = path !== null && (href === "/" ? path === "/" : path.startsWith(href));
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            className={`rounded-md px-2 py-1.5 ${active ? "bg-muted font-medium" : "text-muted-foreground hover:text-foreground"}`}
          >
            {label}
          </Link>
        );
      })}
    </nav>
  );
}

function ActiveLinks() {
  return <Links path={usePathname()} />;
}

export function Nav() {
  return (
    <Suspense fallback={<Links path={null} />}>
      <ActiveLinks />
    </Suspense>
  );
}
