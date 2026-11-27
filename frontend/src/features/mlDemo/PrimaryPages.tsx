import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";

import { useApiClient } from "../../shared/lib/apiContext";
import { getRoleLabel } from "../../shared/lib/roles";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { useAuth } from "../auth/authContext";
import { MlForecastStatus, MlPeriods } from "./MlControls";
import { heatTaskStatuses, mlBranchLink, sourceReportLink, useMlParams } from "./presentation";
import { SourceGeoFilters } from "./SourceGeoFilters";
import {
  useHeatWork, useMlBranches, useMlRank, usePrimaryCatalog, usePrimaryUsers, useSourceAnalytics, useSourcePeers,
} from "./mlDemoApi";

export { SourceAnalyticsPage as PrimaryOverview } from "./SourceAnalyticsPage";

export function PrimaryReports() {
  const query = useMlBranches();
  const calendar = useSourceAnalytics({ resource: "heat", limit: 1 });
  const { params, month, resource, update } = useMlParams(calendar.data?.months ?? []);
  const region = params.get("region_id") ?? "";
  const settlement = params.get("settlement_id") ?? "";
  const filters = {
    month, resource, region_id: region || undefined, settlement_id: settlement || undefined,
  };
  const observed = useSourceAnalytics({ ...filters, limit: 1 }, Boolean(month));
  const ranking = useMlRank({ month, resource, limit: 1 }, Boolean(month) && resource === "heat");
  const peers = useSourcePeers(month, resource, 0, Boolean(month) && resource === "heat",
    filters.region_id, filters.settlement_id);
  return (
    <div>
      <h1 className="page-title">Отчёты и экспорт</h1>
      {query.isError ? <ErrorState error={query.error} /> : null}
      {calendar.isError ? <ErrorState error={calendar.error} /> : null}
      <section className="surface-card">
        <h2 className="card-title">Потребление и начисления</h2>
        <MlPeriods months={calendar.data?.months ?? []} month={month} resource={resource} onChange={update} />
        <div className="filter-grid">
          <SourceGeoFilters registry={query.data} region={region} settlement={settlement} onChange={update} />
        </div>
        {observed.isError ? <ErrorState error={observed.error} /> : null}
        {observed.data && !observed.isPlaceholderData ? (
          observed.data.total ? (
            <div className="button-row">
              <a className="secondary-button" href={sourceReportLink(filters, "csv")}>Потребление CSV</a>
              <a className="secondary-button" href={sourceReportLink(filters, "xlsx")}>Потребление XLSX</a>
            </div>
          ) : <p className="meta-note">В архиве нет фактических строк для выбранного отчёта.</p>
        ) : null}
      </section>
      <section className="surface-card">
        <h2 className="card-title">Отделения, показания и рейтинг по аналогам</h2>
        <div className="button-row">
          <a className="secondary-button" href={sourceReportLink(filters, "csv", "branches")}>Отделения CSV</a>
          <a className="secondary-button" href={sourceReportLink(filters, "xlsx", "branches")}>Отделения XLSX</a>
          {resource === "heat" && month ? <>
            <a className="secondary-button" href={sourceReportLink(filters, "csv", "readings")}>Показания CSV</a>
            <a className="secondary-button" href={sourceReportLink(filters, "xlsx", "readings")}>Показания XLSX</a>
          </> : null}
          {peers.data?.status === "available" && !peers.isPlaceholderData ? <>
            <a className="secondary-button" href={sourceReportLink(filters, "csv", "peers")}>Аналоги CSV</a>
            <a className="secondary-button" href={sourceReportLink(filters, "xlsx", "peers")}>Аналоги XLSX</a>
          </> : null}
        </div>
        {peers.isError ? <ErrorState error={peers.error} /> : null}
        {resource !== "heat" ? <p className="meta-note">В архиве нет показаний для выбранного ресурса.</p> : null}
        {resource === "heat" && peers.data?.status === "missing" && !peers.isPlaceholderData
          ? <p className="meta-note">За этот месяц нет сопоставимых аналогов в выбранной области.</p> : null}
      </section>
      <section className="surface-card">
        <h2 className="card-title">Стоимость превышения прогноза по доступной сети</h2>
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
  const work = useHeatWork();
  const cache = useQueryClient();
  const client = useApiClient();
  const { user } = useAuth();
  const [editing, setEditing] = useState<string | null>(null);
  const complete = useMutation({
    mutationFn: ({ id, result }: { id: string; result: string }) => client.request({
      method: "PUT", path: `/maintenance/source-heat/${id}/complete`, body: { result },
    }),
    onSuccess: async () => { await cache.invalidateQueries(); setEditing(null); },
  });
  const canComplete = ["maintenance", "manager", "admin"].includes(user?.role_code ?? "");

  return (
    <div>
      <h1 className="page-title">Эксплуатация</h1>
      {work.isPending ? <LoadingState /> : null}
      {work.isError ? <ErrorState error={work.error} /> : null}
      {work.data === null ? <EmptyState title="Журнал работ недоступен"
        description="В этом архиве нет эксплуатационного сценария." /> : null}
      {work.data ? <section className="surface-card">
        <h2 className="card-title">Задачи по отоплению</h2>
        {work.data.length ? <div className="table-scroll"><table className="data-table">
          <thead><tr><th>ОПС</th><th>Месяц</th><th>Действие</th><th>Инженер</th><th>Статус</th></tr></thead>
          <tbody>{work.data.map((task) => (
            <tr key={task.id} id={task.id}>
              <td><Link className="table-link" to={mlBranchLink(task.branch_id, task.month, "heat")}>
                {task.source_id}
              </Link></td>
              <td>{task.month}</td><td>{task.title}{task.result ? <p>{task.result}</p> : null}</td>
              <td>{task.assignee}</td>
              <td>{heatTaskStatuses[task.status]}
                {canComplete && task.status === "planned" && editing !== task.id ? (
                  <div><button className="secondary-button" type="button"
                    onClick={() => { complete.reset(); setEditing(task.id); }}>Записать результат</button></div>
                ) : null}
                {editing === task.id ? <form onSubmit={(event) => {
                  event.preventDefault();
                  const result = String(new FormData(event.currentTarget).get("result") ?? "").trim();
                  if (result) complete.mutate({ id: task.id, result });
                }}>
                  <label>Результат проверки <textarea className="field-input" name="result" required maxLength={2000} /></label>
                  <div className="button-row">
                    <button className="action-button" disabled={complete.isPending}>Завершить проверку</button>
                    <button className="secondary-button" type="button" disabled={complete.isPending}
                      onClick={() => setEditing(null)}>Отмена</button>
                  </div>
                  {complete.isError ? <ErrorState error={complete.error} /> : null}
                </form> : null}
              </td>
            </tr>
          ))}</tbody>
        </table></div> : <EmptyState title="Задач пока нет" description="Откройте карточку ОПС из очереди проверок." />}
      </section> : null}
    </div>
  );
}

export function PrimaryAdmin() {
  const users = usePrimaryUsers();
  const [tab, setTab] = useState<"users" | "catalog" | "audit">("users");
  const catalog = usePrimaryCatalog(tab);
  return (
    <div>
      <h1 className="page-title">Администрирование</h1>
      <div className="tab-row" aria-label="Разделы администрирования">
        <button type="button" className="secondary-button" aria-pressed={tab === "users"}
          onClick={() => setTab("users")}>Пользователи</button>
        <button type="button" className="secondary-button" aria-pressed={tab === "catalog"}
          onClick={() => setTab("catalog")}>Справочники и роли</button>
        <button type="button" className="secondary-button" aria-pressed={tab === "audit"}
          onClick={() => setTab("audit")}>Аудит</button>
      </div>
      {tab === "users" ? (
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
      ) : <section className="surface-card">
        <h2 className="card-title">{tab === "catalog" ? "Справочники из источника" : "Журнал аудита"}</h2>
        {catalog.isPending ? <LoadingState /> : null}
        {catalog.isError ? <ErrorState error={catalog.error} /> : null}
        {catalog.data?.kind === "catalog" ? (
          <dl className="info-grid">
            <div className="info-item"><dt>Ресурсы</dt><dd>{catalog.data.resources.items.map((x) => x.name).join(", ")}</dd></div>
            <div className="info-item"><dt>Регионы</dt><dd>{catalog.data.regions.items.map((x) => x.name).join(", ")}</dd></div>
            <div className="info-item"><dt>Роли</dt><dd>{catalog.data.roles.items.map((x) => x.name).join(", ")}</dd></div>
          </dl>
        ) : null}
        {catalog.data?.kind === "audit" ? (
          <div className="table-scroll"><table className="data-table">
            <thead><tr><th>Дата</th><th>Действие</th><th>Тип записи</th></tr></thead>
            <tbody>{catalog.data.audit.items.map((x) => <tr key={x.id}>
              <td>{x.timestamp}</td><td>{x.action}</td><td>{x.entity_type}</td>
            </tr>)}</tbody>
          </table></div>
        ) : null}
        <p className="meta-note">Запись в исходный реестр и конструктор полей недоступна.</p>
      </section>}
    </div>
  );
}
