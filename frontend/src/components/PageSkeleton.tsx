/**
 * Placeholder shown by each section's loading.tsx while the server renders
 * the page, so navigation responds straight away.
 */
export function PageSkeleton({
  title,
  variant = "list",
}: {
  title?: string;
  variant?: "list" | "grid" | "detail" | "calendar";
}) {
  return (
    <div className="skeleton-page" aria-busy="true" aria-live="polite">
      <div className="page-head">
        <div>
          {title ? <h1>{title}</h1> : <div className="sk sk-title" />}
          <div className="sk sk-line" style={{ width: 220 }} />
        </div>
      </div>
      <span className="visually-hidden">Loading…</span>
      {variant === "grid" ? (
        <>
          <div className="card">
            <div className="sk sk-line" />
            <div className="sk sk-line" style={{ width: "70%" }} />
          </div>
          <div className="grid">
            {[0, 1].map((i) => (
              <div className="card" key={i}>
                <SkRows n={4} />
              </div>
            ))}
          </div>
        </>
      ) : variant === "calendar" ? (
        <div className="sk sk-block" style={{ height: 480 }} />
      ) : variant === "detail" ? (
        <div className="card">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} style={{ marginBottom: 16 }}>
              <div className="sk sk-line" style={{ width: 90 }} />
              <div className="sk sk-input" />
            </div>
          ))}
        </div>
      ) : (
        <div className="card">
          <SkRows n={6} />
        </div>
      )}
    </div>
  );
}

function SkRows({ n }: { n: number }) {
  return (
    <>
      {Array.from({ length: n }, (_, i) => (
        <div className="sk-row" key={i}>
          <div className="sk sk-dot" />
          <div style={{ flex: 1 }}>
            <div className="sk sk-line" style={{ width: `${60 + ((i * 17) % 35)}%` }} />
            <div className="sk sk-line sk-thin" style={{ width: `${30 + ((i * 11) % 25)}%` }} />
          </div>
        </div>
      ))}
    </>
  );
}
