"use client";

import { useState } from "react";
import { day, OWN_BRAND, type BrandShare } from "@/lib/api";

const W = 640;
const H = 240;
const PAD = { top: 12, right: 130, bottom: 28, left: 36 };

/** Questions mentioning each brand, week by week, for one model. */
export function Trend({ rows }: { rows: BrandShare[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const dates = [...new Set(rows.map((r) => r.run_date))].sort();
  const brands = [...new Set(rows.map((r) => r.brand))].sort((a, b) => Number(a === OWN_BRAND) - Number(b === OWN_BRAND));
  const max = Math.max(...rows.map((r) => r.total_questions));
  const x = (i: number) => PAD.left + (i * (W - PAD.left - PAD.right)) / Math.max(dates.length - 1, 1);
  const y = (n: number) => PAD.top + (1 - n / max) * (H - PAD.top - PAD.bottom);
  const value = (brand: string, date: string) =>
    rows.find((r) => r.brand === brand && r.run_date === date)?.answers_mentioning;

  // End labels: keep them at least 15px apart so equal scores stay readable.
  const ends = brands
    .map((brand) => ({ brand, at: y(value(brand, dates[dates.length - 1]) ?? 0) }))
    .sort((a, b) => a.at - b.at);
  for (let i = 1; i < ends.length; i++) ends[i].at = Math.max(ends[i].at, ends[i - 1].at + 15);
  const overflow = Math.max(0, (ends.at(-1)?.at ?? 0) - (H - PAD.bottom));
  for (const end of ends) end.at -= overflow;

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="w-full"
        role="img"
        aria-label={`Questions mentioning each brand from ${day(dates[0])} to ${day(dates[dates.length - 1])}. The table below has the same numbers.`}
        onMouseLeave={() => setHover(null)}
      >
        {[0, max / 2, max].map((tick) => (
          <g key={tick}>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(tick)} y2={y(tick)} stroke="#ebe9e5" />
            <text x={PAD.left - 8} y={y(tick) + 4} textAnchor="end" fontSize="11" fill="#6b6b6b">
              {tick}
            </text>
          </g>
        ))}
        {dates.map((date, i) => (
          <text key={date} x={x(i)} y={H - 8} textAnchor="middle" fontSize="11" fill="#6b6b6b">
            {day(date).replace(/ \d{4}$/, "")}
          </text>
        ))}
        {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={H - PAD.bottom} stroke="#9c9c9c" />}
        {brands.map((brand) => {
          const own = brand === OWN_BRAND;
          const points = dates.flatMap((date, i) => {
            const n = value(brand, date);
            return n === undefined ? [] : [[x(i), y(n)] as const];
          });
          return (
            <g key={brand} stroke={own ? "#257de0" : "#b4b2ac"} fill={own ? "#257de0" : "#b4b2ac"}>
              <polyline points={points.map((p) => p.join(",")).join(" ")} fill="none" strokeWidth="2" />
              {points.map(([cx, cy]) => (
                <circle key={cx} cx={cx} cy={cy} r="4" stroke="#fff" strokeWidth="2" />
              ))}
            </g>
          );
        })}
        {ends.map(({ brand, at }) => (
          <text
            key={brand}
            x={W - PAD.right + 10}
            y={at + 4}
            fontSize="12"
            fontWeight={brand === OWN_BRAND ? 600 : 400}
            fill="#191919"
          >
            {brand}
          </text>
        ))}
        {dates.map((date, i) => (
          <rect
            key={date}
            x={x(i) - 24}
            y={0}
            width={48}
            height={H}
            fill="transparent"
            onMouseEnter={() => setHover(i)}
          />
        ))}
      </svg>
      {hover !== null && (
        <div className="pointer-events-none absolute left-12 top-2 rounded-md bg-foreground px-3 py-2 text-xs text-background">
          <p className="font-medium">{day(dates[hover])}</p>
          {[...brands]
            .sort((a, b) => (value(b, dates[hover]) ?? 0) - (value(a, dates[hover]) ?? 0))
            .map((brand) => (
              <p key={brand}>
                {brand}: {value(brand, dates[hover]) ?? "not measured"}
              </p>
            ))}
        </div>
      )}
    </div>
  );
}
