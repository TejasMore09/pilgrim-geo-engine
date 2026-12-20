import { OWN_BRAND, type BrandShare } from "@/lib/api";

/**
 * One model's share of voice. Pilgrim is coloured and the rest are grey: the question is always "where are we?".
 * Every bar carries its own label and number, so colour never has to be read alone.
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
            <span className="h-4 border-l border-[#d9d9d9]">
              <span
                className={`block h-full rounded-r ${own ? "bg-[#257de0]" : "bg-[#b4b2ac]"}`}
                style={{ width: `${(100 * row.answers_mentioning) / row.total_questions}%` }}
              />
            </span>
            <span className="text-right tabular-nums">
              {row.answers_mentioning} of {row.total_questions}
            </span>
            <span
              role="tooltip"
              className="pointer-events-none absolute -top-8 left-36 z-10 hidden whitespace-nowrap rounded-md bg-foreground px-2.5 py-1.5 text-xs text-background group-hover:block group-focus-visible:block"
            >
              Named in {row.raw_mentions} of {row.raw_answers} single answers
              {row.stability !== null && `, repeats agreed ${Math.round(row.stability * 100)}% of the time`}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
