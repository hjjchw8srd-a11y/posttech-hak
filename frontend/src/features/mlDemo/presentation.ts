import { useSearchParams } from "react-router";

import type { paths } from "../../shared/api/schema";
import { PAGE_SIZE, type Resource, type SourceAnalyticsFilters } from "./mlDemoApi";

type SourceExportQuery = NonNullable<paths["/analytics/source-resource/export"]["get"]["parameters"]["query"]>;

export const RESOURCES: Record<Resource, string> = {
  heat: "Тепло",
  electricity: "Электричество",
  water: "Вода",
  gas: "Газ",
};

export const heatTaskStatuses: Record<string, string> = {
  planned: "Назначена", in_progress: "В работе", completed: "Проверка завершена", cancelled: "Отменена",
};

export function sourceReportLink(
  filters: SourceAnalyticsFilters, format: "csv" | "xlsx",
  dataset: SourceExportQuery["dataset"] = "consumption",
) {
  const query = new URLSearchParams({ format, dataset });
  for (const [key, value] of Object.entries(filters)) {
    if (value !== null && value !== undefined && value !== "") query.set(key, String(value));
  }
  return `/api/v1/analytics/source-resource/export?${query}`;
}

const quantityFormat = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 5 });
const moneyFormat = new Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB" });

export function mlQuantity(value: string | null, unit?: string): string {
  if (value === null) return "—";
  const rendered = quantityFormat.format(Number(value));
  return unit ? `${rendered} ${unit}` : rendered;
}

export function mlMoney(value: string | null): string {
  return value === null ? "—" : moneyFormat.format(Number(value));
}

export function mlBranchLink(branchId: string, month?: string, resource?: Resource, readings = false) {
  const query = new URLSearchParams();
  if (month) query.set("month", month);
  if (resource) query.set("resource", resource);
  if (readings) query.set("view", "readings");
  return `/branches/${encodeURIComponent(branchId)}${query.size ? `?${query}` : ""}`;
}

export function useMlParams(months: string[]) {
  const [params, setParams] = useSearchParams();
  const rawMonth = params.get("month");
  const month = rawMonth && months.includes(rawMonth) ? rawMonth : (months[0] ?? "");
  const resource = (Object.keys(RESOURCES) as Resource[]).find(
    (key) => key === params.get("resource"),
  ) ?? "heat";
  const page = Number(params.get("page") ?? 1);
  const offset = Number.isSafeInteger(page) && page > 0 && page < 1_000_000
    ? (page - 1) * PAGE_SIZE : 0;
  function update(changes: Record<string, string>) {
    setParams((previous) => {
      const next = new URLSearchParams(previous);
      next.delete("page");
      for (const [key, value] of Object.entries(changes)) {
        if (value) next.set(key, value);
        else next.delete(key);
      }
      return next;
    });
  }
  return { params, month, resource, offset, update };
}

export function monthBounds(month: string) {
  if (!month) return {};
  const from = `${month}-01`;
  const end = new Date(`${from}T00:00:00Z`);
  end.setUTCMonth(end.getUTCMonth() + 1);
  return { from, to: end.toISOString().slice(0, 10) };
}
