import type { MetricTier } from "../lib/metrics";

const TIER_STYLES: Record<MetricTier, { fg: string; bg: string }> = {
  red: { fg: "var(--tier-red)", bg: "var(--tier-red-soft)" },
  orange: { fg: "var(--tier-orange)", bg: "var(--tier-orange-soft)" },
  yellow: { fg: "var(--tier-yellow)", bg: "var(--tier-yellow-soft)" },
  green: { fg: "var(--tier-green)", bg: "var(--tier-green-soft)" },
  neutral: { fg: "var(--muted)", bg: "var(--surface-2)" },
};

export function MetricCard({
  label,
  value,
  sub,
  icon,
  tone = "neutral",
  badge,
  progress,
}: {
  label: string;
  value: string;
  sub?: string;
  icon?: React.ReactNode;
  tone?: MetricTier;
  badge?: string;
  /** 0 to 100 percentage for slim progress bar */
  progress?: number | null;
}) {
  const s = TIER_STYLES[tone];
  const barPct =
    typeof progress === "number" && Number.isFinite(progress)
      ? Math.max(0, Math.min(100, progress))
      : null;

  return (
    <article
      className="card h-full p-4 flex flex-col justify-between gap-4 transition-colors duration-150"
      style={{ backgroundColor: "var(--surface)", borderColor: "var(--border)" }}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-sm font-bold leading-snug" style={{ color: "var(--text)" }}>
          {label}
        </span>
        {badge ? (
          <span
            className="shrink-0 inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold whitespace-nowrap"
            style={{ color: s.fg, backgroundColor: s.bg }}
          >
            {badge}
          </span>
        ) : (
          icon
        )}
      </div>

      <div className="flex flex-col gap-2">
        <div
          className="text-2xl font-bold tracking-tight tabular-nums"
          style={{ color: "var(--text)" }}
        >
          {value}
        </div>

        {barPct !== null && (
          <div
            className="w-full h-1.5 rounded-full overflow-hidden"
            style={{ backgroundColor: "var(--surface-2)" }}
          >
            <div
              className="h-full rounded-full transition-[width] duration-300 ease-out"
              style={{
                width: `${barPct}%`,
                backgroundColor: s.fg,
              }}
            />
          </div>
        )}

        {sub && (
          <div className="text-xs font-medium tabular-nums" style={{ color: "var(--muted)" }}>
            {sub}
          </div>
        )}
      </div>
    </article>
  );
}
