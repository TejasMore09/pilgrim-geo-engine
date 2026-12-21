import type { Metadata } from "next";
import { Empty, PageTitle, Panel } from "@/components/page";
import { RANGE_NOTE, ShareBars } from "@/components/share-bars";
import { Trend } from "@/components/trend";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ALL, day, get, type BrandShare, type BuyerAnswer, type CitedSite, type OtherBrand } from "@/lib/api";

export const metadata: Metadata = { title: "Share of voice" };

const QUESTION_IDS = Array.from({ length: 20 }, (_, i) => `q${String(i + 1).padStart(2, "0")}`);

export default async function ShareOfVoice({ searchParams }: PageProps<"/share-of-voice">) {
  const asked = String((await searchParams).q ?? "");
  const questionId = QUESTION_IDS.includes(asked) ? asked : "q01";
  const [rows, sites, answers, others] = await Promise.all([
    get<BrandShare[]>("/share-of-voice"),
    get<CitedSite[]>("/share-of-voice/citations"),
    get<BuyerAnswer[]>(`/share-of-voice/answers?question_id=${questionId}`),
    get<OtherBrand[]>("/share-of-voice/other-brands"),
  ]);
  const trend = rows.filter((r) => !r.grounded);
  const latest = trend.at(-1)?.run_date;
  const models = [...new Set(trend.map((r) => r.model))];
  const searched = rows.filter((r) => r.grounded && r.brand !== ALL);
  const searchDate = searched.at(-1)?.run_date;
  const otherDate = others.at(-1)?.run_date;
  const otherModels = [...new Set(others.filter((o) => o.run_date === otherDate).map((o) => o.model))];
  const otherBrands = [...new Set(others.filter((o) => o.run_date === otherDate).map((o) => o.brand))].sort(
    (a, b) =>
      others.filter((o) => o.run_date === otherDate && o.brand === b).reduce((n, o) => n + o.answers_naming, 0) -
        others.filter((o) => o.run_date === otherDate && o.brand === a).reduce((n, o) => n + o.answers_naming, 0) ||
      a.localeCompare(b),
  );

  return (
    <>
      <PageTitle title="Share of voice">
        How often AI answers name each brand. Every week, the same 20 buyer questions are asked three times per model. A
        brand counts for a question when at least two of the three answers name it.
      </PageTitle>
      {!latest ? (
        <Empty>No complete measurement yet.</Empty>
      ) : (
        <div className="space-y-6">
          <div className="grid gap-6 lg:grid-cols-2">
            {models.map((model) => {
              const now = trend.filter((r) => r.model === model && r.run_date === latest);
              const total = now.find((r) => r.brand === ALL);
              return (
                <Panel
                  key={model}
                  title={model}
                  note={
                    <>
                      {day(latest)}. Answers from the model&apos;s memory, without web search.
                      {total?.stability != null &&
                        ` When a brand came up at all, all three answers agreed ${Math.round(total.stability * 100)}% of the time.`}{" "}
                      {RANGE_NOTE}
                    </>
                  }
                >
                  <ShareBars rows={now.filter((r) => r.brand !== ALL)} />
                </Panel>
              );
            })}
          </div>

          <Panel title="Week by week" note="Questions out of 20 where the brand counts.">
            <div className="grid gap-8 lg:grid-cols-2">
              {models.map((model) => {
                const series = trend.filter((r) => r.model === model && r.brand !== ALL);
                const weeks = new Set(series.map((r) => r.run_date)).size;
                return (
                  <div key={model}>
                    <h3 className="mb-2 text-sm font-medium">{model}</h3>
                    {weeks > 1 ? <Trend rows={series} /> : <Empty>The line starts with the second measurement.</Empty>}
                  </div>
                );
              })}
            </div>
            <details className="mt-4 text-sm">
              <summary className="cursor-pointer text-muted-foreground">All numbers as a table</summary>
              <Table className="mt-2">
                <TableHeader>
                  <TableRow>
                    <TableHead>Date</TableHead>
                    <TableHead>Model</TableHead>
                    <TableHead>Brand</TableHead>
                    <TableHead className="text-right">Questions</TableHead>
                    <TableHead className="text-right">95% range</TableHead>
                    <TableHead className="text-right">Single answers</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {trend
                    .filter((r) => r.brand !== ALL)
                    .map((r) => (
                      <TableRow key={`${r.run_date}${r.model}${r.brand}`}>
                        <TableCell>{day(r.run_date)}</TableCell>
                        <TableCell>{r.model}</TableCell>
                        <TableCell>{r.brand}</TableCell>
                        <TableCell className="text-right tabular-nums">
                          {r.answers_mentioning} of {r.total_questions}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          {Math.round(r.low * 100)}–{Math.round(r.high * 100)}%
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          {r.raw_mentions} of {r.raw_answers}
                        </TableCell>
                      </TableRow>
                    ))}
                </TableBody>
              </Table>
            </details>
          </Panel>

          {searchDate && (
            <div className="grid gap-6 lg:grid-cols-2">
              <Panel
                title="When the AI can search the web"
                note={`${day(searchDate)}. A smaller sample: each question asked once, so read it as a hint and not a trend.`}
              >
                <ShareBars rows={searched.filter((r) => r.run_date === searchDate)} />
              </Panel>
              <Panel title="Sites it cited" note="Getting mentioned on these pages is one way into AI answers.">
                {sites.length === 0 ? (
                  <Empty>No site was cited in this sample.</Empty>
                ) : (
                  <ul className="columns-2 gap-6 text-sm">
                    {sites.map((s) => (
                      <li key={s.domain} className="flex justify-between gap-2 py-0.5">
                        <span className="truncate">{s.domain}</span>
                        <span className="tabular-nums text-muted-foreground">{s.answers_citing}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>
            </div>
          )}

          <Panel
            title="Other brands named"
            note={
              otherDate
                ? `${day(otherDate)}. Brands we don't track that the same answers named, found by the same rules. Single answers naming each one.`
                : undefined
            }
          >
            {otherBrands.length === 0 ? (
              <Empty>No untracked brand was named.</Empty>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Brand</TableHead>
                    {otherModels.map((m) => (
                      <TableHead key={m} className="text-right">
                        {m}
                      </TableHead>
                    ))}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {otherBrands.map((brand) => (
                    <TableRow key={brand}>
                      <TableCell>{brand}</TableCell>
                      {otherModels.map((m) => {
                        const row = others.find((o) => o.run_date === otherDate && o.model === m && o.brand === brand);
                        const total = others.find((o) => o.run_date === otherDate && o.model === m)?.total_answers;
                        return (
                          <TableCell key={m} className="text-right tabular-nums">
                            {row ? `${row.answers_naming} of ${row.total_answers}` : `0 of ${total}`}
                          </TableCell>
                        );
                      })}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </Panel>

          <Panel title="Check the answers" note="The stored answers behind the numbers, from the latest measurement.">
            <form className="mb-4 flex flex-wrap items-center gap-2 text-sm">
              <select name="q" defaultValue={questionId} aria-label="Buyer question" className="h-9 rounded-md border bg-white px-2">
                {QUESTION_IDS.map((id) => (
                  <option key={id}>{id}</option>
                ))}
              </select>
              <Button type="submit" variant="outline">
                Show
              </Button>
              <span className="font-medium">{answers[0]?.question}</span>
            </form>
            <div className="space-y-2">
              {answers.map((a) => (
                <details key={`${a.model}${a.repeat}`} className="rounded-lg border p-3 text-sm">
                  <summary className="cursor-pointer">
                    {a.model}, answer {a.repeat}: {a.brands.length > 0 ? a.brands.join(", ") : "no tracked brand"}
                  </summary>
                  <p className="mt-3 whitespace-pre-wrap text-muted-foreground">{a.answer}</p>
                </details>
              ))}
            </div>
          </Panel>
        </div>
      )}
    </>
  );
}
