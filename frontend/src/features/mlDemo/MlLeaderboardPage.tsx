import { Link } from "react-router";

import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { MlForecastStatus, MlPagination, MlPeriods } from "./MlControls";
import { mlBranchLink, mlMoney, mlQuantity, useMlParams } from "./presentation";
import { PAGE_SIZE, useMlBranches, useMlRank, useSourcePeers } from "./mlDemoApi";

export function MlLeaderboardPage() {
  const registry = useMlBranches();
  const months = registry.data?.months ?? [];
  const { params, month, resource, offset, update } = useMlParams(months);
  const peers = params.get("metric") === "peers";
  const modelRanking = useMlRank({ month, resource, limit: PAGE_SIZE, offset }, Boolean(month) && !peers);
  const peerRanking = useSourcePeers(month, resource, offset, Boolean(month) && peers);
  const ranking = peers ? peerRanking : modelRanking;

  return (
    <div>
      <div className="feature-header">
        <div>
          <h1 className="page-title">Рейтинг энергоэффективности</h1>
          <p className="page-subtitle">{peers
            ? "Расход относительно сопоставимых отделений, в процентах."
            : "Рейтинг отделений по стоимости превышения прогноза."}</p>
        </div>
        <div className="button-row">
          <button type="button" className="secondary-button" aria-pressed={!peers}
            onClick={() => update({ metric: "" })}>ML-лидерборд</button>
          <button type="button" className="secondary-button" aria-pressed={peers}
            onClick={() => update({ metric: "peers" })}>Рейтинг по аналогам</button>
        </div>
      </div>
      <section className="surface-card">
        <MlPeriods months={months} month={month} resource={resource} onChange={update} />
      </section>
      {registry.isError ? <ErrorState error={registry.error} onRetry={() => void registry.refetch()} /> : null}
      {registry.isPending || (month && ranking.isPending) ? <LoadingState /> : null}
      {registry.isSuccess && !month ? (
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
                  <thead><tr><th>Место</th><th>ОПС</th><th>Населённый пункт</th>
                    <th>{peers ? "К уровню аналогов, %" : "Стоимость превышения"}</th></tr></thead>
                  <tbody>{ranking.data.items.map((row) => (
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
