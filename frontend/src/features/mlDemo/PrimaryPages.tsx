import { Link } from "react-router";

import { getRoleLabel } from "../../shared/lib/roles";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { MlForecastStatus, MlPeriods } from "./MlControls";
import { mlMoney, mlQuantity, useMlParams } from "./presentation";
import { useMlBranches, useMlRank, usePrimaryHeat, usePrimaryUsers } from "./mlDemoApi";

export function PrimaryOverview({ analytics = false }: { analytics?: boolean }) {
  const registry = useMlBranches();
  const months = registry.data?.months ?? [];
  const { month, resource, update } = useMlParams(months);
  const heat = usePrimaryHeat(month, resource, Boolean(month));
  return (
    <div>
      <h1 className="page-title">{analytics ? "Аналитика потребления" : "Обзор"}</h1>
      {registry.isPending ? <LoadingState /> : null}
      {registry.isError ? <ErrorState error={registry.error} /> : null}
      {registry.data && !analytics ? (
        <section className="surface-card">
          <h2 className="card-title">Доступная сеть</h2>
          <dl className="info-grid">
            <div className="info-item"><dt>Отделения</dt><dd>{registry.data.total}</dd></div>
            <div className="info-item"><dt>Регионы</dt><dd>{registry.data.regions.length}</dd></div>
            <div className="info-item"><dt>Населённые пункты</dt><dd>{registry.data.settlements.length}</dd></div>
          </dl>
          <Link className="table-link" to="/branches">Открыть реестр</Link>
        </section>
      ) : null}
      <section className="surface-card">
        <h2 className="card-title">Тепло по сопоставимым интервалам</h2>
        <MlPeriods months={months} month={month} resource={resource} onChange={update} />
        {registry.isSuccess && !month ? <EmptyState title="Нет доступных периодов"
          description="В вашей области доступа нет истории прогнозов." /> : null}
        {month && heat.isPending ? <LoadingState /> : null}
        {heat.isError ? <ErrorState error={heat.error} /> : null}
        {heat.data && heat.data.status !== "available" ? <MlForecastStatus status={heat.data.status} /> : null}
        {heat.data?.status === "available" ? <dl className="info-grid">
          <div className="info-item"><dt>ОПС с фактом и прогнозом</dt><dd>{heat.data.branch_count}</dd></div>
          <div className="info-item"><dt>Факт</dt><dd>{mlQuantity(heat.data.actual, "Гкал")}</dd></div>
          <div className="info-item"><dt>Прогноз</dt><dd>{mlQuantity(heat.data.forecast, "Гкал")}</dd></div>
          <div className="info-item"><dt>Известная стоимость превышений порога</dt>
            <dd>{mlMoney(heat.data.known_excess_cost)}</dd></div>
        </dl> : null}
        {month ? <Link className="table-link" to={`/rating?month=${month}&resource=${resource}`}>
          Открыть рейтинг
        </Link> : null}
      </section>
    </div>
  );
}

export function PrimaryReports() {
  const query = useMlBranches();
  const months = query.data?.months ?? [];
  const { month, resource, update } = useMlParams(months);
  const ranking = useMlRank({ month, resource, limit: 1 }, Boolean(month) && resource === "heat");
  return (
    <div>
      <h1 className="page-title">Отчёты и экспорт</h1>
      {query.isError ? <ErrorState error={query.error} /> : null}
      <section className="surface-card">
        <h2 className="card-title">Стоимость превышения прогноза</h2>
        <MlPeriods months={months} month={month} resource={resource} onChange={update} />
        {resource !== "heat" ? <MlForecastStatus status="unsupported" /> : null}
        {resource === "heat" && month && ranking.isPending ? <LoadingState /> : null}
        {ranking.isError ? <ErrorState error={ranking.error} /> : null}
        {ranking.data && ranking.data.status !== "available"
          ? <MlForecastStatus status={ranking.data.status} /> : null}
        {ranking.data?.status === "available" ? (
          <a className="secondary-button" href={`/api/v1/leaderboard/ml.csv?month=${month}`}>
            Скачать CSV
          </a>
        ) : null}
      </section>
    </div>
  );
}

export function PrimaryMaintenance() {
  return (
    <div>
      <h1 className="page-title">Эксплуатация</h1>
      <EmptyState title="Журнал работ недоступен"
        description="В основном архиве нет заявок на обслуживание, календаря и истории работ." />
    </div>
  );
}

export function PrimaryAdmin() {
  const users = usePrimaryUsers();
  return (
    <div>
      <h1 className="page-title">Администрирование</h1>
      <section className="surface-card">
        <h2 className="card-title">Учётные записи и роли</h2>
        {users.isPending ? <LoadingState /> : null}
        {users.isError ? <ErrorState error={users.error} /> : null}
        {users.data ? <div className="table-scroll"><table className="data-table">
          <thead><tr><th>Пользователь</th><th>Роль</th></tr></thead>
          <tbody>{users.data.items.map((user) => <tr key={user.id}>
            <td>{user.display_name}</td><td>{getRoleLabel(user.role_code)}</td>
          </tr>)}</tbody>
        </table></div> : null}
      </section>
    </div>
  );
}
