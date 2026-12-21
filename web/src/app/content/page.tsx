import type { Metadata } from "next";
import Link from "next/link";
import { Empty, PageTitle } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { day, get, type DraftSummary, type Opportunity } from "@/lib/api";

export const metadata: Metadata = { title: "Content" };

const pct = (n: number) => `${Math.round(n * 100)}%`;

export default async function Content() {
  const [drafts, opportunities] = await Promise.all([
    get<DraftSummary[]>("/drafts"),
    get<Opportunity[]>("/opportunities"),
  ]);

  return (
    <>
      <PageTitle title="Content">
        Drafts for the questions worth answering first. Each one passed the claim checks, and each one still needs a
        person to read it before it goes live. A draft that fails a check added since it was written is held back
        until it&apos;s rewritten.
      </PageTitle>

      {drafts.length === 0 ? (
        <Empty>No drafts yet. They&apos;re written at the end of the weekly run.</Empty>
      ) : (
        <ul className="grid gap-4 md:grid-cols-3">
          {drafts.map((d) => (
            <li key={d.id} className="relative flex flex-col rounded-xl border bg-white p-5 hover:border-foreground/30">
              <div className="flex gap-2">
                <Badge variant="secondary">{d.format}</Badge>
                {d.problems.length > 0 && <Badge variant="destructive">Needs rewrite</Badge>}
              </div>
              <Link href={`/content/${d.id}`} className="mt-3 font-medium after:absolute after:inset-0">
                {d.title}
              </Link>
              <p className="mt-2 flex-1 text-sm text-muted-foreground">Answers: {d.question}</p>
              {d.problems.length > 0 && (
                <p className="mt-2 text-sm text-destructive">Held back from export: {d.problems[0]}</p>
              )}
              <p className="mt-3 text-xs text-muted-foreground">
                {d.group_id}, written {day(d.created_at)}
              </p>
            </li>
          ))}
        </ul>
      )}

      <h2 className="mt-10 text-lg font-medium">What to write next</h2>
      <p className="mt-1 mb-4 max-w-3xl text-sm text-muted-foreground">
        Score: 40% demand, 30% fit with a Pilgrim product, 30% AI gap. The AI gap is how often AI answers to the closest
        buyer questions name a competitor but not Pilgrim. Medical questions are never suggested. A question about
        another brand&apos;s product becomes a page about that product type that names no brand.
      </p>
      {opportunities.length === 0 ? (
        <Empty>Nothing scored yet.</Empty>
      ) : (
        <div className="rounded-xl border bg-white">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Question</TableHead>
                <TableHead className="text-right">Score</TableHead>
                <TableHead className="text-right">Demand</TableHead>
                <TableHead className="text-right">Fit</TableHead>
                <TableHead className="text-right">AI gap</TableHead>
                <TableHead>Verdict</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {opportunities.map((o) => (
                <TableRow key={o.group_id} className={o.suitable ? "" : "text-muted-foreground"}>
                  <TableCell className="min-w-56 whitespace-normal">
                    <Link href={`/questions/${o.group_id}`} className="font-medium hover:underline">
                      {o.question}
                    </Link>
                    {o.page_question && (
                      <span className="mt-1 block text-sm text-muted-foreground">Page: {o.page_question}</span>
                    )}
                  </TableCell>
                  <TableCell className="text-right font-medium tabular-nums">{pct(o.score)}</TableCell>
                  <TableCell className="text-right tabular-nums">{pct(o.demand)}</TableCell>
                  <TableCell className="text-right tabular-nums">{pct(o.relevance)}</TableCell>
                  <TableCell className="text-right tabular-nums">{pct(o.ai_gap)}</TableCell>
                  <TableCell className="min-w-64 whitespace-normal">
                    {o.suitable ? <Badge variant="secondary">Write {o.best_format}</Badge> : <Badge variant="outline">Skip</Badge>}{" "}
                    <span className="text-sm">{o.reason}</span>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </>
  );
}
