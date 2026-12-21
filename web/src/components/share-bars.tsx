import { OWN_BRAND, type BrandShare } from "@/lib/api";

/** Shown wherever the bars are, so nobody reads a one-question change as news. */
export const RANGE_NOTE =
  "The thin line is the 95% range. With 20 questions, a move inside it is too few answers to call a change.";

/**
 * One model's share of voice. Pilgrim is coloured and the rest are grey: the question is always "where are we?".
 * Every bar carries its own label and number, so colour never has to be read alone. The thin line across each bar
 * is the 95% Wilson interval.
 */
export function ShareBars({ rows }: { rows: BrandShare[] }) {
  const sorted = [...rows].sort((a, b) => b.answers_mentioning - a.answers_mentioning || a.brand.localeCompare(b.brand));
  return (
    <ul className="space-y-1">
      {sorted.map((row) => {
        const own = row.brand === OWN_BRAND;
        return (
          <li
            key={row.brand}
            tabIndex={0}
            className="group relative grid grid-cols-[8.5rem_1fr_4rem] items-center gap-3 rounded py-1 text-sm outline-offset-2"
          >
            <span className={own ? "font-semibold" : ""}>{row.brand}</span>
            <span className="relative h-4 border-l border-[#d9d9d9]">
              <span
                className={`block h-full rounded-r ${own ? "bg-[#257de0]" : "bg-[#b4b2ac]"}`}
                style={{ width: `${(100 * row.answers_mentioning) / row.total_questions}%` }}
              />
              <span
                aria-hidden
                className="absolute top-1/2 h-2 -translate-y-1/2 border-x border-[#52514e] before:absolute before:inset-x-0 before:top-1/2 before:h-px before:bg-[#52514e]"
                style={{ left: `${100 * row.low}%`, width: `${100 * (row.high - row.low)}%` }}
              />
            </span>
            <span className="text-right tabular-nums">
              {row.answers_mentioning} of {row.total_questions}
            </span>
            <span
              role="tooltip"
              className="pointer-events-none absolute -top-8 left-36 z-10 hidden whitespace-nowrap rounded-md bg-foreground px-2.5 py-1.5 text-xs text-background group-hover:block group-focus-visible:block"
            >
              95% range {Math.round(row.low * 100)}% to {Math.round(row.high * 100)}%. Named in {row.raw_mentions} of{" "}
              {row.raw_answers} single answers
              {row.stability !== null && `, repeats agreed ${Math.round(row.stability * 100)}% of the time`}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
