import Link from "next/link";
import { notFound } from "next/navigation";
import { PageTitle, Panel } from "@/components/page";
import { day, getOrNull, type QuestionDetail } from "@/lib/api";

const KINDS: Record<string, string> = { question: "questions", complaint: "complaints", recommendation: "recommendations" };

export default async function QuestionPage({ params }: PageProps<"/questions/[id]">) {
  const { id } = await params;
  const q = await getOrNull<QuestionDetail>(`/questions/${encodeURIComponent(id)}`);
  if (!q) notFound();
  const most = Math.max(...q.by_week.map((w) => w.mentions), 1);

  return (
    <>
      <Link href="/questions" className="text-sm text-muted-foreground hover:underline">
        All questions
      </Link>
      <div className="mt-2">
        <PageTitle title={q.question}>
          {q.group_id}, {q.topic}. {q.mentions} mentions under {q.videos} videos, most recently on {day(q.latest)}:{" "}
          {Object.entries(q.kinds)
            .map(([kind, n]) => `${n} ${KINDS[kind] ?? kind}`)
            .join(", ")}
          .
        </PageTitle>
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Panel title="How people put it" note="Comments reworded in plain English, without personal details.">
          <ul className="list-disc space-y-1.5 pl-5 text-sm">
            {q.wordings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </Panel>
        <Panel title="Mentions by week" note="The past year, by the date of the comment.">
          <ul className="max-h-80 space-y-1 overflow-y-auto text-sm">
            {q.by_week.map((w) => (
              <li key={w.week} className="grid grid-cols-[6.5rem_1fr_2rem] items-center gap-3">
                <span className="text-muted-foreground">{day(w.week)}</span>
                <span className="block h-3 rounded-r bg-[#257de0]" style={{ width: `${(100 * w.mentions) / most}%` }} />
                <span className="text-right tabular-nums">{w.mentions}</span>
              </li>
            ))}
          </ul>
        </Panel>
        <Panel title="Where it was asked" note="Opens the original comment on YouTube, newest first.">
          <ol className="max-h-80 list-decimal space-y-1 overflow-y-auto pl-6 text-sm">
            {q.urls.map((url) => (
              <li key={url}>
                <a href={url} target="_blank" rel="noreferrer" className="break-all text-[#1b64be] hover:underline">
                  {url.replace("https://www.", "")}
                </a>
              </li>
            ))}
          </ol>
        </Panel>
      </div>
    </>
  );
}
