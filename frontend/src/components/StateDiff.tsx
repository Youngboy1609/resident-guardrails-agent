import { redactSensitive } from "../lib/format";

export function StateDiff({
  before,
  after,
}: {
  before: Record<string, unknown> | null | undefined;
  after: Record<string, unknown> | null | undefined;
}) {
  const safeBefore = redactSensitive(before ?? {});
  const safeAfter = redactSensitive(after ?? {});
  const changed = JSON.stringify(safeBefore) !== JSON.stringify(safeAfter);

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
      <div>
        <div className="text-xs font-semibold mb-1.5" style={{ color: "var(--muted)" }}>
          Trước
        </div>
        <pre className="json-box font-mono-code">{JSON.stringify(safeBefore, null, 2)}</pre>
      </div>
      <div>
        <div className="flex items-center justify-between mb-1.5">
          <span className="text-xs font-semibold" style={{ color: "var(--muted)" }}>
            Sau
          </span>
          <span
            className="text-xs font-semibold"
            style={{ color: changed ? "var(--ok)" : "var(--muted)" }}
          >
            {changed ? "Đã thay đổi" : "Không đổi"}
          </span>
        </div>
        <pre
          className="json-box font-mono-code"
          style={changed ? { borderColor: "var(--ok)" } : undefined}
        >
          {JSON.stringify(safeAfter, null, 2)}
        </pre>
      </div>
    </div>
  );
}
