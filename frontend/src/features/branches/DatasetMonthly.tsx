import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { components } from "../../shared/api/schema";
import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { useAuth } from "../auth/authContext";

const LABELS: Record<string, string> = {
  heat: "Тепло", electricity: "Электричество", water: "Вода", gas: "Газ", personnel: "Затраты на персонал",
};
const UNITS: Record<string, string> = { gcal: "Гкал", kwh: "кВт·ч", m3: "м³", RUB: "₽" };
const numeric = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 3 });
const money = new Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB" });

export function DatasetMonthly({ branchId }: { branchId: string }) {
  const [month, setMonth] = useState("2025-12");
  const client = useApiClient();
  const { user } = useAuth();
  const scope = { userId: user?.id ?? "anonymous", scopeRevision: user?.version ?? 0 };
  const data = useQuery({
    queryKey: scopedQueryKey(scope, "branch-dataset", { branchId, month }),
    queryFn: ({ signal }) => client.request<components["schemas"]["DatasetBranchDTO"] | null>({
      method: "GET", path: `/branches/${branchId}/dataset`, query: { month }, signal,
    }),
  });
  if (data.isLoading) return <LoadingState title="Загружаем данные ОПС" />;
  if (data.isError) return <ErrorState error={data.error} onRetry={() => void data.refetch()} />;
  if (!data.data) return null;
  return (
    <section className="surface-card">
      <h2 className="card-title">{data.data.branch_code} · Датасет {data.data.dataset_version}</h2>
      <label className="field-label">
        Месяц
        <select value={month} onChange={(event) => setMonth(event.target.value)}>
          {data.data.months.slice().reverse().map((value) => <option key={value}>{value}</option>)}
        </select>
      </label>
      <div className="table-scroll">
        <table className="data-table">
          <thead><tr><th>Ресурс</th><th>Факт</th><th>Начислено</th><th>Сохранённый прогноз</th></tr></thead>
          <tbody>
            {data.data.items.map((item) => {
              const unit = UNITS[item.unit] ?? item.unit;
              return (
                <tr key={item.resource}>
                  <th scope="row">{LABELS[item.resource] ?? item.resource}</th>
                  <td>{item.actual === null ? "Нет данных" : `${numeric.format(Number(item.actual))} ${unit}`}</td>
                  <td>{item.cost_rub === null ? "Нет данных" : money.format(Number(item.cost_rub))}</td>
                  <td>{item.forecast === null ? "Нет прогноза" : `${numeric.format(Number(item.forecast))} ${unit}`}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
