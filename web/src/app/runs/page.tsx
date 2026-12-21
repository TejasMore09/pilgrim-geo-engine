import type { Metadata } from "next";
import { Empty, PageTitle, Panel } from "@/components/page";
import { RunButton } from "@/components/run-button";
import { Badge } from "@/components/ui/badge";
import { API_URL, get, time, type Run } from "@/lib/api";

export const metadata: Metadata = { title: "Runs" };

const STATUS: Record<string, { label: string; variant: "secondary" | "outline" | "destructive" }> = {
  succeeded: { label: "Succeeded", variant: "secondary" },
  partial: { label: "Finished with problems", variant: "outline" },
  running: { label: "Running", variant: "outline" },
  failed: { label: "Failed", variant: "destructive" },
  skipped: { label: "Nothing to do", variant: "outline" },
};

const TRIGGER: Record<string, string> = {
  schedule: "Weekly schedule",
  manual: "Started on GitHub",
  api: "Started from the API",
  cli: "Started from the command line",
};

const words = (name: string) => name.replaceAll("_", " ");

export default async function Runs() {
  const runs = await get<Run[]>("/runs");
  return (
    <>
      <PageTitle title="Runs (for admins)">
        A technical log for whoever looks after the system. Brand managers don&apos;t need anything here: the
        latest result is on This week. The system runs by itself every Monday at about 9:17 in the morning, India
        time. Running it again is safe: finished work is skipped.
      </PageTitle>
      <div className="space-y-6">
        {runs.length === 0 && <Empty>No runs yet.</Empty>}
        <ol className="space-y-3">
          {runs.map((run) => (
            <li key={run.id} className="rounded-xl border bg-white p-5">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <h2 className="font-medium">Run {run.id}</h2>
                <Badge variant={STATUS[run.status].variant}>{STATUS[run.status].label}</Badge>
                <span className="text-sm text-muted-foreground">
                  {TRIGGER[run.trigger]}, {time(run.started_at)}
                </span>
                {run.workflow_url && (
                  <a href={run.workflow_url} target="_blank" rel="noreferrer" className="text-sm text-[#1b64be] hover:underline">
                    GitHub log
                  </a>
                )}
              </div>
              <ul className="mt-3 divide-y text-sm">
                {run.steps.map((step) => (
                  <li key={step.step} className="py-2">
                    <div className="flex flex-wrap items-center gap-x-3">
                      <span className="w-32 capitalize">{words(step.step)}</span>
                      <span className="text-muted-foreground">{STATUS[step.status].label}</span>
                      <span className="text-muted-foreground">
                        {Object.entries(step.counts)
                          .filter(([key, n]) => key !== "measurement_id" && n !== 0)
                          .map(([key, n]) => `${words(key)}: ${n}`)
                          .join(", ")}
                      </span>
                    </div>
                    {step.errors.length > 0 && (
                      <details className="mt-1 text-muted-foreground">
                        <summary className="cursor-pointer">
                          {step.errors.length} {step.errors.length === 1 ? "problem" : "problems"}
                        </summary>
                        <ul className="mt-1 list-disc pl-5">
                          {step.errors.map((e) => (
                            <li key={e} className="break-words">
                              {e}
                            </li>
                          ))}
                        </ul>
                      </details>
                    )}
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ol>
        <Panel
          title="Start a run now (admins only)"
          note={
            <>
              Needs the admin token. The same action is <code>POST /runs</code> in the{" "}
              <a href={`${API_URL}/docs`} target="_blank" rel="noreferrer" className="text-[#1b64be] hover:underline">
                API
              </a>
              .
            </>
          }
        >
          <RunButton />
        </Panel>
      </div>
    </>
  );
}
