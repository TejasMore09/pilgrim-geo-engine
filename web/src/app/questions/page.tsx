import type { Metadata } from "next";
import Link from "next/link";
import { Empty, PageTitle, Sources } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { day, get, type Question } from "@/lib/api";

export const metadata: Metadata = { title: "Questions" };

export default async function Questions({ searchParams }: PageProps<"/questions">) {
  const params = await searchParams;
  const search = String(params.search ?? "").slice(0, 100);
  const topic = String(params.topic ?? "");
  const [all, medical] = await Promise.all([
    get<Question[]>("/questions?limit=200"),
    get<Question[]>("/questions?limit=200&medical=true"),
  ]);
  const topics = [...new Set(all.map((q) => q.topic))].sort();
  const shown = all.filter(
    (q) => (!topic || q.topic === topic) && q.question.toLowerCase().includes(search.toLowerCase()),
  );

  return (
    <>
      <PageTitle title="Questions">
        What people ask under hair videos, grouped by meaning. Only questions asked under at least two videos are
        listed. They are ranked by score: each mention counts 1 when new and loses half its weight every 90 days, so
        the score is the number of mentions with older ones counting less.
      </PageTitle>
      <form className="mb-4 flex flex-wrap items-center gap-2 text-sm">
        <input
          name="search"
          defaultValue={search}
          placeholder="Search questions"
          aria-label="Search questions"
          className="h-9 w-56 rounded-md border bg-white px-3"
        />
        <select name="topic" defaultValue={topic} aria-label="Topic" className="h-9 rounded-md border bg-white px-2">
          <option value="">All topics</option>
          {topics.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        <Button type="submit" variant="outline">
          Filter
        </Button>
        <span className="text-muted-foreground">{shown.length} questions</span>
      </form>
      {shown.length === 0 ? (
        <Empty>No questions match. Try a shorter search or another topic.</Empty>
      ) : (
        <div className="rounded-xl border bg-white">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-10 text-right">#</TableHead>
                <TableHead>Question</TableHead>
                <TableHead>Topic</TableHead>
                <TableHead className="text-right">Score</TableHead>
                <TableHead className="text-right">Mentions</TableHead>
                <TableHead>Latest</TableHead>
                <TableHead>Sources</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {shown.map((q) => (
                <TableRow key={q.group_id}>
                  <TableCell className="text-right tabular-nums text-muted-foreground">{all.indexOf(q) + 1}</TableCell>
                  <TableCell className="min-w-64 whitespace-normal">
                    <Link href={`/questions/${q.group_id}`} className="font-medium hover:underline">
                      {q.question}
                    </Link>
                  </TableCell>
                  <TableCell className="text-muted-foreground">{q.topic}</TableCell>
                  <TableCell className="text-right font-medium tabular-nums">{q.score.toFixed(1)}</TableCell>
                  <TableCell className="text-right tabular-nums">{q.mentions}</TableCell>
                  <TableCell>{day(q.latest)}</TableCell>
                  <TableCell>
                    <Sources urls={q.example_urls} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      <section className="mt-10" aria-labelledby="medical">
        <h2 id="medical" className="text-lg font-semibold">
          Medical — not for content
        </h2>
        <p className="mb-4 max-w-3xl text-sm text-muted-foreground">
          Questions about medicines, conditions and treatments. People ask them often, so they are tracked, but a
          cosmetics brand shouldn&apos;t answer them. They never become drafts. Content can point readers to a doctor.
        </p>
        {medical.length === 0 ? (
          <Empty>No medical questions asked under two or more videos yet.</Empty>
        ) : (
          <div className="rounded-xl border bg-white">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Question</TableHead>
                  <TableHead className="text-right">Score</TableHead>
                  <TableHead className="text-right">Mentions</TableHead>
                  <TableHead>Latest</TableHead>
                  <TableHead>Sources</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {medical.map((q) => (
                  <TableRow key={q.group_id}>
                    <TableCell className="min-w-64 whitespace-normal">
                      <Link href={`/questions/${q.group_id}`} className="hover:underline">
                        {q.question}
                      </Link>
                    </TableCell>
                    <TableCell className="text-right tabular-nums">{q.score.toFixed(1)}</TableCell>
                    <TableCell className="text-right tabular-nums">{q.mentions}</TableCell>
                    <TableCell>{day(q.latest)}</TableCell>
                    <TableCell>
                      <Sources urls={q.example_urls} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </section>
    </>
  );
}
