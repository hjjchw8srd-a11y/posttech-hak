import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { components } from "../../shared/api/schema";
import { useApiClient } from "../../shared/lib/apiContext";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { normalizeDecimalInput } from "../resources/resourcesApi";

import { useSourceAnalytics, useSourceData } from "./mlDemoApi";
import { SourceTrend } from "./SourceTrends";
import { mlMoney, mlQuantity } from "./presentation";

const readingStatus: Record<string, string> = {
  valid: "Зафиксировано", missing: "Нет показания",
};
const readingQueries = new Set([
  "source-data", "source-analytics", "source-peers", "territory-peers",
  "branch-peers", "ml-leaderboard", "ml-forecasts", "heat-operations",
]);
const scheme: Record<string, string> = {
  gcal_metered: "По счётчику",
  two_part_gcal: "Двухставочный тариф",
  fixed_rent_all_inclusive: "Включено в аренду",
  shared_building_unallocated: "Общедомовой расход без распределения",
  not_applicable_electric_only: "Не применяется при электроотоплении",
};

type Meter = components["schemas"]["MlMeterDTO"];
const accountingBoundary: Record<string, string> = {
  branch_individual: "Индивидуальный учёт", whole_building_shared: "Общедомовой учёт",
};
const meterScope: Record<string, string> = {
  heating_only: "Отопление", heating_and_dhw: "Отопление и горячая вода",
};

export function SourceDataPanel({ branchId, month, meters }: {
  branchId: string;
  month?: string;
  meters: Meter[];
}) {
  const query = useSourceData(branchId, true);
  const analytics = useSourceAnalytics({ branch_id: branchId, month: month || undefined, limit: 1 });
  const cache = useQueryClient();
  const client = useApiClient();
  const [editing, setEditing] = useState("");
  const [input, setInput] = useState("");
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState<unknown>(null);
  if (query.isPending) return <LoadingState />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  const { readings, tariffs } = query.data;
  const sourceMeters = new Map(meters.map((meter) => [meter.id, meter.source_id]));

  async function save(row: (typeof readings)[number], raw: string, source: "manual" | "import") {
    const value = normalizeDecimalInput(raw, { allowZero: true });
    if (!value || (value.split(".")[1]?.length ?? 0) > 3) {
      setNotice("Введите показание в Гкал с точностью до трёх знаков.");
      return;
    }
    setError(null);
    setPending(true);
    setNotice("Пересчитываются расход, начисления и рейтинг…");
    let committed = false;
    try {
      await client.request({
        method: "PUT", path: `/branches/${branchId}/source-data/readings/${row.id}`,
        body: { value, version: row.version ?? 0, source },
      });
      committed = true;
      await cache.invalidateQueries({
        predicate: ({ queryKey }) => typeof queryKey[2] === "string"
          && readingQueries.has(queryKey[2]),
      }, { throwOnError: true });
      setEditing("");
      setNotice("Показание сохранено. Расчёт актуален.");
    } catch (failure) {
      setNotice(committed ? "Показание сохранено. Для обновления расчёта повторите запрос." : "");
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  async function importReading(file: File | undefined) {
    if (!file) return;
    const lines = (await file.text()).trim().split(/\r?\n/);
    const [header, data] = lines;
    const [meter, date, value] = data?.split(",").map((part) => part.trim()) ?? [];
    const row = readings.find((item) => sourceMeters.get(item.meter_id) === meter && item.recorded_on === date);
    if (lines.length !== 2 || header?.trim() !== "meter,date,value" || !row || !value) {
      setNotice("Нужна одна строка с заголовком meter,date,value и датой из истории прибора.");
      return;
    }
    await save(row, value, "import");
  }
  return (
    <>
      <section className="surface-card">
        <h2 className="card-title">Потребление по месяцам</h2>
        {analytics.isPending ? <LoadingState /> : null}
        {analytics.isError ? <ErrorState error={analytics.error} /> : null}
        {analytics.data ? <SourceTrend periods={analytics.data.dynamics} /> : null}
      </section>
      <section className="surface-card">
        <h2 className="card-title">Приборы учёта</h2>
        {meters.length ? <div className="table-scroll">
          <table className="data-table">
            <thead><tr><th>Прибор</th><th>Граница учёта</th><th>Назначение</th><th>Дата установки</th></tr></thead>
            <tbody>{meters.map((meter) => <tr key={meter.id}>
              <td>{meter.source_id}</td><td>{accountingBoundary[meter.accounting_boundary] ?? "—"}</td>
              <td>{meterScope[meter.meter_scope] ?? "—"}</td><td>{meter.installed_at ?? "—"}</td>
            </tr>)}</tbody>
          </table>
        </div> : <p className="meta-note">В архиве нет привязанных приборов учёта.</p>}
      </section>
      <section className="surface-card">
        <h2 className="card-title">Исходные показания</h2>
        {readings.length ? <label className="field-group">
          Загрузить строку CSV
          <input type="file" accept=".csv,text/csv" disabled={pending}
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              void importReading(file);
            }} />
        </label> : null}
        {notice ? <p role="status" className="meta-note">{notice}</p> : null}
        {error ? <ErrorState error={error} /> : null}
        {readings.length ? <div className="table-scroll">
          <table className="data-table">
            <thead><tr><th>Прибор</th><th>Дата</th><th>Показание</th><th>Статус</th><th>Действие</th></tr></thead>
            <tbody>{readings.map((row) => <tr key={row.id}>
              <td>{sourceMeters.get(row.meter_id) ?? "—"}</td>
              <td>{row.recorded_on}</td><td>{mlQuantity(row.value, "Гкал")}</td>
              <td>{row.version ? `Уточнено · версия ${row.version}` : readingStatus[row.status] ?? row.status}</td>
              <td>{editing === row.id ? (
                <form className="button-row" onSubmit={(event: FormEvent) => {
                  event.preventDefault();
                  void save(row, input, "manual");
                }}>
                  <input aria-label="Показание, Гкал" inputMode="decimal" value={input}
                    onChange={(event) => setInput(event.target.value)} disabled={pending} required />
                  <button className="action-button" disabled={pending}>Сохранить</button>
                  <button type="button" className="secondary-button" disabled={pending}
                    onClick={() => setEditing("")}>Отмена</button>
                </form>
              ) : <button type="button" className="secondary-button" disabled={pending}
                onClick={() => { setEditing(row.id); setInput(row.value ?? ""); setNotice(""); }}>
                {row.value === null ? "Ввести" : "Исправить"}
              </button>}</td>
            </tr>)}</tbody>
          </table>
        </div> : <EmptyState title="Показаний нет" description="В архиве для этого ОПС нет показаний прибора." />}
      </section>
      <section className="surface-card">
        <h2 className="card-title">История тарифов</h2>
        {tariffs.length ? <div className="table-scroll">
          <table className="data-table">
            <thead><tr><th>Период [с, до)</th><th>Схема</th><th>Ставка, ₽/Гкал</th>
              <th>Фиксированная плата в месяц</th></tr></thead>
            <tbody>{tariffs.map((row) => <tr key={row.id}>
              <td>{row.valid_from} — {row.valid_to}</td>
              <td>{scheme[row.payment_scheme] ?? row.payment_scheme}</td>
              <td>{row.variable_rate_status === "not_applicable" ? "Не применяется" : mlQuantity(row.variable_rate)}</td>
              <td>{row.fixed_monthly_status === "not_applicable" ? "Не применяется" : mlMoney(row.fixed_monthly)}</td>
            </tr>)}</tbody>
          </table>
        </div> : <EmptyState title="Тарифов нет" description="В архиве нет тарифных записей для этого ОПС." />}
      </section>
    </>
  );
}
