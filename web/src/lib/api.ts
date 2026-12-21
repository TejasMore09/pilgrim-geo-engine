// Typed access to the FastAPI backend. Field names match the response models in src/geo/api.py.

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

export type Question = {
  group_id: string;
  question: string;
  topic: string;
  mentions: number;
  videos: number;
  latest: string;
  score: number;
  medical: boolean;
  example_urls: string[];
};

export type QuestionDetail = Question & {
  kinds: Record<string, number>;
  by_week: { week: string; mentions: number }[];
  wordings: string[];
  urls: string[];
};

export type Opportunity = {
  group_id: string;
  question: string;
  topic: string;
  score: number;
  demand: number;
  relevance: number;
  ai_gap: number;
  suitable: boolean;
  reason: string;
  best_format: string;
  product_ids: string[];
  page_question: string | null;
  draft_id: number | null;
};

export type DraftSummary = {
  id: number;
  group_id: string;
  question: string;
  format: string;
  title: string;
  status: "ready" | "blocked";
  created_at: string;
  problems: string[];
};

export type Draft = DraftSummary & {
  body_md: string;
  model: string;
  json_ld: Record<string, unknown>;
  checks: { versions?: number; problems_by_version?: string[][] };
};

export type BrandShare = {
  run_date: string;
  model: string;
  grounded: boolean;
  brand: string;
  answers_mentioning: number;
  total_questions: number;
  raw_mentions: number;
  raw_answers: number;
  stability: number | null;
  low: number;
  high: number;
};

export type BuyerAnswer = {
  question_id: string;
  question: string;
  model: string;
  grounded: boolean;
  repeat: number;
  answer: string;
  brands: string[];
};

export type OtherBrand = {
  run_date: string;
  model: string;
  grounded: boolean;
  brand: string;
  answers_naming: number;
  total_answers: number;
  questions_naming: number;
};

export type CitedSite = { run_date: string; model: string; domain: string; answers_citing: number };

export type Run = {
  id: number;
  trigger: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  workflow_url: string | null;
  steps: {
    step: string;
    status: string;
    started_at: string;
    finished_at: string | null;
    counts: Record<string, number | string>;
    errors: string[];
  }[];
};

/** Returns null when the item doesn't exist. Other failures go to the error page, which offers a retry. */
export async function getOrNull<T>(path: string): Promise<T | null> {
  // The free API server can take up to a minute to wake up.
  const response = await fetch(`${API_URL}${path}`, { signal: AbortSignal.timeout(90_000) });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`The API answered ${response.status} for ${path}`);
  return response.json();
}

export async function get<T>(path: string): Promise<T> {
  const data = await getOrNull<T>(path);
  if (data === null) throw new Error(`Not found: ${path}`);
  return data;
}

const DAY = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" });
const TIME = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });

export const day = (value: string) => DAY.format(new Date(value));
export const time = (value: string) => TIME.format(new Date(value));

/** The newest measurement's rows, without the all-brands total. */
export function latestShare(rows: BrandShare[]) {
  const trend = rows.filter((r) => !r.grounded);
  const date = trend.at(-1)?.run_date;
  return { date, rows: trend.filter((r) => r.run_date === date && r.brand !== ALL) };
}

export const ALL = "ALL";
export const OWN_BRAND = "Pilgrim";
