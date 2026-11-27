import { Link, useParams } from "react-router";

import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { MlForecastStatus, MlPeriods } from "./MlControls";
import { SourceDataPanel } from "./SourceDataPanel";
import { mlBranchLink, mlMoney, mlQuantity, monthBounds, useMlParams } from "./presentation";
import { useMlBranch, useMlBranches, useMlForecasts } from "./mlDemoApi";

export function MlBranchPage() {
  const { branchId = "" } = useParams();
  const branch = useMlBranch(branchId);
  const registry = useMlBranches();
  const months = registry.data?.months ?? [];
  const { params, month, resource, update } = useMlParams(months);
  const showReadings = params.get("view") === "readings";
  const forecasts = useMlForecasts(
    branchId, { resource, ...monthBounds(month), limit: 100 },
    branch.isSuccess && registry.isSuccess && !showReadings,
  );

  if (branch.isPending) return <LoadingState />;
  if (branch.isError) return <ErrorState error={branch.error} backTo="/branches" />;
  const data = branch.data;
  const details = [
    ["Регион", data.region_name], ["Индекс", data.postal_code],
    ["Часовой пояс", data.timezone], ["Площадь", mlQuantity(data.area_m2, "м²")],
    ["Отапливаемая площадь", mlQuantity(data.heated_area_m2, "м²")],
    ["Этажей", data.floors], ["Приборы учёта", data.meters.map((meter) => meter.source_id).join(", ") || null],
  ];

  return (
    <div>
      <div className="feature-header">
        <div>
          <h1 className="page-title">{data.source_id}</h1>
          <p className="page-subtitle">{data.settlement_name} · {data.address}</p>
        </div>
        <Link className="secondary-button" to={showReadings ? "/readings" : "/branches"}>
          К реестру
        </Link>
      </div>
      <section className="surface-card">
        <h2 className="card-title">Паспорт отделения</h2>
        <dl className="info-grid">{details.map(([label, value]) => (
          <div className="info-item" key={label}><dt>{label}</dt><dd>{value ?? "—"}</dd></div>
        ))}</dl>
      </section>
      <nav className="button-row" aria-label="Данные отделения">
        <Link className="secondary-button" to={mlBranchLink(branchId, month, resource)}>
          Прогноз
        </Link>
        <Link className="secondary-button" to={mlBranchLink(branchId, month, resource, true)}>
          Показания и тарифы
        </Link>
      </nav>
      {showReadings ? <SourceDataPanel branchId={branchId} /> : <section className="surface-card" aria-label="Прогноз потребления">
        <h2 className="card-title">Прогноз потребления</h2>
        <MlPeriods months={months} month={month} resource={resource} onChange={update} />
        {registry.isError ? <ErrorState error={registry.error} onRetry={() => void registry.refetch()} /> : null}
        {registry.isPending || (registry.isSuccess && forecasts.isPending) ? <LoadingState /> : null}
        {forecasts.isError ? <ErrorState error={forecasts.error} onRetry={() => void forecasts.refetch()} /> : null}
        {forecasts.data ? (
          <>
            {forecasts.data.status !== "available" ? <MlForecastStatus status={forecasts.data.status} /> : null}
            {forecasts.data.items.length ? (
              <div className="table-scroll">
                <table className="data-table">
                  <thead><tr><th>Интервал [с, до)</th><th>Факт</th><th>Прогноз</th>
                    <th>Верхняя граница</th><th>Перерасход</th><th>Стоимость превышения</th>
                    <th>Статус</th></tr></thead>
                  <tbody>{forecasts.data.items.map((row) => {
                    const unit = row.unit === "gcal" ? "Гкал" : row.unit;
                    return <tr key={row.source_interval_id}>
                      <td>{row.period_start} — {row.period_end}</td>
                      <td>{mlQuantity(row.actual, unit)}</td>
                      <td>{mlQuantity(row.forecast, unit)}</td>
                      <td>{mlQuantity(row.upper_bound, unit)}</td>
                      <td>{mlQuantity(row.excess, unit)}</td>
                      <td>{mlMoney(row.excess_cost)}</td>
                      <td><MlForecastStatus status={row.forecast_status} />
                        {row.anomaly_status === "above_threshold"
                          ? <StatusBadge tone="warning">Выше порога</StatusBadge> : null}
                      </td>
                    </tr>;
                  })}</tbody>
                </table>
              </div>
            ) : null}
          </>
        ) : null}
      </section>}
    </div>
  );
}
