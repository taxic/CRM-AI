"use client";

import { useEffect, useRef, useState } from "react";
import { nearestIndex, niceTicks } from "@/lib/chart";
import { formatDay, type DayKey } from "@/lib/time";

export interface TrendPoint {
  day: DayKey;
  value: number;
}

const HEIGHT = 220;
const PAD = { top: 16, right: 16, bottom: 28, left: 44 };
const time = (day: DayKey) => Date.parse(`${day}T00:00:00Z`);

/** One value over time. Move over it, touch it or use the arrow keys to read a point. */
export function TrendChart({ points, unit, label }: { points: TrendPoint[]; unit: string; label: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  const [active, setActive] = useState<number | null>(null);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(240, entry.contentRect.width)));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  if (points.length === 0) return null;
  const values = points.map((p) => p.value);
  const ticks = niceTicks(Math.min(...values), Math.max(...values));
  const [low, high] = [ticks[0], ticks[ticks.length - 1]];
  const [start, end] = [time(points[0].day), time(points[points.length - 1].day)];
  const inner = width - PAD.left - PAD.right;
  const x = (p: TrendPoint) => (end === start ? PAD.left + inner / 2 : PAD.left + ((time(p.day) - start) / (end - start)) * inner);
  const y = (v: number) => PAD.top + (1 - (v - low) / (high - low)) * (HEIGHT - PAD.top - PAD.bottom);
  const xs = points.map(x);
  const line = points.map((p, i) => `${i ? "L" : "M"}${xs[i].toFixed(1)} ${y(p.value).toFixed(1)}`).join(" ");
  const last = points.length - 1;
  const shown = active !== null && active <= last ? active : null;
  const sameYear = points[0].day.slice(0, 4) === points[last].day.slice(0, 4);
  const dayText = (d: DayKey) => formatDay(d, { day: "numeric", month: "short", ...(sameYear ? {} : { year: "2-digit" }) });
  const text = (v: number) => (unit === "%" ? `${v}%` : `${v} ${unit}`);

  return (
    <div ref={box} className="trend" data-testid="trend-chart">
      <svg
        width={width}
        height={HEIGHT}
        role="img"
        tabIndex={0}
        aria-label={`${label}: ${text(values[0])} on ${dayText(points[0].day)}, ${text(values[last])} on ${dayText(points[last].day)}`}
        onPointerMove={(e) => setActive(nearestIndex(xs, e.clientX - e.currentTarget.getBoundingClientRect().left))}
        onPointerDown={(e) => setActive(nearestIndex(xs, e.clientX - e.currentTarget.getBoundingClientRect().left))}
        onPointerLeave={(e) => e.pointerType === "mouse" && setActive(null)}
        onBlur={() => setActive(null)}
        onKeyDown={(e) => {
          if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
          e.preventDefault();
          const from = shown ?? (e.key === "ArrowLeft" ? last + 1 : -1);
          setActive(Math.min(last, Math.max(0, from + (e.key === "ArrowLeft" ? -1 : 1))));
        }}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line className="trend-grid" x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} />
            <text className="trend-tick" x={PAD.left - 8} y={y(t)} dy="0.32em" textAnchor="end">
              {t}
            </text>
          </g>
        ))}
        {end === start ? (
          <text className="trend-tick" x={xs[0]} y={HEIGHT - 8} textAnchor="middle">
            {dayText(points[0].day)}
          </text>
        ) : (
          <>
            <text className="trend-tick" x={PAD.left} y={HEIGHT - 8}>
              {dayText(points[0].day)}
            </text>
            <text className="trend-tick" x={width - PAD.right} y={HEIGHT - 8} textAnchor="end">
              {dayText(points[last].day)}
            </text>
          </>
        )}
        {shown !== null ? (
          <line className="trend-cross" x1={xs[shown]} x2={xs[shown]} y1={PAD.top} y2={HEIGHT - PAD.bottom} />
        ) : null}
        <path className="trend-line" d={line} />
        {points.map((p, i) =>
          // Dots on every point only while they stay readable; the last always.
          i === last || i === shown || points.length <= 20 ? (
            <circle key={p.day} className="trend-dot" cx={xs[i]} cy={y(p.value)} r={i === shown ? 6 : 4} />
          ) : null,
        )}
      </svg>
      {shown !== null ? (
        <div
          className="trend-tip"
          role="status"
          style={{ left: Math.min(Math.max(xs[shown], 60), width - 60), top: Math.max(0, y(points[shown].value) - 58) }}
        >
          <strong>{text(points[shown].value)}</strong>
          <span>{formatDay(points[shown].day, { day: "numeric", month: "short", year: "numeric" })}</span>
        </div>
      ) : null}
    </div>
  );
}
