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
    get<Run[]>("/runs?limit=20"),
  ]);
  // The last finished run. Runs from the command line are often one step, so a weekly run comes first.
  const finished = runs.filter((r) => r.status !== "running");
  const last = finished.find((r) => r.trigger !== "cli") ?? finished[0];
  const { date, rows } = latestShare(shares);
  const models = [...new Set(rows.map((r) => r.model))];
  const own = rows.filter((r) => r.brand === OWN_BRAND);
  const ready = drafts.filter((d) => d.status === "ready" && d.problems.length === 0).slice(0, 3);

  return (
    <>
      <PageTitle title="This week in hair fall">
        What shoppers are asking, what to write next, and how often AI answers mention Pilgrim.
      </PageTitle>
      {last && <LastRun run={last} />}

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
          <Panel title="What people are asking" note="Ranked by score: mentions, with older ones counting less.">
            {questions.length === 0 ? (
              <Empty>No questions collected yet.</Empty>
            ) : (
              <ol className="divide-y text-sm">
                {questions.map((q) => (
                  <li key={q.group_id} className="flex items-baseline justify-between gap-4 py-2">
                    <Link href={`/questions/${q.group_id}`} className="hover:underline">
                      {q.question}
                    </Link>
                    <span className="shrink-0 tabular-nums text-muted-foreground">
                      score {q.score.toFixed(1)}, {q.mentions} mentions
                    </span>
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

const OUTCOME: Record<string, { word: string; tone: string }> = {
  succeeded: { word: "OK", tone: "text-emerald-700" },
  partial: { word: "OK with problems", tone: "text-amber-700" },
  skipped: { word: "OK, nothing to do", tone: "text-emerald-700" },
  failed: { word: "failed", tone: "text-destructive" },
  running: { word: "running now", tone: "text-muted-foreground" },
};

const STARTED: Record<string, string> = {
  schedule: "weekly schedule",
  manual: "started on GitHub",
  api: "started from the API",
  cli: "started by hand",
};

function LastRun({ run }: { run: Run }) {
  const outcome = OUTCOME[run.status] ?? { word: run.status, tone: "text-muted-foreground" };
  return (
    <p className="-mt-3 mb-6 text-sm text-muted-foreground">
      Last run: <span className={`font-medium ${outcome.tone}`}>{outcome.word}</span>, {time(run.started_at)}
      {STARTED[run.trigger] ? `, ${STARTED[run.trigger]}` : ""}.{" "}
      <Link href="/runs" className="text-[#1b64be] hover:underline">
        Details
      </Link>
    </p>
  );
}
