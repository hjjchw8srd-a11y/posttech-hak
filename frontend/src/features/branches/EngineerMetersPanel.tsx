import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { Pagination } from "../../shared/ui/Pagination";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { useAuth } from "../auth/authContext";
import { fetchMeters, fetchResourceTypes } from "../resources/resourcesApi";

export function EngineerMetersPanel({ branchId }: { branchId: string }) {
  const { user } = useAuth();
  const client = useApiClient();
  const scope = { userId: user?.id ?? "", scopeRevision: user?.version ?? 0 };
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const filters = { branch_id: branchId, q: query || undefined, limit: 20, offset: (page - 1) * 20 };
  const meters = useQuery({ queryKey: scopedQueryKey(scope, "engineer-meters", filters),
    queryFn: ({ signal }) => fetchMeters(client, filters, signal) });
  const resources = useQuery({ queryKey: scopedQueryKey(scope, "resource-types", { all: true }),
    queryFn: ({ signal }) => fetchResourceTypes(client, signal) });
  function submit(event: FormEvent) { event.preventDefault(); setQuery(search.trim()); setPage(1); }
  return <section className="surface-card">
    <h2 className="card-title">Приборы учёта</h2>
    <form className="workflow-search list-search" onSubmit={submit}>
      <label className="field-group"><span className="field-label">Серийный номер</span><input className="field-input" type="search" value={search} maxLength={200} onChange={event => setSearch(event.target.value)} /></label>
      <button className="secondary-button">Найти</button>
    </form>
    {meters.isPending && <LoadingState title="Загружаем приборы" />}
    {meters.isError && <ErrorState error={meters.error} onRetry={() => void meters.refetch()} />}
    {resources.isError && <ErrorState error={resources.error} onRetry={() => void resources.refetch()} />}
    {meters.data && (meters.data.items.length ? <div className="table-scroll"><table className="data-table">
      <thead><tr><th>Ресурс</th><th>Серийный номер</th><th>Коэффициент</th><th>Состояние</th></tr></thead>
      <tbody>{meters.data.items.map(item => <tr key={item.id}>
        <td>{resources.data?.items.find(resource => resource.id === item.resource_type_id)?.name ?? "…"}</td>
        <td>{item.serial_number ?? "Без серийного номера"}</td>
        <td>{Number(item.multiplier).toLocaleString("ru-RU", { maximumFractionDigits: 6 })}</td>
        <td><StatusBadge tone={item.retired_at ? "neutral" : "success"}>{item.retired_at ? "Выведен из эксплуатации" : "Действует"}</StatusBadge></td>
      </tr>)}</tbody>
    </table></div> : <EmptyState title="Приборов нет" description="Для этого отделения приборы учёта пока не добавлены." />)}
    {meters.data && meters.data.total > 20 && <Pagination page={page} totalPages={Math.ceil(meters.data.total / 20)} total={meters.data.total} onPageChange={setPage} />}
  </section>;
}
