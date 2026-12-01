import { SelectField } from "../../shared/ui/SelectField";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";

import { scopedQueryKey, type QueryScopeContext } from "../../shared/api/queries";
import type { components } from "../../shared/api/schema";
import { ApiClientError } from "../../shared/api/client";
import { useApiClient } from "../../shared/lib/apiContext";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import type { ResourceTypeSchema } from "../resources/resourcesApi";
import { currentMonth, previousMonth } from "../../shared/lib/format";
import { ReceiptMonthComparison } from "./ReceiptMonthComparison";
import { formatCurrencyValue } from "./analyticsApi";
import csvExample from "../../../../output/pdf/receipt-v1-900304-2025-12.csv?url";
import excelExample from "../../../../output/pdf/receipt-v1-900304-2025-12.xlsx?url";
import pdfExample from "../../../../output/pdf/receipt-v1-900304-2025-12.pdf?url";
import pngExample from "../../../../output/pdf/receipt-v1-900304-2025-12.png?url";

type Receipt = components["schemas"]["ReceiptDTO"];
type ReceiptWrite = components["schemas"]["ReceiptWriteDTO"];
type Forecast = components["schemas"]["ReceiptForecastDTO"];
type Amounts = { quantity: string; cost: string };
type Preview = components["schemas"]["ReceiptPreviewDTO"];
type InputMode = "manual" | "table" | "document";

export interface ReceiptUploadRequest {
  month?: string;
}

const FIELD_LABELS: Record<string, string> = {
  form: "Форма", document_number: "Номер документа", issued_on: "Дата выпуска", supplier: "Поставщик",
  address: "Адрес ОПС", postal_code: "Индекс ОПС", month: "Расчётный месяц",
  resource_name: "Ресурс по документу", resource: "Код ресурса", unit: "Единица измерения",
  quantity: "Расход за месяц", tariff: "Тариф за единицу", fixed_fee: "Фиксированная плата",
  cost_rub: "Начислено за месяц",
};

const FORECAST_REASONS: Record<string, string> = {
  month_open: "Расчёт станет доступен после закрытия месяца квитанции.",
  receipt_quantity_required: "Укажите расход за месяц. Начисленная сумма сама по себе не даёт объём.",
  missing_history: "Для расчёта нужна история закрытых месяцев.",
  features_unavailable: "Для этого периода пока нет полного набора входных признаков модели.",
  equipment_exceeds_history: "Проверьте мощность и режим работы оборудования. Вклад превышает фактический расход.",
  prediction_unavailable: "Расчёт временно недоступен.",
};

function ReceiptEditor({ branchId, month, scope, resource, saved, imported, needsAmounts, onEdit, onReload, onSaved }: {
  branchId: string;
  month: string;
  scope: QueryScopeContext;
  resource: ResourceTypeSchema;
  saved?: Receipt;
  imported?: Amounts;
  needsAmounts: boolean;
  onEdit?: (amounts: Amounts) => void;
  onReload: () => Promise<Receipt | undefined>;
  onSaved: () => void;
}) {
  const client = useApiClient();
  const cache = useQueryClient();
  const [quantity, setQuantity] = useState(imported?.quantity ?? saved?.quantity ?? "");
  const [cost, setCost] = useState(imported?.cost ?? saved?.cost_rub ?? "");
  const [stored, setStored] = useState(saved);
  const [reloading, setReloading] = useState(false);
  const [reloadError, setReloadError] = useState(false);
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
      void cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "receipt-expectation", { branchId, month }) });
      onSaved();
    },
  });

  const normalize = (value: string) => value.trim().replace(",", ".") || null;
  const normalized = { quantity: normalize(quantity), cost_rub: normalize(cost) };
  const stale = save.error instanceof ApiClientError && save.error.status === 412;
  const pendingChanges = !stored || normalized.quantity !== stored.quantity || normalized.cost_rub !== stored.cost_rub;
  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!stale) save.mutate({ ...normalized, expected_version: stored?.version });
  };
  async function reloadVersion() {
    setReloading(true);
    setReloadError(false);
    try {
      setStored(await onReload());
      save.reset();
    } catch {
      setReloadError(true);
    } finally {
      setReloading(false);
    }
  }

  return (
    <>
      {stored && (imported || pendingChanges) ? <p className="meta-note">
        Ранее сохранено: {stored.quantity ?? "—"} {resource.unit_label} · {stored.cost_rub ?? "—"} ₽
      </p> : null}
      <form onSubmit={onSubmit} className="form-grid">
        <label className="field-group">
          Расход за месяц, {resource.unit_label}
          <input className="field-input" inputMode="decimal" pattern="[0-9]+([.,][0-9]{1,6})?"
            required={needsAmounts} value={quantity} onChange={(event) => {
              setQuantity(event.target.value);
              onEdit?.({ quantity: event.target.value, cost });
            }} />
        </label>
        <label className="field-group">
          Начислено, ₽
          <input className="field-input" inputMode="decimal" pattern="[0-9]+([.,][0-9]{1,2})?"
            required={needsAmounts} value={cost} onChange={(event) => {
              setCost(event.target.value);
              onEdit?.({ quantity, cost: event.target.value });
            }} />
        </label>
        <div className="state-actions">
          <button className="action-button" disabled={save.isPending || stale || (!normalized.quantity && !normalized.cost_rub)}>
            Подтвердить данные квитанции
          </button>
        </div>
      </form>
      {stored && !pendingChanges ? <p role="status" className="meta-note">Данные квитанции сохранены.</p> : null}
      {stale ? <div role="alert">
        <p>Квитанция изменилась. Загрузите сохранённую версию и повторно сверьте свой ввод.</p>
        <button type="button" className="secondary-button" disabled={reloading} onClick={() => void reloadVersion()}>
          Обновить сохранённые значения
        </button>
        {reloadError ? <p>Не удалось обновить значения. Повторите попытку.</p> : null}
      </div> : save.isError ? <ErrorState error={save.error} title="Не удалось сохранить квитанцию" /> : null}
      <ReceiptMonthComparison branchId={branchId} scope={scope} month={month} resource={resource} canEditVisitors />
      <details>
        <summary>Прогноз на следующий месяц</summary>
        <button type="button" className="secondary-button" disabled={!stored || pendingChanges || forecast.isPending}
          onClick={() => forecast.mutate()}>
          Рассчитать прогноз на следующий месяц
        </button>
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
      </details>
    </>
  );
}

export function ReceiptPanel({ branchId, scope, resources, initialMonth, uploadRequest }: {
  branchId: string;
  scope: QueryScopeContext;
  resources: readonly ResourceTypeSchema[];
  initialMonth?: string;
  uploadRequest?: ReceiptUploadRequest;
}) {
  const client = useApiClient();
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<InputMode>("manual");
  const [selectedMonth, setMonth] = useState<string>();
  const month = selectedMonth ?? initialMonth ?? previousMonth();
  const [resourceId, setResourceId] = useState<string>();
  const [upload, setUpload] = useState<{ amounts: Amounts; revision: number; preview?: Preview }>();
  const [unverified, setUnverified] = useState<Preview>();
  const [verifiedIndex, setVerifiedIndex] = useState("");
  const [loading, setLoading] = useState(false);
  const [uploadError, setUploadError] = useState<string>();
  const request = useRef<AbortController>(null);
  const revision = useRef(0);
  const documentInput = useRef<HTMLInputElement>(null);
  const focusedUpload = useRef<ReceiptUploadRequest | undefined>(undefined);
  const publishedResources = resources.filter((item) => item.active && item.analytic_kind !== "custom");
  const fileAvailable = publishedResources.length > 0;

  const cancelUpload = useCallback(() => {
    request.current?.abort();
    setLoading(false);
    setUpload(undefined);
    setUnverified(undefined);
    setVerifiedIndex("");
    setUploadError(undefined);
  }, []);

  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (!uploadRequest) return;
    if (uploadRequest.month !== undefined) {
      cancelUpload();
      setMonth(uploadRequest.month);
    }
    setMode("document");
    setOpen(true);
  }, [uploadRequest, cancelUpload]);
  useEffect(() => {
    if (uploadRequest && uploadRequest !== focusedUpload.current && mode === "document" && open &&
        fileAvailable && documentInput.current) {
      focusedUpload.current = uploadRequest;
      documentInput.current.focus();
    }
  }, [uploadRequest, mode, open, fileAvailable]);
  const resource = resourceId === undefined
    ? publishedResources[0]
    : publishedResources.find((item) => item.id === resourceId);
  const receipts = useQuery({
    queryKey: scopedQueryKey(scope, "branch-receipts", { branchId, month }),
    queryFn: ({ signal }) => client.request<Receipt[]>({
      method: "GET", path: `/branches/${branchId}/receipts`, query: { month }, signal,
    }),
    enabled: open && /^\d{4}-(0[1-9]|1[0-2])$/.test(month),
  });
  const saved = receipts.data?.find((value) => value.resource_type_id === resource?.id);

  function applyPreview(preview: Preview) {
    const { fields } = preview;
    setMonth(fields.month?.value ?? "");
    setResourceId(preview.resource_type_id ?? "");
    setUpload({
      preview, revision: ++revision.current,
      amounts: { quantity: fields.quantity?.value ?? "", cost: fields.cost_rub?.value ?? "" },
    });
    setUnverified(undefined);
  }

  async function readUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    cancelUpload();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    try {
      if (!file.name.toLowerCase().endsWith(".csv")) {
        if (file.size > 5 * 1024 * 1024) throw new Error("Размер файла превышает 5 МБ.");
        const data = new FormData();
        data.set("file", file);
        const preview = await client.request<Preview>({
          method: "POST", path: `/branches/${branchId}/receipts/preview`, body: data, signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        if (preview.fields.postal_code?.value) applyPreview(preview);
        else setUnverified(preview);
        return;
      }
      if (file.size > 8192) throw new Error("Размер CSV превышает 8 КБ.");
      const [header, row, ...rest] = (await file.text()).trim().split(/\r?\n/);
      if (controller.signal.aborted) return;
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
      setUpload({ amounts: { quantity, cost }, revision: ++revision.current });
    } catch (error) {
      if (!controller.signal.aborted) {
        setUploadError(error instanceof Error ? error.message : "Не удалось прочитать файл.");
      }
    } finally {
      if (request.current === controller) setLoading(false);
    }
  }

  const visiblePreview = upload?.preview ?? unverified;
  return (
    <details className="section-disclosure overview-supporting" open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Квитанция за месяц</summary>
      <div className="disclosure-content">
        <div className="state-actions" role="group" aria-label="Способ ввода квитанции">
          {([
            ["manual", "Ввести вручную"], ["table", "Загрузить таблицу"], ["document", "Загрузить квитанцию"],
          ] as const).map(([value, label]) => (
            <button type="button" key={value} aria-pressed={mode === value}
              className={mode === value ? "action-button" : "secondary-button"}
              onClick={() => { if (mode !== value) { cancelUpload(); setMode(value); } }}>
              {label}
            </button>
          ))}
        </div>
        {mode === "table" ? <>
          <label className="field-group">
            <span className="field-label">Файл таблицы (Excel или CSV)</span>
            <input className="field-input receipt-file-input" type="file" accept=".xlsx,.csv" disabled={!publishedResources.length}
              onChange={(event) => void readUpload(event)} />
          </label>
          <div className="state-actions">
            <a className="secondary-button" href={excelExample} download="квитанция.xlsx">Образец Excel</a>
            <a className="secondary-button" href={csvExample} download="квитанция.csv">Образец CSV</a>
          </div>
        </> : null}
        {mode === "document" ? <>
          <label className="field-group">
            <span className="field-label">Файл квитанции (PDF, PNG или JPEG)</span>
            <input ref={documentInput} className="field-input receipt-file-input" type="file"
              accept=".pdf,.png,.jpg,.jpeg" disabled={!publishedResources.length}
              onChange={(event) => void readUpload(event)} />
          </label>
          <div className="state-actions">
            <a className="secondary-button" href={pdfExample} download="квитанция-OPS-R1.pdf">Образец PDF</a>
            <a className="secondary-button" href={pngExample} download="квитанция-OPS-R1.png">Образец PNG</a>
          </div>
        </> : null}
        {loading ? <p role="status">Читаем файл…</p> : null}
        {uploadError ? <p role="alert">{uploadError}</p> : null}
        {upload || unverified || loading ? <div className="state-actions">
          <button type="button" className="secondary-button" onClick={cancelUpload}>Отменить импорт</button>
        </div> : null}
        <div className={visiblePreview?.image_base64 ? "grid gap-5 lg:grid-cols-2" : undefined}>
          {visiblePreview?.image_base64 ? <img className="w-full max-w-lg rounded-lg border border-slate-200"
            src={`data:image/jpeg;base64,${visiblePreview.image_base64}`} alt="Оригинал квитанции для сверки" /> : null}
          <div>
            {visiblePreview && !unverified ? <p className="meta-note">Сверьте поля с файлом перед подтверждением.</p> : null}
            {visiblePreview ? <details open={Boolean(unverified)}>
              <summary>{visiblePreview.method === "xlsx" ? "Данные из Excel" : "Реквизиты квитанции"}</summary>
              <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[auto_1fr]">
                {Object.entries(visiblePreview.fields).map(([key, field]) => (
                  <div key={key} className="contents">
                    <dt>{FIELD_LABELS[key] ?? key}</dt>
                    <dd>{field.value ?? "—"}</dd>
                  </div>
                ))}
              </dl>
            </details> : null}
            {visiblePreview ? Object.entries(visiblePreview.fields)
              .filter(([, field]) => field.status !== "ok" && field.message)
              .map(([key, field]) => <p key={key} className="meta-note">
                <strong>{FIELD_LABELS[key] ?? key}.</strong> {field.message}
              </p>) : null}
            {unverified ? <div className="form-grid">
              <label className="field-group">
                <span className="field-label">Индекс ОПС из квитанции</span>
                <input className="field-input" inputMode="numeric" maxLength={6} value={verifiedIndex}
                  onChange={(event) => setVerifiedIndex(event.target.value)} />
              </label>
              <button type="button" className="secondary-button" disabled={verifiedIndex.trim() !== unverified.branch_postal_code}
                onClick={() => applyPreview(unverified)}>Подтвердить индекс и заполнить форму</button>
            </div> : null}
            <fieldset className="receipt-fields" disabled={loading || Boolean(unverified)}>
              <div className="form-grid">
                <label className="field-group">
                  <span className="field-label">Месяц квитанции</span>
                  <input className="field-input" type="month" max={currentMonth()} value={month}
                    onChange={(event) => setMonth(event.target.value)} />
                </label>
                <label className="field-group">
                  <span className="field-label">Ресурс квитанции</span>
                  <SelectField id="receipt-resource" className="field-input" value={resource?.id ?? ""}
                    onChange={(event) => setResourceId(event.target.value)}>
                    {!resource ? <option value="">Выберите ресурс</option> : null}
                    {publishedResources.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                  </SelectField>
                </label>
              </div>
              {open && receipts.isFetching && !receipts.data ? <LoadingState title="Загружаем квитанцию" /> : null}
              {receipts.isError ? <ErrorState error={receipts.error} onRetry={() => void receipts.refetch()} /> : null}
              {open && month && receipts.isSuccess && resource ? <ReceiptEditor
                key={`${month}:${resource.id}:${upload?.revision ?? ""}`}
                branchId={branchId} month={month} scope={scope} resource={resource}
                saved={saved} imported={upload?.amounts} needsAmounts={Boolean(upload?.preview)}
                onEdit={upload ? (amounts) => setUpload({ ...upload, amounts }) : undefined}
                onReload={async () => {
                  const result = await receipts.refetch({ throwOnError: true });
                  return result.data?.find((value) => value.resource_type_id === resource.id);
                }}
                onSaved={cancelUpload}
              /> : null}
            </fieldset>
          </div>
        </div>
      </div>
    </details>
  );
}
