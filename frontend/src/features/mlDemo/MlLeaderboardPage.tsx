import { Link } from "react-router";

import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { MlForecastStatus, MlPagination, MlPeriods } from "./MlControls";
import { SourceGeoFilters } from "./SourceGeoFilters";
import { mlBranchLink, mlMoney, mlQuantity, useMlParams } from "./presentation";
import {
  PAGE_SIZE, useMlBranches, useMlRank, useSourceAnalytics, useSourcePeers, useSourceTerritoryPeers,
} from "./mlDemoApi";

export function MlLeaderboardPage() {
  const registry = useMlBranches();
  const { params: routeParams } = useMlParams([]);
  const peers = routeParams.get("metric") !== "ml";
  const calendar = useSourceAnalytics({ resource: "heat", limit: 1 }, peers);
  const months = (peers ? calendar.data?.months : registry.data?.months) ?? [];
  const { params, month, resource, offset, update } = useMlParams(months);
  const region = params.get("region_id") ?? "";
  const settlement = params.get("settlement_id") ?? "";
  const levelParam = params.get("level");
  const level = levelParam === "region" || levelParam === "settlement" ? levelParam : "branch";
  const showTerritories = peers && level !== "branch";
  const modelRanking = useMlRank({
    month, resource, limit: PAGE_SIZE, offset, region_id: region || undefined,
    settlement_id: settlement || undefined,
  }, Boolean(month) && !peers);
  const peerRanking = useSourcePeers(
    month, resource, offset, Boolean(month) && peers && !showTerritories,
    region || undefined, settlement || undefined,
  );
  const territoryRanking = useSourceTerritoryPeers({
    month, level: level === "region" ? "region" : "settlement", resource, offset, limit: PAGE_SIZE,
    region_id: region || undefined, settlement_id: level === "region" ? undefined : settlement || undefined,
  }, Boolean(month) && showTerritories);
  const ranking = showTerritories ? territoryRanking : peers ? peerRanking : modelRanking;

  return (
    <div>
      <div className="feature-header">
        <div>
          <h1 className="page-title">Рейтинг энергоэффективности</h1>
          <p className="page-subtitle">{peers
            ? "Сравнение отделений по расходу и территорий по доле лишнего тепла."
            : "Стоимость превышения индивидуального прогноза LightGBM."}</p>
        </div>
        <div className="button-row">
          <button type="button" className="secondary-button" aria-pressed={!peers}
            onClick={() => update({ metric: "ml" })}>Прогноз LightGBM</button>
          <button type="button" className="secondary-button" aria-pressed={peers}
            onClick={() => update({ metric: "peers" })}>Рейтинг по аналогам</button>
        </div>
      </div>
      <section className="surface-card">
        <MlPeriods months={months} month={month} resource={resource} onChange={update} />
        <div className="filter-grid">
          <SourceGeoFilters registry={registry.data} region={region} settlement={settlement}
            onChange={update} allowSettlement={!showTerritories || level === "settlement"} />
          {peers ? <div className="field-group">
            <label className="field-label" htmlFor="peer-level">Группировка</label>
            <select id="peer-level" className="field-select" value={level}
              onChange={(event) => update({ level: event.target.value, settlement_id: "" })}>
              <option value="branch">Отделения</option>
              <option value="settlement">Населённые пункты</option>
              <option value="region">Регионы</option>
            </select>
          </div> : null}
        </div>
      </section>
      {registry.isError ? <ErrorState error={registry.error} onRetry={() => void registry.refetch()} /> : null}
      {peers && calendar.isError ? <ErrorState error={calendar.error} /> : null}
      {registry.isPending || (peers && calendar.isPending) || (month && ranking.isPending)
        ? <LoadingState /> : null}
      {registry.isSuccess && (!peers || calendar.isSuccess) && !month ? (
        <EmptyState title="Нет доступных периодов" description="Для вашей области доступа нет истории прогнозов." />
      ) : null}
      {ranking.isError ? <ErrorState error={ranking.error} onRetry={() => void ranking.refetch()} /> : null}
      {ranking.data ? (
        <section className="surface-card" aria-label="Таблица ML-лидерборда">
          {ranking.data.status === "missing" ? (
            <EmptyState title="Нет позиций за выбранный период" description={peers
              ? "В доступной области нет сопоставимых интервалов."
              : "В доступной области нет превышений с рассчитанной стоимостью."} />
          ) : ranking.data.status !== "available" ? <MlForecastStatus status={ranking.data.status} /> : (
            <>
              <div className="table-scroll">
                <table className="data-table">
                  <thead><tr><th>Место</th>
                    {showTerritories ? <><th>Территория</th><th>ОПС в расчёте</th></>
                      : <><th>ОПС</th><th>Населённый пункт</th></>}
                    <th>{showTerritories ? "Доля лишнего тепла, %" :
                      peers ? "К уровню аналогов, %" : "Стоимость превышения"}</th></tr></thead>
                  <tbody>{ranking.data.items.map((row) => "registered_branches" in row ? (
                    <tr key={row.id}>
                      <td>{row.rank}</td><td>{row.name}</td>
                      <td>{row.scored_branches} из {row.registered_branches}</td>
                      <td>{mlQuantity(row.score)}</td>
                    </tr>
                  ) : (
                    <tr key={row.branch_id}>
                      <td>{row.rank}</td>
                      <td><Link className="table-link" to={mlBranchLink(row.branch_id, month, resource)}>
                        {row.source_branch_id}
                      </Link></td>
                      <td>{row.settlement_name}</td>
                      <td>{peers ? mlQuantity(row.score) : mlMoney(row.score)}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
              <MlPagination {...ranking.data} onPage={(page) => update({ page: String(page) })} />
            </>
          )}
        </section>
      ) : null}
    </div>
  );
}
