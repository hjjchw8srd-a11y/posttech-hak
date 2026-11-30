import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { Pagination } from "../../shared/ui/Pagination";
import { SelectField } from "../../shared/ui/SelectField";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge, type BadgeTone } from "../../shared/ui/StatusBadge";
import { useAuth } from "../auth/authContext";
import { fetchAllBranches } from "../branches/branchesApi";
import { formatWorkDate, PRIORITY_LABELS, REQUEST_LABELS, requestList, WORK_LABELS, type ServiceRequest } from "./workflowApi";
import "./workflow.css";

function requestTone(item: ServiceRequest, work: boolean): BadgeTone {
  if (item.data.status === "rejected") return "danger";
  if (item.data.work_status === "completed" || (!work && item.data.status === "accepted")) return "success";
  if (item.data.status === "clarification" || item.data.work_status === "waiting") return "warning";
  return "info";
}

export function ServiceRequestsPage({ work = false }: { work?: boolean }) {
  const { user } = useAuth();
  const client = useApiClient();
  const scope = { userId: user?.id ?? "", scopeRevision: user?.version ?? 0 };
  const [searchParams] = useSearchParams();
  const [branchId, setBranchId] = useState(() => searchParams.get("branch_id") ?? "");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [view, setView] = useState(work ? "active" : "all");
  const [page, setPage] = useState(1);
  const [calendar, setCalendar] = useState(false);
  const [month, setMonth] = useState(() => new Date().toISOString().slice(0, 7));
  const branches = useQuery({ queryKey: scopedQueryKey(scope, "branches", { all: true }),
    queryFn: ({ signal }) => fetchAllBranches(client, signal) });
  const filters = { branch_id: branchId || undefined, q: query || undefined, work_only: work,
    view, month: calendar ? month : undefined, limit: 20, offset: (page - 1) * 20 };
  const requests = useQuery({ queryKey: scopedQueryKey(scope, "service-requests", filters),
    queryFn: ({ signal }) => requestList(client, filters, signal), refetchInterval: 30000 });
  const tabs: readonly (readonly [string, string])[] = work ? [["active", "Активные"], ["completed", "Завершённые"]]
    : [["all", "Все"], ["pending", "На рассмотрении"], ["accepted", "Принятые"], ["closed", "Закрытые"]];
  function submitSearch(event: FormEvent) {
    event.preventDefault(); setQuery(search.trim()); setPage(1);
  }
  return <section className="workflow-page">
    <header className="feature-header"><div>
      <h1 className="page-title">{work ? "Работы" : "Заявки"}</h1>
      <p className="page-subtitle">{work ? "Ремонт и обслуживание назначенных отделений" : "Неисправности и обращения по доступным ОПС"}</p>
    </div><div className="button-row">
      {work ? <button className="secondary-button" aria-pressed={calendar} onClick={() => { setCalendar(!calendar); setPage(1); }}>{calendar ? "Список" : "Календарь"}</button>
        : <Link className="action-button" to="/requests/new">+ Создать заявку</Link>}
      {user?.role_code === "network_owner" && <Link className="secondary-button" to={work ? "/requests" : "/work-orders"}>{work ? "Заявки" : "Работы по заявкам"}</Link>}
    </div></header>
    <div className="workflow-toolbar">
      <form onSubmit={submitSearch} className="workflow-search"><label className="field-group"><span className="field-label">Поиск по ОПС или названию</span>
        <input className="field-input" type="search" value={search} maxLength={200} onChange={event => setSearch(event.target.value)} placeholder={work ? "Найти работу" : "Найти заявку"} />
      </label><button className="secondary-button">Найти</button></form>
      <label className="field-group"><span className="field-label">Отделение</span>
        <SelectField aria-label="Отделение" value={branchId} onChange={event => { setBranchId(event.target.value); setPage(1); }}>
          <option value="">{user?.role_code === "engineer" ? "Все мои ОПС" : "Все доступные ОПС"}</option>
          {branches.data?.items.map(branch => <option key={branch.id} value={branch.id}>{branch.postal_code} · {branch.address}</option>)}
        </SelectField>
      </label>
      {calendar && <label className="field-group"><span className="field-label">Месяц работ</span>
        <input className="field-input" type="month" value={month} onChange={event => { if (event.target.value) { setMonth(event.target.value); setPage(1); } }} />
      </label>}
    </div>
    <div className="tab-row" role="tablist" aria-label={work ? "Статусы работ" : "Статусы заявок"}>
      {tabs.map(([key, label]) => <button role="tab" aria-selected={view === key} key={key}
        className={view === key ? "tab-button tab-button-active" : "tab-button"} onClick={() => { setView(key); setPage(1); }}>{label}</button>)}
    </div>
    {branches.isError && <ErrorState error={branches.error} onRetry={() => void branches.refetch()} />}
    {requests.isPending && <LoadingState title={work ? "Загружаем работы" : "Загружаем заявки"} />}
    {requests.isError && <ErrorState error={requests.error} onRetry={() => void requests.refetch()} />}
    {requests.data && (requests.data.items.length ? <>
      <div className="surface-card workflow-list">
        {requests.data.items.map(item => {
          const branch = branches.data?.items.find(value => value.id === item.branch_id);
          const state = item.data.work_status === "completed" ? "Завершена" : work && item.data.work_status ? WORK_LABELS[item.data.work_status] : REQUEST_LABELS[item.data.status];
          const href = `${work ? "/work-orders" : "/requests"}/${item.id}`;
          const overdue = work && item.data.work_status !== "completed" && item.data.due_at && new Date(item.data.due_at) < new Date();
          return <article key={item.id} className="workflow-row">
            <div className="workflow-row-main"><Link to={href} className="workflow-title">{item.title}</Link>
              <p className="meta-note">ОПС {branch?.postal_code ?? "…"} · {work ? formatWorkDate(item.data.due_at) : new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium" }).format(new Date(item.created_at))}</p>
              {item.data.priority !== "normal" && <StatusBadge tone={item.data.priority === "emergency" ? "danger" : "warning"}>{PRIORITY_LABELS[item.data.priority]}</StatusBadge>}
              {overdue && <StatusBadge tone="danger">Срок прошёл</StatusBadge>}
              {!work && item.data.task_id && <Link className="text-action workflow-linked" to={`/work-orders/${item.id}`}>Создана работа · Открыть →</Link>}
            </div>
            <StatusBadge tone={requestTone(item, work)}>{state}</StatusBadge>
            <Link to={href} className="secondary-button">{work && item.data.work_status === "in_progress" ? "Продолжить →" : "Открыть →"}</Link>
          </article>;
        })}
      </div>
      {requests.data.total > 20 && <Pagination page={page} totalPages={Math.ceil(requests.data.total / 20)} total={requests.data.total} onPageChange={setPage} />}
    </> : <EmptyState title={work ? "Работ пока нет" : "Заявок пока нет"}
      description={work ? "После принятия заявки руководителем здесь появится назначенная работа." : "Создайте заявку или измените фильтры."} />)}
  </section>;
}
