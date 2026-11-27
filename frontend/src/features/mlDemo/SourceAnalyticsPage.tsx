import { Link } from "react-router";

import type { components } from "../../shared/api/schema";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import "../analytics/analytics-layout.css";
import { PeerAssessmentStatus } from "./BranchPeerAssessment";
import { MlForecastStatus, MlPagination, MlPeriods } from "./MlControls";
import { SourceGeoFilters } from "./SourceGeoFilters";
import { SourceTrend } from "./SourceTrends";
import { PAGE_SIZE, type SourceAnalyticsFilters, useHeatFinance, useMlBranches, useSourceAnalytics } from "./mlDemoApi";
import { mlBranchLink, mlMoney, mlQuantity, sourceReportLink, useMlParams } from "./presentation";

const tabs = {
  consumption: "Потребление", anomalies: "Аномалии", recommendations: "Рекомендации",
} as const;
const sorts = {
  branch: "По ОПС", "-actual": "По расходу", "-cost": "По начислениям", "-excess": "По перерасходу",
} as const;
type SourceQuery = SourceAnalyticsFilters;
type View = NonNullable<SourceQuery["view"]>;
type Sort = NonNullable<SourceQuery["sort"]>;
type Analytics = components["schemas"]["SourceAnalyticsDTO"];

function AnalyticsMetrics({ data }: { data: Analytics }) {
  const actual = data.summary;
  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card"><span className="kpi-label">Отделения в выборке</span>
          <strong className="kpi-value">{data.branch_count}</strong>
          <span className="kpi-note">С учтённым потреблением: {actual.observed_count}</span></div>
        <div className="kpi-card"><span className="kpi-label">Фактическое потребление</span>
          <strong className="kpi-value">{mlQuantity(actual.actual, "Гкал")}</strong>
          <span className="kpi-note">Целые месяцы индивидуального учёта тепла</span></div>
        <div className="kpi-card"><span className="kpi-label">Известные начисления за тепло</span>
          <strong className="kpi-value">{mlMoney(actual.known_cost)}</strong>
          <span className="kpi-note">ОПС с отдельной подтверждённой стоимостью: {actual.priced_count}</span></div>
        <div className="kpi-card"><span className="kpi-label">{data.peer_based
          ? "Отклонения по аналогам" : "Аномалии по LightGBM"}</span>
          <strong className="kpi-value">{data.anomaly_count ?? "—"}</strong>
          <span className="kpi-note">{data.peer_based
            ? `Охват оценки: ${data.peer_coverage ?? 0} из ${data.branch_count} ОПС`
            : `ОПС с фактом и актуальным прогнозом: ${actual.paired_count}`}</span></div>
      </div>
      <div className="split-grid">
        <section className="surface-card">
          <h2 className="card-title">Динамика потребления</h2>
          <SourceTrend periods={data.dynamics} />
          {!data.peer_based && actual.forecast === null
            ? <MlForecastStatus status={data.forecast_status} /> : null}
        </section>
        <section className="surface-card">
          <h2 className="card-title">Динамика расходов</h2>
          <SourceTrend periods={data.dynamics} cost />
          <p className="meta-note">Только отдельные начисления с подтверждённой стоимостью.</p>
        </section>
      </div>
      <div className="split-grid">
        <section className="surface-card">
          <h2 className="card-title">Сравнение периодов</h2>
          <dl className="info-grid">
            {([["К предыдущему месяцу", data.previous_month],
              ["К тому же месяцу год назад", data.previous_year]] as const).map(([label, item]) => (
              <div className="info-item" key={label}>
                <dt>{label}</dt><dd>{mlQuantity(item.change_pct, "%")}</dd>
                <p className="meta-note">{item.month ?? "—"} · совпало ОПС: {item.matched_count}</p>
                <p className="meta-note">
                  {mlQuantity(item.baseline, "Гкал")} → {mlQuantity(item.actual, "Гкал")}
                </p>
              </div>
            ))}
          </dl>
          <p className="meta-note">Сравниваются одни и те же ОПС. При нулевой базе процент недоступен.</p>
        </section>
        <section className="surface-card">
          <h2 className="card-title">Энергоэффективность и стоимость</h2>
          <dl className="info-grid">
            <div className="info-item"><dt>На отапливаемый м²</dt>
              <dd>{mlQuantity(data.usage_per_m2, "Гкал/м²")}</dd>
              <p className="meta-note">ОПС с известной площадью: {data.intensity_count}</p></div>
            <div className="info-item"><dt>С поправкой на погоду</dt>
              <dd>{mlQuantity(data.usage_per_m2_hdd, "Гкал/(м²·ГСОП)")}</dd>
              <p className="meta-note">ОПС с площадью и положительным ГСОП: {data.weather_count}</p></div>
            {data.peer_based ? <div className="info-item"><dt>Доля лишнего тепла</dt>
              <dd>{mlQuantity(data.peer_excess_share ?? null, "%")}</dd>
              <p className="meta-note">Сумма положительных отклонений к сумме норм по допущенным ОПС.</p>
            </div> : <div className="info-item"><dt>Известная стоимость превышений порога</dt>
              <dd>{mlMoney(data.known_excess_cost)}</dd></div>}
          </dl>
          <p className="meta-note">На посетителя — недоступно: архив не содержит посещаемость.</p>
        </section>
      </div>
    </>
  );
}

export function SourceAnalyticsPage({ analytics = false }: { analytics?: boolean }) {
  const { params, resource, offset, update } = useMlParams([]);
  const region = params.get("region_id") ?? "";
  const settlement = params.get("settlement_id") ?? "";
  const branch = params.get("branch_id") ?? "";
  const search = params.get("q") ?? "";
  const branchSearch = params.get("branch_q") ?? "";
  const month = params.get("month") ?? "";
  const view = (Object.keys(tabs) as View[]).find((key) => key === params.get("view")) ?? "consumption";
  const sort = (Object.keys(sorts) as Sort[]).find((key) => key === params.get("sort")) ?? "branch";
  const registry = useMlBranches({
    region_id: region || undefined, settlement_id: settlement || undefined,
    q: branchSearch || undefined, limit: 100,
  });
  const branchQuery = useMlBranches({ branch_id: branch || undefined, limit: 1 }, Boolean(branch));
  const filters: SourceQuery = {
    month: month || undefined, resource, region_id: region || undefined,
    settlement_id: settlement || undefined, branch_id: branch || undefined, view, sort,
    q: search || undefined,
  };
  const query = useSourceAnalytics({ ...filters, limit: PAGE_SIZE, offset });
  const data = query.data;
  const finance = useHeatFinance(data?.month ?? "", filters, Boolean(data?.peer_based && !query.isPlaceholderData));
  const items = registry.data?.items ?? [];
  const selectedBranch = branchQuery.data?.items[0];
  const options = selectedBranch && !items.some((item) => item.id === selectedBranch.id)
    ? [selectedBranch, ...items] : items;

  return (
    <div>
      <div className="feature-header">
        <div>
          <h1 className="page-title">{analytics ? "Аналитика потребления и отклонений" : "Обзор сети"}</h1>
          <p className="page-subtitle">Расход, начисления и сравнение с аналогами за закрытый месяц.</p>
        </div>
        <Link className="secondary-button" to="/branches">Открыть реестр</Link>
      </div>
      <section className="surface-card" aria-label="Фильтры аналитики">
        <MlPeriods months={data?.months ?? []} month={month || data?.month || ""} resource={resource}
          onChange={update} />
        <div className="filter-grid">
          <SourceGeoFilters registry={registry.data} region={region} settlement={settlement}
            onChange={update} />
          <div className="field-group">
            <label className="field-label" htmlFor="analytics-source-branch">Отделение</label>
            <select id="analytics-source-branch" className="field-select" value={branch}
              onChange={(event) => update({ branch_id: event.target.value })}>
              <option value="">Все подходящие ОПС</option>
              {options.map((item) => <option key={item.id} value={item.id}>
                {item.source_id} · {item.settlement_name}
              </option>)}
            </select>
          </div>
          <form className="field-group" onSubmit={(event) => {
            event.preventDefault();
            update({ branch_q: String(new FormData(event.currentTarget).get("branch_q") ?? "").trim() });
          }}>
            <label className="field-label" htmlFor="analytics-branch-search">Найти ОПС для фильтра</label>
            <input key={branchSearch} id="analytics-branch-search" className="field-input" name="branch_q"
              defaultValue={branchSearch} />
            <button type="submit" className="secondary-button">Найти ОПС</button>
          </form>
        </div>
      </section>
      {registry.isError ? <ErrorState error={registry.error} /> : null}
      {query.isPending || query.isPlaceholderData ? <LoadingState title="Загрузка аналитики" /> : null}
      {query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : null}
      {data && !query.isError && !query.isPlaceholderData ? (
        <>
          {data.status !== "available" ? <EmptyState title="Фактические данные недоступны"
            description={data.status === "resource_not_recorded"
              ? "В data.zip нет исходных показаний, объёмов и тарифов по этому ресурсу."
              : "За выбранный месяц нет полного интервала индивидуального учёта тепла."} /> : null}
          <AnalyticsMetrics data={data} />
          {data.peer_based && finance.isError ? <ErrorState error={finance.error} /> : null}
          {finance.data && finance.data.assessed_contracts > 0 ? <section className="surface-card">
            <h2 className="card-title">Перерасчёт за качество теплоснабжения</h2>
            <dl className="info-grid">
              <div className="info-item"><dt>Расчётные требования</dt>
                <dd>{mlMoney(finance.data.potential_claim_rub)}</dd></div>
              <div className="info-item"><dt>Полученный перерасчёт</dt>
                <dd>{mlMoney(finance.data.received_rub)}</dd></div>
              <div className="info-item"><dt>Проверено договоров</dt><dd>{finance.data.assessed_contracts}</dd></div>
            </dl>
          </section> : null}
          <section className="surface-card">
            <div className="feature-header">
              <h2 className="card-title">{analytics ? "Таблицы аналитики" : "Отклонения и рекомендации"}</h2>
              {data.total ? <a className="secondary-button" href={sourceReportLink(filters, "csv")}>
                Скачать таблицу CSV
              </a> : null}
            </div>
            <div className="tab-row" aria-label="Разделы аналитики">
              {(Object.entries(tabs) as [View, string][]).map(([key, label]) => (
                <button type="button" className="secondary-button" key={key} aria-pressed={view === key}
                  onClick={() => update({ view: key })}>
                  {data.peer_based && key === "recommendations" ? "Очередь проверок" : label}
                </button>
              ))}
            </div>
            <div className="filter-grid">
              <form className="field-group" onSubmit={(event) => {
                event.preventDefault();
                update({ q: String(new FormData(event.currentTarget).get("q") ?? "").trim() });
              }}>
                <label className="field-label" htmlFor="source-table-search">Поиск в таблице</label>
                <input key={search} id="source-table-search" className="field-input" name="q" defaultValue={search} />
                <button type="submit" className="secondary-button">Найти строки</button>
              </form>
              <div className="field-group">
                <label className="field-label" htmlFor="source-table-sort">Сортировка</label>
                <select id="source-table-sort" className="field-select" value={sort}
                  onChange={(event) => update({ sort: event.target.value })}>
                  {Object.entries(sorts).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
                </select>
              </div>
            </div>
            {data.items.length ? <div className="table-scroll">
              <table className="data-table">
                <thead><tr><th>ОПС</th><th>Факт, Гкал</th><th>Гкал/м²</th><th>Начисление, ₽</th>
                  <th>{data.peer_based ? "Норма по аналогам" : "Прогноз"}</th>
                  <th>{data.peer_based ? "Порог проверки" : "Верхняя граница"}</th>
                  <th>Перерасход</th><th>Стоимость превышения</th>
                  {view === "recommendations" ? <th>Действие для проверки</th> : <th>Статус</th>}</tr></thead>
                <tbody>{data.items.map((row) => <tr key={row.interval_id}>
                  <td><Link className="table-link" to={mlBranchLink(row.branch_id, data.month, resource)}>
                    {row.source_branch_id}
                  </Link><div className="meta-note">{row.settlement}</div></td>
                  <td>{mlQuantity(row.actual)}</td><td>{mlQuantity(row.usage_per_m2)}</td>
                  <td>{mlMoney(row.cost)}</td>
                  <td>{mlQuantity(data.peer_based ? row.peers?.expected ?? null : row.forecast, "Гкал")}</td>
                  <td>{mlQuantity(data.peer_based ? row.peers?.threshold ?? null : row.upper_bound, "Гкал")}</td>
                  <td>{mlQuantity(data.peer_based ? row.peers?.excess ?? null : row.excess, "Гкал")}</td>
                  <td>{mlMoney(data.peer_based ? row.peers?.excess_cost ?? null : row.excess_cost)}</td>
                  {view === "recommendations" ? <td>{data.peer_based ? row.peers?.advice : row.recommendation}</td> : <td>
                    {data.peer_based ? <PeerAssessmentStatus data={row.peers} />
                      : row.anomaly_status === "above_threshold" ? <StatusBadge tone="warning">Выше порога</StatusBadge>
                        : <MlForecastStatus status={row.forecast_status} />}
                  </td>}
                </tr>)}</tbody>
              </table>
            </div> : <EmptyState title="В этой выборке нет строк"
              description={view === "consumption" ? "Проверьте период и фильтры."
                : "Нет подтверждённых превышений по актуальным прогнозам в выбранной области."} />}
            <MlPagination {...data} onPage={(page) => update({ page: String(page) })} />
            {view === "recommendations" ? <p className="meta-note">
              Рекомендации помогают проверить причину отклонения. Эффект мер требует отдельной проверки.
            </p> : null}
          </section>
        </>
      ) : null}
    </div>
  );
}
