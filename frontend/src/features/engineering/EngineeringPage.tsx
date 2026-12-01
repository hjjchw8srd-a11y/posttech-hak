import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { previousMonth } from "../../shared/lib/format";
import { Pagination } from "../../shared/ui/Pagination";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { MonthInput } from "../analytics/MonthInput";
import { fetchBranchDetail } from "../branches/branchesApi";
import { ClosurePanel } from "./ClosurePanel";
import { DiagnosticsPanel } from "./DiagnosticsPanel";
import {
  type BranchList, type Diagnosis, type Plan, type PlanInput, type Resource,
  createPlanDraft, currentMonth, RESOURCE_NAMES, useEngineeringClient,
} from "./engineeringApi";
import { ImprovementsPanel } from "./ImprovementsPanel";
import { MeasuresPanel } from "./MeasuresPanel";
import { MonitoringPanel } from "./MonitoringPanel";
import { PlansPanel } from "./PlansPanel";
import "./engineering.css";

const VIEWS = [
  ["diagnostics", "Диагностика"], ["improvements", "Улучшение ОПС"], ["measures", "Каталог и расчёт"], ["plans", "Планы"],
  ["monitor", "Мониторинг"], ["closure", "Решения по сети"],
] as const;
type View = typeof VIEWS[number][0];
const PAGE_SIZE = 12;

export function EngineeringPage() {
  const { branchId } = useParams();
  const [params, setParams] = useSearchParams();
  const { user, client, key } = useEngineeringClient();
  const [filter, setFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const owner = user?.role_code === "network_owner";
  const engineer = user?.role_code === "engineer";
  const views = VIEWS.filter(([id]) => (id !== "closure" || owner) && (id !== "improvements" || engineer));
  const list = useQuery({
    queryKey: key("engineering-branches", { filter, offset }),
    queryFn: ({ signal }) => client.request<BranchList>({
      method: "GET", path: "/engineering/branches", query: { q: filter, offset, limit: PAGE_SIZE }, signal,
    }),
  });
  const selected = list.data?.items.find(branch => branch.id === branchId);
  const passport = useQuery({
    queryKey: key("branch-detail", { branchId }),
    enabled: Boolean(branchId && (params.get("incident") || (!selected && !list.isPending))),
    queryFn: ({ signal }) => fetchBranchDetail(client, branchId ?? "", signal),
  });
  const branchIdentity = selected ?? passport.data?.branch;
  const fromUrl = params.get("month");
  const validMonth = fromUrl && /^\d{4}-(0[1-9]|1[0-2])$/.test(fromUrl) ? fromUrl : null;
  const tab = views.find(([id]) => id === params.get("tab"))?.[0] ?? "diagnostics";
  const eventTime = new Date(params.get("observedAt") ?? "");
  const incidentMonth = tab === "monitor" && !Number.isNaN(eventTime.getTime())
    ? currentMonth(eventTime, passport.data?.branch.timezone) : null;
  const month = incidentMonth ?? validMonth
    ?? (tab === "monitor" ? currentMonth() : selected?.latest_month || previousMonth());
  const diagnosis = useQuery({
    queryKey: key("engineering-diagnosis", { branchId, month }),
    enabled: Boolean(branchId),
    queryFn: ({ signal }) => client.request<Diagnosis>({
      method: "GET", path: `/engineering/branches/${branchId}/diagnosis`, query: { month }, signal,
    }),
  });

  function select(view: View, period?: string, resource?: Resource) {
    const next = new URLSearchParams();
    if (view !== "diagnostics") next.set("tab", view);
    if (period) next.set("month", period);
    if (resource) next.set("resource", resource);
    setParams(next);
  }

  return <section className="page-section engineering-page">
    <header className="eng-heading">
      <div>
        <h1 className="page-title">Техническое состояние</h1>
        {branchIdentity ? <Link className="text-action" to={`/branches/${branchIdentity.id}`}>
          ОПС {branchIdentity.postal_code} · {branchIdentity.address}
        </Link> : <p className="page-subtitle">Отделения, оборудование и работы</p>}
      </div>
      {branchId && <div className="eng-month">
        <label className="field-label" htmlFor="engineering-month">Период</label>
        <MonthInput id="engineering-month" value={month} onChange={value => select(tab, value)} min="1970-01" max="2199-12" />
        {(tab === "diagnostics" || tab === "improvements") && diagnosis.data?.latest_month && diagnosis.data.latest_month !== month && (
          <button type="button" className="secondary-button" onClick={() => select(tab, diagnosis.data?.latest_month ?? undefined)}>
            Последние данные · {diagnosis.data.latest_month}
          </button>
        )}
      </div>}
    </header>
    <div className={branchId ? "eng-split" : "eng-split eng-landing"}>
      <aside className="eng-rail" aria-label="Доступные отделения">
        <label className="field-group">
          <span className="field-label">Найти ОПС</span>
          <input className="field-input" type="search" placeholder="Индекс или адрес" value={filter}
            onChange={event => { setFilter(event.target.value); setOffset(0); }} />
        </label>
        {list.isPending && <LoadingState title="Загружаем отделения" />}
        {list.isError && <ErrorState error={list.error} onRetry={() => void list.refetch()} />}
        {list.data?.items.length === 0 && <p className="page-subtitle">
          {filter ? "По этому запросу отделений нет." : "Владелец сети пока не назначил вам ОПС."}
        </p>}
        <nav className="eng-branch-list" aria-label="Выбрать ОПС">{list.data?.items.map(branch => (
          <Link className="eng-branch" key={branch.id} to={`/engineering/${branch.id}${tab === "improvements" ? "?tab=improvements" : ""}`}
            aria-current={branch.id === branchId ? "page" : undefined}>
            <span className="eng-branch-title">ОПС {branch.postal_code}<ChevronRight size={16} aria-hidden="true" /></span>
            <span>{branch.address}</span>
            <small>{branch.latest_month ? `Данные за ${branch.latest_month}` : "Ожидаются показания"}
              {branch.work_count > 0 && ` · Работы ${branch.work_count}`}</small>
            {branch.overdue_count > 0 && <StatusBadge tone="danger">Просрочено {branch.overdue_count}</StatusBadge>}
            {!branch.overdue_count && branch.declining.length > 0 &&
              <StatusBadge tone="warning">Осмотр · {branch.declining.map(k => RESOURCE_NAMES[k]).join(", ")}</StatusBadge>}
          </Link>
        ))}</nav>
        {list.data && list.data.total > PAGE_SIZE && <Pagination
          page={offset / PAGE_SIZE + 1} totalPages={Math.ceil(list.data.total / PAGE_SIZE)}
          total={list.data.total} onPageChange={page => setOffset((page - 1) * PAGE_SIZE)}
        />}
      </aside>

      {branchId ? <div className="eng-main">
        <nav className="eng-tabs" aria-label="Разделы технического состояния">
          {views.map(([id, label]) => (
            <button type="button" className="eng-tab" key={id} aria-current={tab === id ? "page" : undefined}
              onClick={() => select(id, id === "monitor" || tab === "monitor" ? undefined : month)}>
              {owner && id === "measures" ? "Улучшения" : label}
            </button>
          ))}
        </nav>
        {diagnosis.isPending && <LoadingState title="Загружаем данные ОПС" />}
        {diagnosis.isError && <ErrorState error={diagnosis.error} onRetry={() => void diagnosis.refetch()} />}
        {diagnosis.data && <EngineeringWorkspace key={branchId} branchId={branchId} tab={tab} month={month}
          data={diagnosis.data} owner={owner} engineer={engineer} params={params} select={select} />}
      </div> : <EmptyState title="Выберите отделение" description="Откройте расход, осмотры, планы и сигналы оборудования выбранного ОПС." />}
    </div>
  </section>;
}

function EngineeringWorkspace({ branchId, tab, month, data, owner, engineer, params, select }: {
  branchId: string; tab: View; month: string; data: Diagnosis; owner: boolean; engineer: boolean; params: URLSearchParams;
  select: (view: View, period?: string, resource?: Resource) => void;
}) {
  const [draft, setDraft] = useState<PlanInput | null>(null);
  const [editing, setEditing] = useState<Plan | null>(null);
  const [suggestedTarget, setSuggestedTarget] = useState<{ id?: string; title: string }>();
  const draftBlocked = draft != null && (draft.assessment_month !== month || draft.estimate.measures.length >= 20);
  if (tab === "improvements") return <ImprovementsPanel branchId={branchId} month={month} data={data}
    resource={params.get("resource")} budget={draft?.assessment_month === month ? draft.estimate.budget_limit_rub : undefined}
    draftBlocked={draftBlocked}
    onResource={resource => select("improvements", month, resource)}
    onCatalog={() => select("measures", month)}
    onAdd={(measure, startMonth) => {
      if (draftBlocked) return;
      const state = draft ?? createPlanDraft(month, suggestedTarget);
      setDraft({ ...state, estimate: {
        ...state.estimate,
        start_month: draft ? state.estimate.start_month : startMonth,
        measures: [...state.estimate.measures, measure],
      } });
      setSuggestedTarget(undefined);
      select("measures", month);
    }} />;
  if (tab === "measures") return <MeasuresPanel branchId={branchId} month={month} data={data}
    draft={draft} setDraft={setDraft} editing={editing} proposal={suggestedTarget}
    onPlanSaved={() => { setEditing(null); setDraft(null); select("plans", month); }} />;
  if (tab === "plans") return <PlansPanel branchId={branchId} onEdit={plan => {
    setSuggestedTarget(undefined);
    setEditing(plan);
    setDraft(plan.plan);
    select("measures", month);
  }} />;
  if (tab === "monitor") return <MonitoringPanel key={params.get("incident") ?? "overview"} branchId={branchId} month={month} data={data}
    highlighted={params.get("incident")} resource={params.get("resource") as Resource | null}
    owner={owner} onLive={() => select("monitor", currentMonth())} />;
  if (tab === "closure") return <ClosurePanel branchId={branchId} month={month} />;
  return <DiagnosticsPanel branchId={branchId} month={month} data={data}
    onMonitor={resource => select("monitor", month, resource)}
    onImprovements={engineer ? resource => select("improvements", month, resource) : undefined}
    onMaintenance={proposal => {
      if (draft && draft.estimate.measures.length < 20) {
        setDraft({ ...draft, estimate: { ...draft.estimate, measures: [...draft.estimate.measures, {
          action: "maintain", equipment_id: proposal.id, target: proposal.title.slice(0, 100),
          reason: proposal.title, quantity: 1,
        }] } });
      } else {
        setSuggestedTarget(proposal);
      }
      select("measures", month);
    }} />;
}
