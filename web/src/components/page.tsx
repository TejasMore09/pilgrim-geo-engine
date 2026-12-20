import type { ReactNode } from "react";

export function PageTitle({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mb-6 max-w-3xl">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      {children && <p className="mt-1.5 text-muted-foreground">{children}</p>}
    </div>
  );
}

export function Panel({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="rounded-xl border bg-white p-5">
      <h2 className="font-medium">{title}</h2>
      {note && <p className="mt-1 text-sm text-muted-foreground">{note}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-lg border border-dashed p-6 text-sm text-muted-foreground">{children}</p>;
}

/** Links to the original comments, without showing their text. */
export function Sources({ urls }: { urls: string[] }) {
  return (
    <span className="flex gap-2">
      {urls.map((url, i) => (
        <a key={url} href={url} target="_blank" rel="noreferrer" className="text-[#1b64be] underline-offset-2 hover:underline">
          {i + 1}
          <span className="sr-only"> (comment on YouTube)</span>
        </a>
      ))}
    </span>
  );
}
