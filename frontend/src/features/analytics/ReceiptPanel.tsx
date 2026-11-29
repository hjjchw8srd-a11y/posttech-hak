import { SelectField } from "../../shared/ui/SelectField";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ChangeEvent, type FormEvent } from "react";

import { scopedQueryKey, type QueryScopeContext } from "../../shared/api/queries";
import type { components } from "../../shared/api/schema";
import { useApiClient } from "../../shared/lib/apiContext";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import type { ResourceTypeSchema } from "../resources/resourcesApi";
import { formatCurrencyValue } from "./analyticsApi";

type Receipt = components["schemas"]["ReceiptDTO"];
type ReceiptWrite = components["schemas"]["ReceiptWriteDTO"];
type Forecast = components["schemas"]["ReceiptForecastDTO"];
type Amounts = { quantity: string; cost: string };

const FORECAST_REASONS: Record<string, string> = {
  month_open: "Расчёт станет доступен после закрытия месяца квитанции.",
  receipt_quantity_required: "Укажите расход за месяц. Начисленная сумма сама по себе не даёт объём.",
  missing_history: "Для расчёта нужна история закрытых месяцев.",
  features_unavailable: "Для этого периода пока нет полного набора входных признаков модели.",
  prediction_unavailable: "Расчёт временно недоступен.",
};

function currentMonth() {
  const today = new Date();
  return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}`;
}

function ReceiptEditor({ branchId, month, scope, resource, saved, imported, onSaved }: {
  branchId: string;
  month: string;
  scope: QueryScopeContext;
  resource: ResourceTypeSchema;
  saved?: Receipt;
  imported?: Amounts;
  onSaved: () => void;
}) {
  const client = useApiClient();
  const cache = useQueryClient();
  const [quantity, setQuantity] = useState(imported?.quantity ?? saved?.quantity ?? "");
  const [cost, setCost] = useState(imported?.cost ?? saved?.cost_rub ?? "");
  const [stored, setStored] = useState(saved);
  const forecast = useMutation({
    mutationFn: () => client.request<Forecast>({
      method: "GET", path: `/branches/${branchId}/receipt-forecast`,
      query: { month, resource_type_id: resource.id },
    }),
  });
  const save = useMutation({
    mutationFn: (body: ReceiptWrite) => client.request<Receipt>({
      method: "PUT", path: `/branches/${branchId}/receipts/${resource.id}`,
      query: { month }, body,
    }),
    onSuccess: (receipt) => {
      setStored(receipt);
      setQuantity(receipt.quantity ?? "");
      setCost(receipt.cost_rub ?? "");
      forecast.reset();
      cache.setQueryData<Receipt[]>(
        scopedQueryKey(scope, "branch-receipts", { branchId, month }),
        (previous) => [...(previous ?? []).filter((value) => value.resource_type_id !== resource.id), receipt],
      );
      onSaved();
    },
  });

  const normalize = (value: string) => value.trim().replace(",", ".") || null;
  const normalized = { quantity: normalize(quantity), cost_rub: normalize(cost) };
  const pendingChanges = !stored || normalized.quantity !== stored.quantity || normalized.cost_rub !== stored.cost_rub;
  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    save.mutate({ ...normalized, expected_version: stored?.version });
  };

  return (
    <>
      <form onSubmit={onSubmit} className="form-grid">
        <label className="field-label">
          Расход за месяц, {resource.unit_label}
          <input className="field-input" inputMode="decimal" pattern="[0-9]+([.,][0-9]{1,6})?"
            value={quantity} onChange={(event) => setQuantity(event.target.value)} />
        </label>
        <label className="field-label">
          Начислено, ₽
          <input className="field-input" inputMode="decimal" pattern="[0-9]+([.,][0-9]{1,2})?"
            value={cost} onChange={(event) => setCost(event.target.value)} />
        </label>
        <div className="state-actions">
          <button className="primary-button" disabled={save.isPending || (!normalized.quantity && !normalized.cost_rub)}>
            Подтвердить данные квитанции
          </button>
          <button type="button" className="secondary-button" disabled={!stored || pendingChanges || forecast.isPending}
            onClick={() => forecast.mutate()}>
            Рассчитать прогноз на следующий месяц
          </button>
        </div>
      </form>
      {stored && !pendingChanges ? <p role="status" className="meta-note">Данные квитанции сохранены.</p> : null}
      {save.isError ? <ErrorState error={save.error} title="Не удалось сохранить квитанцию"
        onRetry={() => void cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "branch-receipts", { branchId, month }) })} /> : null}
      {forecast.isError ? <ErrorState error={forecast.error} onRetry={() => forecast.mutate()} /> : null}
      {forecast.isPending ? <p role="status">Рассчитываем прогноз…</p> : null}
      {forecast.data ? <div role="status">
        <strong>Прогноз на {forecast.data.month}</strong>
        {forecast.data.calculated_on ? <p className="meta-note">Дата расчёта {forecast.data.calculated_on}</p> : null}
        {forecast.data.reason ? (
          <p>{FORECAST_REASONS[forecast.data.reason] ?? FORECAST_REASONS.prediction_unavailable}
            {forecast.data.missing_months?.length ? ` Пропущенные месяцы: ${forecast.data.missing_months.join(", ")}.` : ""}
          </p>
        ) : <p>
          {new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(Number(forecast.data.quantity))} {resource.unit_label}
          {" · "}
          {forecast.data.cost_rub == null ? "Стоимость появится при наличии тарифа на весь месяц." : formatCurrencyValue(forecast.data.cost_rub)}
        </p>}
      </div> : null}
    </>
  );
}

export function ReceiptPanel({ branchId, scope, resources }: {
  branchId: string;
  scope: QueryScopeContext;
  resources: readonly ResourceTypeSchema[];
}) {
  const client = useApiClient();
  const [open, setOpen] = useState(false);
  const [month, setMonth] = useState(currentMonth);
  const [resourceId, setResourceId] = useState("");
  const [upload, setUpload] = useState<{ month: string; resource: string; amounts: Amounts; revision: number }>();
  const [uploadError, setUploadError] = useState<string>();
  const publishedResources = resources.filter((item) => item.active && item.analytic_kind !== "custom");
  const resource = publishedResources.find((item) => item.id === resourceId) ?? publishedResources[0];
  const receipts = useQuery({
    queryKey: scopedQueryKey(scope, "branch-receipts", { branchId, month }),
    queryFn: ({ signal }) => client.request<Receipt[]>({
      method: "GET", path: `/branches/${branchId}/receipts`, query: { month }, signal,
    }),
    enabled: open && /^\d{4}-(0[1-9]|1[0-2])$/.test(month),
  });
  const saved = receipts.data?.find((value) => value.resource_type_id === resource?.id);
  const matchingUpload = upload?.month === month && upload.resource === resource?.id ? upload : undefined;

  async function readCsv(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setUploadError(undefined);
    try {
      if (file.size > 8192) throw new Error("Слишком большой файл.");
      const [header, row, ...rest] = (await file.text()).trim().split(/\r?\n/);
      const columns = row?.split(";").map((value) => value.trim());
      if (header !== "month;resource;quantity;cost_rub" || !columns || columns.length !== 4 || rest.length) {
        throw new Error("Ожидается CSV с заголовком month;resource;quantity;cost_rub и одной строкой.");
      }
      const [fileMonth = "", code = "", quantity = "", cost = ""] = columns;
      const selected = publishedResources.find((item) => item.code === code);
      if (!selected || !/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(fileMonth) || fileMonth > currentMonth()
          || (!quantity && !cost) || (quantity && !/^[0-9]+([.,][0-9]{1,6})?$/.test(quantity))
          || (cost && !/^[0-9]+([.,][0-9]{1,2})?$/.test(cost))) {
        throw new Error("Проверьте месяц, код ресурса, объём и сумму.");
      }
      setMonth(fileMonth);
      setResourceId(selected.id);
      setUpload({ month: fileMonth, resource: selected.id, amounts: { quantity, cost }, revision: Date.now() });
    } catch (error) {
      setUploadError(error instanceof Error ? error.message : "Не удалось прочитать файл.");
    }
  }

  return (
    <details className="section-disclosure overview-supporting" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Квитанция за месяц</summary>
      <div className="disclosure-content">
        <div className="form-grid">
          <label className="field-label">
            Месяц квитанции
            <input className="field-input" type="month" max={currentMonth()} value={month}
              onChange={(event) => { setMonth(event.target.value); setUpload(undefined); }} />
          </label>
          <label className="field-label">
            Ресурс квитанции
            <SelectField className="field-input" value={resource?.id ?? ""}
              onChange={(event) => { setResourceId(event.target.value); setUpload(undefined); }}>
              {publishedResources.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </SelectField>
          </label>
          <label className="field-label">
            Загрузить CSV
            <input type="file" accept=".csv,text/csv" onChange={(event) => void readCsv(event)} />
          </label>
          <p className="meta-note">Заголовок CSV — <code>month;resource;quantity;cost_rub</code>. Укажите одну строку.</p>
        </div>
        {uploadError ? <p role="alert">{uploadError}</p> : null}
        {open && receipts.isFetching && !receipts.data ? <LoadingState title="Загружаем квитанцию" /> : null}
        {receipts.isError ? <ErrorState error={receipts.error} onRetry={() => void receipts.refetch()} /> : null}
        {open && receipts.isSuccess && resource ? <ReceiptEditor
          key={`${month}:${resource.id}:${saved?.version ?? 0}:${matchingUpload?.revision ?? ""}`}
          branchId={branchId} month={month} scope={scope} resource={resource}
          saved={saved} imported={matchingUpload?.amounts}
          onSaved={() => setUpload(undefined)}
        /> : null}
      </div>
    </details>
  );
}
