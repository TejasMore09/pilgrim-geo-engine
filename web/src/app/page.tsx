import Link from "next/link";
import { Empty, PageTitle, Panel } from "@/components/page";
import { RANGE_NOTE, ShareBars } from "@/components/share-bars";
import { Badge } from "@/components/ui/badge";
import {
  day,
  get,
  latestShare,
  OWN_BRAND,
  time,
  type BrandShare,
  type DraftSummary,
  type Question,
  type Run,
} from "@/lib/api";

export default async function ThisWeek() {
  const [questions, shares, drafts, runs] = await Promise.all([
    get<Question[]>("/questions?limit=8"),
    get<BrandShare[]>("/share-of-voice"),
    get<DraftSummary[]>("/drafts"),
    get<Run[]>("/runs?limit=1"),
  ]);
  const { date, rows } = latestShare(shares);
  const models = [...new Set(rows.map((r) => r.model))];
  const own = rows.filter((r) => r.brand === OWN_BRAND);
  const ready = drafts.filter((d) => d.status === "ready").slice(0, 3);

  return (
    <>
      <PageTitle title="This week in hair fall">
        What shoppers are asking, what to write next, and how often AI answers mention Pilgrim.
        {runs[0] && ` Updated ${time(runs[0].started_at)}.`}
      </PageTitle>

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel
          title="Is Pilgrim in the AI answers?"
          note={
            date &&
            own.map((r) => `${r.answers_mentioning} of ${r.total_questions} questions on ${r.model.split(" ")[0]}`).join(", ") +
              `. Measured ${day(date)}.`
          }
        >
          {models.length === 0 ? (
            <Empty>No measurement yet.</Empty>
          ) : (
            <div className="space-y-5">
              {models.map((model) => (
                <div key={model}>
                  <h3 className="mb-1.5 text-sm text-muted-foreground">{model}</h3>
                  <ShareBars rows={rows.filter((r) => r.model === model)} />
                </div>
              ))}
              <p className="text-xs text-muted-foreground">{RANGE_NOTE}</p>
              <Link href="/share-of-voice" className="text-sm text-[#1b64be] hover:underline">
                How this is measured, and the trend
              </Link>
            </div>
          )}
        </Panel>

        <div className="space-y-6">
          <Panel title="What people are asking" note="Ranked by how often and how recently.">
            {questions.length === 0 ? (
              <Empty>No questions collected yet.</Empty>
            ) : (
              <ol className="divide-y text-sm">
                {questions.map((q) => (
                  <li key={q.group_id} className="flex items-baseline justify-between gap-4 py-2">
                    <Link href={`/questions/${q.group_id}`} className="hover:underline">
                      {q.question}
                    </Link>
                    <span className="shrink-0 tabular-nums text-muted-foreground">{q.mentions} mentions</span>
                  </li>
                ))}
              </ol>
            )}
            <Link href="/questions" className="mt-3 inline-block text-sm text-[#1b64be] hover:underline">
              All questions
            </Link>
          </Panel>

          <Panel title="Ready for your review" note="Drafts that passed the claim checks.">
            {ready.length === 0 ? (
              <Empty>No drafts yet.</Empty>
            ) : (
              <ul className="space-y-3 text-sm">
                {ready.map((d) => (
                  <li key={d.id} className="flex items-start gap-3">
                    <Badge variant="secondary">{d.format}</Badge>
                    <Link href={`/content/${d.id}`} className="font-medium hover:underline">
                      {d.title}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </>
  );
}
