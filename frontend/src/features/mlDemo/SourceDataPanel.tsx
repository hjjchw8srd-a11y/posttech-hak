import type { components } from "../../shared/api/schema";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";

import { useSourceAnalytics, useSourceData } from "./mlDemoApi";
import { SourceTrend } from "./SourceTrends";
import { mlMoney, mlQuantity } from "./presentation";

const readingStatus: Record<string, string> = {
  valid: "Зафиксировано", missing: "Нет показания",
};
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
  if (query.isPending) return <LoadingState />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  const { readings, tariffs } = query.data;
  const sourceMeters = new Map(meters.map((meter) => [meter.id, meter.source_id]));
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
        {readings.length ? <div className="table-scroll">
          <table className="data-table">
            <thead><tr><th>Прибор</th><th>Дата</th><th>Показание</th><th>Статус</th></tr></thead>
            <tbody>{readings.map((row) => <tr key={row.id}>
              <td>{sourceMeters.get(row.meter_id) ?? "—"}</td>
              <td>{row.recorded_on}</td><td>{mlQuantity(row.value, "Гкал")}</td>
              <td>{readingStatus[row.status] ?? row.status}</td>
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
