import { useState } from "react";
import { Link, useParams } from "react-router";

import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { BranchHeatOperations } from "./BranchHeatOperations";
import { BranchPeerAssessment } from "./BranchPeerAssessment";
import { MlForecastStatus, MlPeriods } from "./MlControls";
import { SourceDataPanel } from "./SourceDataPanel";
import { mlBranchLink, mlMoney, mlQuantity, monthBounds, useMlParams } from "./presentation";
import { useBranchPeers, useMlBranch, useMlBranches, useMlForecasts } from "./mlDemoApi";

const passportLabels: Record<string, string> = {
  detached: "Отдельное здание", embedded: "Встроенное помещение",
  central_water: "Центральное водяное", electric_only: "Электрическое",
  own_boiler_gas: "Газовый котёл", own_boiler_solid_fuel: "Твердотопливный котёл",
  aerated_concrete: "Газобетон", brick: "Кирпич", modular_sandwich: "Сэндвич-панели",
  monolith: "Монолит", panel: "Панели", wood: "Дерево",
  basic: "Базовое", high_retrofitted: "Улучшенное", modern_standard: "Современное",
  none: "Отсутствует", old_wood_double: "Деревянные со сдвоенным остеклением",
  pvc_double_pane: "ПВХ с двойным стеклопакетом", pvc_triple_energy_saving: "ПВХ с тройным остеклением",
  yes: "Есть", no: "Нет", not_applicable: "Не применяется",
};

function passportLabel(value: string | null | undefined) {
  return value ? (passportLabels[value] ?? value) : null;
}

export function MlBranchPage() {
  const { branchId = "" } = useParams();
  const branch = useMlBranch(branchId);
  const registry = useMlBranches();
  const months = registry.data?.months ?? [];
  const { params, month, resource, update } = useMlParams(months);
  const showReadings = params.get("view") === "readings";
  const peers = useBranchPeers(branchId, month, branch.isSuccess && !showReadings && resource === "heat");
  const [historyOpen, setHistoryOpen] = useState(false);
  const showHistory = historyOpen || resource !== "heat" || (peers.isSuccess && !peers.data);
  const forecasts = useMlForecasts(
    branchId, { resource, ...monthBounds(month), limit: 100 },
    branch.isSuccess && registry.isSuccess && !showReadings && showHistory,
  );

  if (branch.isPending) return <LoadingState />;
  if (branch.isError) return <ErrorState error={branch.error} backTo="/branches" />;
  const data = branch.data;
  const details = [
    ["Регион", data.region_name], ["Индекс", data.postal_code],
    ["Часовой пояс", data.timezone], ["Площадь", mlQuantity(data.area_m2, "м²")],
    ["Отапливаемая площадь", mlQuantity(data.heated_area_m2, "м²")],
    ["График работы", data.weekly_schedule],
    ["Тип помещения", passportLabel(data.placement_type)], ["Год постройки", data.build_year],
    ["Высота потолков", mlQuantity(data.avg_ceiling_height_m ?? null, "м")],
    ["Стены", passportLabel(data.wall_material)], ["Утепление", passportLabel(data.insulation_level)],
    ["Окна", passportLabel(data.window_type)], ["Отопление", passportLabel(data.heating_type)],
    ["Погодозависимая автоматика", passportLabel(data.weather_automation)],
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
        <p className="meta-note">Фотографии и паспорта оборудования отсутствуют в архиве.</p>
      </section>
      <nav className="button-row" aria-label="Данные отделения">
        <Link className="secondary-button" to={mlBranchLink(branchId, month, resource)}>
          Оценка тепла
        </Link>
        <Link className="secondary-button" to={mlBranchLink(branchId, month, resource, true)}>
          Показания и тарифы
        </Link>
        <Link className="secondary-button"
          to={`/analytics?${new URLSearchParams({ branch_id: branchId, month, resource })}`}>
          Сравнить потребление
        </Link>
      </nav>
      {showReadings ? <SourceDataPanel branchId={branchId} month={month} meters={data.meters} />
        : <section className="surface-card" aria-label="Оценка расхода тепла">
        <h2 className="card-title">Сравнение за закрытый месяц</h2>
        <MlPeriods months={months} month={month} resource={resource} onChange={update} />
        {resource === "heat" && peers.isError ? <ErrorState error={peers.error} /> : null}
        {resource === "heat" && month && peers.isPending ? <LoadingState /> : null}
        {peers.data ? <BranchPeerAssessment data={peers.data} /> : null}
        <details open={showHistory} onToggle={(event) => setHistoryOpen(event.currentTarget.open)}>
          <summary>Прогноз LightGBM по истории ОПС</summary>
        {registry.isError ? <ErrorState error={registry.error} onRetry={() => void registry.refetch()} /> : null}
        {registry.isPending || (showHistory && registry.isSuccess && forecasts.isPending) ? <LoadingState /> : null}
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
        </details>
      </section>}
      {!showReadings && resource === "heat" && peers.data ? (
        <BranchHeatOperations branchId={branchId} month={month} />
      ) : null}
    </div>
  );
}
