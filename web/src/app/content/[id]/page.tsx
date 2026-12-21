import Link from "next/link";
import { notFound } from "next/navigation";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Panel } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { day, getOrNull, type Draft } from "@/lib/api";

export default async function DraftPage({ params }: PageProps<"/content/[id]">) {
  const { id } = await params;
  const draft = /^\d+$/.test(id) ? await getOrNull<Draft>(`/drafts/${id}`) : null;
  if (!draft) notFound();
  const versions = draft.checks.versions ?? 1;
  const problems = draft.checks.problems_by_version ?? [];

  return (
    <>
      <Link href="/content" className="text-sm text-muted-foreground hover:underline">
        All content
      </Link>
      <div className="mt-3 grid gap-6 lg:grid-cols-[1fr_18rem]">
        <article className="rounded-xl border bg-white p-6 sm:p-8">
          <h1 className="text-2xl font-semibold tracking-tight">{draft.title}</h1>
          <div className="draft mt-4">
            <Markdown remarkPlugins={[remarkGfm]}>{draft.body_md}</Markdown>
          </div>
        </article>
        <aside className="space-y-4">
          <Panel title="Before publishing">
            <div className="space-y-3 text-sm">
              <p>
                <Badge variant={draft.status === "ready" && draft.problems.length === 0 ? "secondary" : "destructive"}>
                  {draft.status !== "ready"
                    ? "Blocked by checks"
                    : draft.problems.length > 0
                      ? "Needs rewrite"
                      : "Passed automatic checks"}
                </Badge>
              </p>
              {draft.problems.length > 0 && (
                <ul className="list-disc space-y-1 pl-4 text-destructive">
                  {draft.problems.map((p) => (
                    <li key={p}>{p}</li>
                  ))}
                </ul>
              )}
              <p className="text-muted-foreground">
                Read it through, check the product facts against the live pages, then publish.
              </p>
              <p>
                Answers{" "}
                <Link href={`/questions/${draft.group_id}`} className="text-[#1b64be] hover:underline">
                  {draft.question}
                </Link>
              </p>
              <p className="text-muted-foreground">
                Written by {draft.model} on {day(draft.created_at)}, version {versions}.
              </p>
            </div>
          </Panel>
          <Panel title="Structured data">
            <details className="text-sm">
              <summary className="cursor-pointer text-muted-foreground">
                {String(draft.json_ld["@type"])} JSON-LD for the page&apos;s head
              </summary>
              <pre className="mt-2 max-h-80 overflow-auto rounded-md bg-muted p-2 text-xs">
                {JSON.stringify(draft.json_ld, null, 2)}
              </pre>
            </details>
          </Panel>
          {problems.some((p) => p.length > 0) && (
            <Panel title="What the checks caught">
              <ul className="list-disc space-y-2 pl-4 text-sm text-muted-foreground">
                {problems.flatMap((list, i) =>
                  list.map((p, n) => (
                    <li key={`${i}-${n}`}>
                      Version {i + 1}: {p}
                    </li>
                  )),
                )}
              </ul>
            </Panel>
          )}
        </aside>
      </div>
    </>
  );
}
