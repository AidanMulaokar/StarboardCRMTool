import type { CoverageRow } from "@/types";

type RateFields = Pick<CoverageRow, "rate_amount" | "rate_currency" | "rate_unit">;

/**
 * Render a coverage rate as a compact string, e.g. "USD 2,500 / 40HC".
 * Returns null when no concrete amount is on record.
 */
export function formatRate(row: RateFields): string | null {
  if (row.rate_amount == null) return null;
  const amount = row.rate_amount.toLocaleString(undefined, { maximumFractionDigits: 2 });
  const currency = row.rate_currency ? `${row.rate_currency} ` : "";
  const unit = row.rate_unit ? ` / ${row.rate_unit}` : "";
  return `${currency}${amount}${unit}`;
}

/** Render an ISO timestamp as a short local "MMM D, HH:MM" string, or "—". */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
