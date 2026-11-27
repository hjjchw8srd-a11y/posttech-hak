import { Link } from "react-router";

import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { MlPagination } from "./MlControls";
import { mlBranchLink, mlQuantity, useMlParams } from "./presentation";
import { useMlBranches } from "./mlDemoApi";

export function MlBranchesPage({ readings = false }: { readings?: boolean }) {
  const { params, offset, update } = useMlParams([]);
  const region = params.get("region_id") ?? "";
  const settlement = params.get("settlement_id") ?? "";
  const q = params.get("q") ?? "";
  const query = useMlBranches({
    region_id: region || undefined, settlement_id: settlement || undefined, offset, q,
  });
  const data = query.data;
  return (
    <div>
      <div className="feature-header">
        <div>
          <h1 className="page-title">{readings ? "Ресурсы и показания" : "Реестр отделений"}</h1>
          <p className="page-subtitle">Синтетические паспорта. Только чтение.</p>
        </div>
        <Link className="secondary-button" to="/rating">Рейтинг отделений</Link>
      </div>
      {data ? <section className="surface-card" aria-label="Фильтры ML-реестра">
        <div className="filter-grid">
          <form className="field-group" onSubmit={(event) => {
            event.preventDefault();
            update({ q: String(new FormData(event.currentTarget).get("q") ?? "").trim() });
          }}>
            <label className="field-label" htmlFor="source-branch-search">Поиск ОПС</label>
            <input key={q} id="source-branch-search" name="q" className="field-input" defaultValue={q} />
            <button type="submit" className="secondary-button">Найти</button>
          </form>
          <div className="field-group">
            <label className="field-label" htmlFor="ml-region">Регион</label>
            <select id="ml-region" className="field-select" value={region}
              onChange={(event) => update({ region_id: event.target.value, settlement_id: "" })}>
              <option value="">Все доступные регионы</option>
              {data.regions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </div>
          <div className="field-group">
            <label className="field-label" htmlFor="ml-settlement">Населённый пункт</label>
            <select id="ml-settlement" className="field-select" value={settlement}
              onChange={(event) => update({ settlement_id: event.target.value })}>
              <option value="">Все доступные населённые пункты</option>
              {data.settlements.filter((item) => !region || item.region_id === region)
                .map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </div>
        </div>
      </section> : null}
      {query.isPending || query.isPlaceholderData ? <LoadingState /> : null}
      {query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : null}
      {data && !query.isPlaceholderData && !query.isError ? (
        <section className="surface-card" aria-label="Таблица ML-отделений">
          <h2 className="card-title">Найдено отделений: {data.total}</h2>
          {data.items.length ? (
            <div className="table-scroll">
              <table className="data-table">
                <thead><tr><th>ОПС</th><th>Населённый пункт</th><th>Адрес</th>
                  <th>Площадь, м²</th><th>Этажей</th></tr></thead>
                <tbody>{data.items.map((item) => (
                  <tr key={item.id}>
                    <td><Link className="table-link" to={mlBranchLink(item.id, undefined, undefined, readings)}>
                      {item.source_id}
                    </Link></td>
                    <td>{item.settlement_name}<div className="meta-note">{item.region_name}</div></td>
                    <td className="wrap-text">{item.address}</td>
                    <td>{mlQuantity(item.area_m2)}</td><td>{item.floors ?? "—"}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : <EmptyState title="Нет отделений" description="Измени фильтры или вернись на предыдущую страницу." />}
          <MlPagination {...data} onPage={(page) => update({ page: String(page) })} />
        </section>
      ) : null}
    </div>
  );
}
