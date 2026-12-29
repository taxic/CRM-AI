import Link from "next/link";
import { notFound } from "next/navigation";
import { BackLink } from "@/components/BackLink";
import { TrendChart } from "@/components/TrendChart";
import {
  changeText,
  getMeasurements,
  getMetrics,
  getUnits,
  metricNumber,
  metricUnit,
  pastDay,
  RANGES,
  rangeFor,
  rangeStart,
  withUnit,
} from "@/lib/fitness";
import { dayKey, formatDay } from "@/lib/time";
import { viewerTimeZone } from "@/lib/timezone";
import { deleteMeasurement, setMetricHidden } from "../../actions";

export const dynamic = "force-dynamic";

export default async function MetricPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ range?: string; error?: string }>;
}) {
  const { id } = await params;
  const query = await searchParams;
  const range = rangeFor(query.range);
  const today = dayKey(new Date(), await viewerTimeZone());
  const [units, metricsRes, rowsRes] = await Promise.all([
    getUnits(),
    getMetrics(),
    getMeasurements(id, rangeStart(range, today)),
  ]);
  if (!metricsRes.ok) return <p className="error card">{metricsRes.error}</p>;
  const metric = metricsRes.data.find((m) => m.id === id);
  if (!metric) notFound();
  if (!rowsRes.ok) return <p className="error card">{rowsRes.error}</p>;

  const unit = metricUnit(metric, units);
  const points = rowsRes.data.map((r) => ({ id: r.id, day: r.measured_on, value: metricNumber(metric, r.value, units) }));

  return (
    <>
      <div className="page-head">
        <div>
          <BackLink href="/fitness" />
          <h1>{metric.name}</h1>
          <p className="muted">
            {metric.latest
              ? `${withUnit(metricNumber(metric, metric.latest.value, units), unit)}, measured ${pastDay(metric.latest.measured_on, today)}. ${changeText(metric, units) ?? ""}`
              : "Nothing measured yet."}
          </p>
        </div>
      </div>
      {query.error ? <p className="error card">{query.error}</p> : null}

      <div className="tabs" aria-label="Period">
        {RANGES.map((r) => (
          <Link
            key={r.key}
            href={`/fitness/metrics/${id}?range=${r.key}`}
            className={r === range ? "tab active" : "tab"}
            aria-current={r === range ? "page" : undefined}
          >
            {r.label}
          </Link>
        ))}
      </div>

      <section className="card" aria-label="Chart">
        {points.length ? (
          <TrendChart points={points} unit={unit} label={metric.name} />
        ) : (
          <p className="muted">No measurements in this period.</p>
        )}
      </section>

      {points.length ? (
        <section className="card" aria-label="Values">
          <h2>Values</h2>
          <table>
            <thead>
              <tr>
                <th>Date</th>
                <th>
                  {metric.name} ({unit})
                </th>
                <th>
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {[...points].reverse().map((p) => (
                <tr key={p.id} data-testid="measurement">
                  <td>{formatDay(p.day, { day: "numeric", month: "short", year: "numeric" })}</td>
                  <td>{p.value}</td>
                  <td className="cell-action">
                    <form action={deleteMeasurement}>
                      <input type="hidden" name="id" value={p.id} />
                      <input type="hidden" name="metric_id" value={id} />
                      <button className="button small danger" aria-label={`Delete the value for ${p.day}`}>
                        Delete
                      </button>
                    </form>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">To correct a value, log it again with the same date.</p>
        </section>
      ) : null}

      <form action={setMetricHidden}>
        <input type="hidden" name="id" value={id} />
        <input type="hidden" name="hidden" value={metric.archived ? "no" : "yes"} />
        <button className="button small">{metric.archived ? "Show this metric again" : "Hide this metric"}</button>
        <span className="muted small"> {metric.archived ? "" : "Its values are kept."}</span>
      </form>
    </>
  );
}
