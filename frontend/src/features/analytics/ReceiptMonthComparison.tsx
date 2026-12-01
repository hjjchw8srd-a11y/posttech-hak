import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { scopedQueryKey, type QueryScopeContext } from "../../shared/api/queries";
import type { components } from "../../shared/api/schema";
import { useApiClient } from "../../shared/lib/apiContext";
import { previousMonth } from "../../shared/lib/format";
import { SelectField } from "../../shared/ui/SelectField";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { fetchResourceTypes, type ResourceTypeSchema } from "../resources/resourcesApi";

type ElectricityExpectation = components["schemas"]["ElectricityExpectationDTO"];
type ReceiptExpectation = components["schemas"]["ReceiptExpectationDTO"];
const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 6 });
const reasons: Record<string, string> = {
  month_open: "Сравнение станет доступно после закрытия выбранного месяца.",
  features_unavailable: "Для выбранного месяца нет данных для расчёта ожидаемого расхода.",
  missing_history: "Для расчёта ожидаемого расхода нужна история закрытых месяцев.",
  equipment_exceeds_history: "Проверьте мощность и режим работы. Вклад оборудования превышает расход за один из месяцев истории.",
  equipment_exceeds_baseline: "Проверьте оборудование. Расчётное снижение превышает ожидаемый расход по аналогам.",
  missing_peer_passport: "Для подбора аналогов дополните паспорт отделения.",
  insufficient_peers: "Для оценки нужно не менее пяти похожих отделений с фактическим расходом по этому ресурсу.",
  visitors_missing: "Для оценки расхода воды укажите число посетителей за месяц квитанции.",
  zero_visitors: "Оценка расхода воды на посетителя доступна при положительной посещаемости.",
};

function quantity(value: string | number | null | undefined, unit: string) {
  return value == null ? "—" : `${number.format(Number(value))} ${unit}`;
}

export function ReceiptMonthComparison({ branchId, scope, month: fixedMonth, active = true, resource, canEditVisitors = false }: {
  branchId: string;
  scope: QueryScopeContext;
  month?: string;
  active?: boolean;
  resource?: ResourceTypeSchema;
  canEditVisitors?: boolean;
}) {
  const client = useApiClient();
  const [selectedMonth, setMonth] = useState(previousMonth);
  const month = fixedMonth ?? selectedMonth;
  const electricity = !resource || resource.analytic_kind === "electricity";
  const unit = resource?.unit_label ?? "кВт·ч";
  const query = useQuery<ReceiptExpectation | ElectricityExpectation>({
    queryKey: scopedQueryKey(scope, "receipt-expectation", { branchId, month, resourceId: resource?.id }),
    queryFn: ({ signal }) => electricity ? client.request<ElectricityExpectation>({
      method: "GET", path: `/branches/${branchId}/electricity-expectation`, query: { month }, signal,
    }) : client.request<ReceiptExpectation>({
      method: "GET", path: `/branches/${branchId}/receipt-expectation`,
      query: { month, resource_type_id: resource.id }, signal,
    }),
    enabled: active && /^\d{4}-(0[1-9]|1[0-2])$/.test(month),
  });
  const data = query.data;
  const electricityData = data && "equipment_kwh" in data ? data : undefined;
  const deviation = data && "unit" in data ? data.deviation_quantity : electricityData?.deviation_kwh;
  const delta = deviation == null ? null : Number(deviation);
  const expectedLabels: Record<string, string> = {
    model: data?.is_frozen ? "Зафиксированный прогноз модели" : "Прогноз модели",
    dataset_forecast: electricityData ? "Прогноз с учётом оборудования" : "Прогноз из датасета",
    peer_median: "Ориентир по аналогам",
  };
  const expectedLabel = expectedLabels[data?.source ?? ""] ?? "Ожидаемый расход за месяц";

  return (
    <section aria-label="Сравнение расхода за месяц">
      {!fixedMonth ? <label className="field-label">Месяц расчёта
        <input className="field-input" type="month" value={selectedMonth} onChange={(e) => setMonth(e.target.value)} />
      </label> : null}
      {active && query.isLoading ? <LoadingState title="Рассчитываем ожидаемый расход…" /> : null}
      {query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : null}
      {data ? <div className="surface-card">
        <h3 className="card-title">{resource?.name ?? "Электроэнергия"} за {data.month}</h3>
        {delta !== null ? <p role="status"><strong>
          {delta > 0 ? `Перерасход за месяц — ${quantity(delta, unit)}`
            : delta < 0 ? `Расход ниже ожидаемого на ${quantity(-delta, unit)}`
            : "Расход совпадает с ожидаемым."}
          {data.deviation_pct != null && delta !== 0 ? ` (${number.format(Math.abs(Number(data.deviation_pct)))}%)` : ""}
        </strong></p> : null}
        <dl>
          {data.dataset_forecast_quantity != null && (data.source !== "dataset_forecast" || electricityData) ? <>
            <dt>Прогноз из датасета</dt><dd>{quantity(data.dataset_forecast_quantity, unit)}</dd>
          </> : null}
          <dt>{expectedLabel}</dt>
          <dd>{quantity(data.quantity, unit)}</dd>
          <dt>Факт из квитанции</dt><dd>{quantity(data.actual_quantity, unit)}</dd>
          {electricityData ? <>
            <dt>Вклад изменений оборудования</dt><dd>{quantity(electricityData.equipment_kwh, unit)}</dd>
          </> : null}
        </dl>
        {data.quantity != null && data.actual_quantity == null ? <p className="meta-note">
          Укажите расход из квитанции, чтобы увидеть отклонение.
        </p> : null}
        {data.reason ? <p>{reasons[data.reason] ?? "Расчёт временно недоступен."}</p> : null}
        {canEditVisitors && (data.reason === "visitors_missing" || data.reason === "zero_visitors") ? (
          <Link to={`/readings?tab=visitors&branch_id=${branchId}&month=${month}`}>Внести посещаемость</Link>
        ) : null}
        {data.source === "peer_median" ? <p className="meta-note">
          Оценка по аналогам · Отделений: {data.peer_count} · Период данных: {data.peer_month}.
          {data.peer_month !== data.month ? " Сезонная оценка по тому же календарному месяцу." : ""}
          {data.peer_relaxed ? " Использована более широкая группа по параметрам паспорта." : ""}
        </p> : null}
        {data.source === "dataset_forecast" || data.source === "model" ? <p className="meta-note">
          {data.source === "dataset_forecast" ? "Основа расчёта — прогноз из датасета." : (
            data.is_frozen ? "Прогноз до раскрытия факта. Дата среза " : "Прогноз модели. Дата расчёта "
          )}
          {data.calculated_on}
        </p> : null}
        {electricityData && electricityData.equipment.length > 0 ? <ul>
          {electricityData.equipment.map((item) => <li key={item.id}>
            <Link to={`/branches/${branchId}?tab=equipment#equipment-${item.id}`}>{item.name}</Link> · {quantity(item.kwh, unit)}
          </li>)}
        </ul> : null}
      </div> : null}
    </section>
  );
}

export function OwnerReceiptComparison({ branchId, scope }: { branchId: string; scope: QueryScopeContext }) {
  const client = useApiClient();
  const [resourceId, setResourceId] = useState("");
  const resources = useQuery({
    queryKey: scopedQueryKey(scope, "resource-types", { all: true }),
    queryFn: ({ signal }) => fetchResourceTypes(client, signal),
  });
  if (resources.isPending) return <LoadingState title="Загружаем ресурсы…" />;
  if (resources.isError) return <ErrorState error={resources.error} onRetry={() => void resources.refetch()} />;
  const options = resources.data.items.filter((item) => item.active && item.analytic_kind !== "custom");
  const selected = options.find((item) => item.id === resourceId)
    ?? options.find((item) => item.analytic_kind === "electricity") ?? options[0];
  if (!selected) return <p>Нет доступных ресурсов для сравнения.</p>;
  return <>
    <div className="field-group">
      <label htmlFor="receipt-comparison-resource" className="field-label">Ресурс для сравнения</label>
      <SelectField id="receipt-comparison-resource" className="field-input" value={selected.id}
        onChange={(event) => setResourceId(event.target.value)}>
        {options.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </SelectField>
    </div>
    <ReceiptMonthComparison branchId={branchId} scope={scope} resource={selected} />
  </>;
}
