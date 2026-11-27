import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";

import { useSourceData } from "./mlDemoApi";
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

export function SourceDataPanel({ branchId }: { branchId: string }) {
  const query = useSourceData(branchId, true);
  if (query.isPending) return <LoadingState />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  const { readings, tariffs } = query.data;
  return (
    <>
      <section className="surface-card">
        <h2 className="card-title">Исходные показания</h2>
        {readings.length ? <div className="table-scroll">
          <table className="data-table">
            <thead><tr><th>Дата</th><th>Показание</th><th>Статус</th></tr></thead>
            <tbody>{readings.map((row) => <tr key={row.id}>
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
