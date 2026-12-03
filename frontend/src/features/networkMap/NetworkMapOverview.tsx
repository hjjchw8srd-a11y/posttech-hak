import { Search } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useNavigation, useSearchParams } from "react-router";
import { useAuth } from "../auth/authContext";
import { useApiClient } from "../../shared/lib/apiContext";
import { scopedQueryKey } from "../../shared/api/queries";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { formatCurrencyValue, formatMetricOrMissing, UNIT_LABELS } from "../analytics/analyticsApi";
import { MonthInput } from "../analytics/MonthInput";
import { SelectField } from "../../shared/ui/SelectField";
import { STATUS_LABELS, STATUS_COLORS, KIND_LABELS, regionIsoForName, type MapData, type MapNode } from "./mapGeometry";
import "./network-map.css";

const Canvas = lazy(() => import("./NetworkMapCanvas"));
const NO_BRANCHES: MapNode[] = [];
const number = (value: string | null | undefined) => value == null ? "Нет оценки" : new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(Number(value));

function OverviewSummary({ data, employeeBranchId }: { data: MapData; employeeBranchId?: string | null }) {
  return <div className="network-summary">
    {data.usage ? <section className="network-summary-section" aria-labelledby="map-consumption-heading">
      <h2 id="map-consumption-heading">Расходы за месяц</h2>
      <strong className="network-summary-value">
        {data.usage.known_cost_rub === null ? "Нет данных" : formatCurrencyValue(data.usage.known_cost_rub)}
      </strong>
      {data.usage.partial_cost ? <p className="meta-note">Подтверждена часть начислений.</p> : null}
      {data.usage.resources.length ? <dl className="network-summary-resources">
        {data.usage.resources.map(resource => <div key={resource.resource_id}>
          <dt>{resource.name}</dt>
          <dd>{formatMetricOrMissing(resource.quantity, UNIT_LABELS[resource.unit])}
            {resource.partial ? <small>Частичные данные</small> : null}
          </dd>
        </div>)}
      </dl> : null}
      {employeeBranchId ? <Link className="table-link" to={`/analytics?month=${data.month}&branch_id=${employeeBranchId}&tab=consumption`}>
        Потребление и ориентир моего ОПС
      </Link> : null}
    </section> : null}
    <section className="network-summary-section" aria-labelledby="map-issues-heading">
      <h2 id="map-issues-heading">Основные проблемы</h2>
      {data.issues?.length ? <ul className="network-summary-issues">
        {data.issues.map(node => <li key={node.id}>
          <Link className="table-link" to={`/branches/${node.id}?month=${data.month}`}>ОПС {node.name}</Link>
          <span>{node.problems[0]}</span>
        </li>)}
      </ul> : <p className="meta-note">{data.counts.unknown
        ? "По части ОПС недостаточно данных для оценки."
        : "Срочных проблем нет."}</p>}
    </section>
  </div>;
}

export function NetworkMapOverview() {
  const { user } = useAuth();
  const client = useApiClient();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const navigation = useNavigation();
  const currentParams = useRef(params);
  useEffect(() => { currentParams.current = params; }, [params]);
  useEffect(() => {
    if (!params.has("map_region") && !params.has("map_city")) return;
    const next = new URLSearchParams(params);
    if (params.get("map_region") && !params.has("region_id")) next.set("region_id", params.get("map_region")!);
    if (params.get("map_city") && !params.has("settlement_id")) next.set("settlement_id", params.get("map_city")!);
    next.delete("map_region"); next.delete("map_city"); currentParams.current = next;
    setParams(next, { replace: true });
  }, [params, setParams]);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [localSelection, setLocalSelection] = useState<MapNode | null>(null);
  useEffect(() => { const timer = setTimeout(() => setQuery(search.trim()), 250); return () => clearTimeout(timer); }, [search]);
  const requestedMonth = params.get("month") || undefined;
  const region = params.get("region_id") || params.get("map_region") || "";
  const outlinedIso = params.get("map_outline");
  const settlement = params.get("settlement_id") || params.get("map_city") || "";
  const branch = params.get("map_branch") || "";
  const network = params.get("map_network") || "";
  const status = params.get("map_status") || "";
  const activeOnly = params.get("map_active") === "1";
  const mode = params.get("map_mode") || "geography";
  const list = params.get("map_view") === "list";
  const direction = params.get("map_direction") || "leaders";
  const scope = { userId: user?.id ?? "", scopeRevision: user?.version ?? 0 };
  const update = (values: Record<string, string | null | undefined>, replace = false) => {
    if (window.location.pathname !== "/" ||
        (navigation.location && navigation.location.pathname !== "/")) return;
    const next = new URLSearchParams(currentParams.current);
    for (const [key, value] of Object.entries(values)) { const canonical = key === "map_region" ? "region_id" : key === "map_city" ? "settlement_id" : key; if (canonical !== key) next.delete(key); if (value) next.set(canonical, value); else next.delete(canonical); }
    if (next.toString() === currentParams.current.toString()) return;
    currentParams.current = next;
    setParams(next, { replace });
  };
  const filters = { month: requestedMonth, region_id: region || undefined, settlement_id: settlement || undefined,
    branch_id: branch || undefined, network_id: network || undefined, status: status || undefined,
    active_only: activeOnly, direction, mode };
  const mapQuery = useQuery({ queryKey: scopedQueryKey(scope, "network-map", filters),
    queryFn: ({ signal }) => client.request<MapData>({ method: "GET", path: "/network-map", query: filters, signal }),
    enabled: Boolean(user), refetchInterval: 30_000,
    placeholderData: (previous, previousQuery) => previousQuery?.queryKey[0] === user?.id && previousQuery?.queryKey[1] === user?.version ? previous : undefined });
  const data = mapQuery.data;
  const month = requestedMonth ?? data?.month ?? "";
  const searchQuery = useQuery({ queryKey: scopedQueryKey(scope, "network-map-search", { month, query, status, activeOnly, network }),
    queryFn: ({ signal }) => client.request<MapNode[]>({ method: "GET", path: "/network-map/search", query: { month, q: query, status: status || undefined, active_only: activeOnly, network_id: network || undefined }, signal }),
    enabled: Boolean(user && query && month), staleTime: 0 });
  const selected = (data?.selected?.id === branch ? data.selected : null) ?? (localSelection?.kind === "branch" && localSelection.id === branch && data?.nodes.find(n => n.id === localSelection.id) ? localSelection : null);
  const nodes = useMemo(() => data?.nodes ?? [], [data?.nodes]);
  const regionName = region ? nodes.find(node => node.region_id === region)?.region_name : undefined;
  const regionIso = outlinedIso ?? regionIsoForName(regionName ?? "");
  const navigationFilters = { month: month || undefined, region_id: region || undefined, settlement_id: settlement || undefined, network_id: network || undefined, status: status || undefined, active_only: activeOnly };
  const needsNavigation = user?.role_code === "network_owner" && Boolean(region && month) && !settlement && !list;
  const navigationQuery = useQuery({ queryKey: scopedQueryKey(scope, "network-map-branches", navigationFilters),
    queryFn: ({ signal }) => client.request<MapNode[]>({ method: "GET", path: "/network-map/branches", query: navigationFilters, signal }),
    enabled: needsNavigation, refetchInterval: 30_000 });
  const navigationNodes = needsNavigation ? navigationQuery.data ?? NO_BRANCHES : nodes.every(node => node.kind === "branch") ? nodes : NO_BRANCHES;
  const single = user?.role_code === "employee";
  const choose = (node: MapNode) => {
    setSearch(""); setQuery(""); setLocalSelection(node);
    const iso = regionIsoForName(node.region_name || node.name);
    if (node.kind === "region") update({ map_region: node.id, map_city: null, map_branch: null, map_outline: iso, map_mode: "geography" });
    if (node.kind === "settlement") update({ map_region: node.region_id, map_city: node.id, map_branch: null, map_outline: iso, map_mode: "geography" });
    if (node.kind === "branch") {
      const owner = user?.role_code === "network_owner";
      update({ map_region: owner ? node.region_id : null, map_city: owner ? node.settlement_id : null, map_branch: node.id, map_outline: owner ? iso : null, map_mode: "geography" });
    }
    if (node.kind === "network") update({ map_network: node.id, map_region: null, map_city: null, map_branch: null, map_outline: null, map_mode: "geography" });
  };
  const resetGeo = () => { setLocalSelection(null); update({ map_region: null, map_city: null, map_branch: null, map_outline: null }); };
  const chooseOutline = (iso: string) => {
    setLocalSelection(null);
    update({ map_region: null, map_city: null, map_branch: null, map_outline: iso });
  };
  const back = () => {
    setLocalSelection(null);
    if (branch) update({ map_branch: null });
    else if (settlement) update({ map_city: null, map_branch: null });
    else resetGeo();
  };
  const detail = selected ?? (single && nodes.length === 1 ? nodes[0] : null);
  const bounds = detail?.coordinate ? [[detail.coordinate.latitude, detail.coordinate.longitude < 0 ? detail.coordinate.longitude + 360 : detail.coordinate.longitude], [detail.coordinate.latitude, detail.coordinate.longitude < 0 ? detail.coordinate.longitude + 360 : detail.coordinate.longitude]] : data?.bounds ?? [];
  const focusKey = `${region}:${settlement}:${branch}:${network}:${single}:${status}:${activeOnly}`;
  const lat = Number(params.get("map_lat")), lon = Number(params.get("map_lon")), zoom = Number(params.get("map_zoom"));
  const initialView = params.has("map_lat") && Number.isFinite(lat) && Math.abs(lat) <= 85 && Number.isFinite(lon) && Math.abs(lon) <= 540 && zoom >= 1 && zoom <= 18 ? { lat, lon, zoom } : undefined;
  const geography = settlement ? nodes[0]?.settlement_name || localSelection?.name || "Населённый пункт" : region ? nodes[0]?.region_name || localSelection?.name || "Регион" : "Россия";
  const submitSearch = () => {
    const text = search.trim(); setQuery(text);
    if (query === text && searchQuery.data?.length) {
      const exact = searchQuery.data.filter(node => node.name.toLocaleLowerCase("ru") === text.toLocaleLowerCase("ru"));
      const target = exact.length === 1 ? exact[0] : searchQuery.data.length === 1 ? searchQuery.data[0] : undefined;
      if (target) choose(target);
    }
  };
  const kinds = ["region", "settlement", "branch", "network"] as const;
  const engineer = user?.role_code === "engineer";
  const owner = user?.role_code === "network_owner";
  const emptyTitle = engineer && !user.branch_ids.length
    ? "Нет назначенных ОПС"
    : "Нет отделений по выбранным фильтрам";

  return <section className="network-map-overview" aria-label="Карта сети ОПС">
    <header className="map-page-heading">
      <h1 className="page-title">{single ? "Моё отделение на карте" : engineer ? "Карта рабочих объектов" : "Карта сети ОПС"}</h1>
      <div className="map-heading-controls">
        <label>Период<MonthInput id="map-month" value={month} onChange={value => update({ month: value, map_branch: null })} /></label>
        <div className="map-view-toggle" aria-label="Представление">
          <button type="button" aria-pressed={!list} onClick={() => update({ map_view: null })}>Карта</button>
          <button type="button" aria-pressed={list} onClick={() => update({ map_view: "list" })}>Список</button>
        </div>
      </div>
    </header>

    {data && !mapQuery.isError ? <OverviewSummary data={data} employeeBranchId={single ? user.primary_branch_id : null} /> : null}
    {!single ? <div className="map-toolbar">
      <form className="map-search" onSubmit={event => { event.preventDefault(); submitSearch(); }}>
        <label className="sr-only" htmlFor="map-search">Поиск региона, города, ОПС или сети</label>
        <input id="map-search" type="search" autoComplete="off" className="field-input" value={search}
          maxLength={200} placeholder="Найти регион, город, номер ОПС или адрес"
          onChange={event => setSearch(event.target.value)}
          onKeyDown={event => { if (event.key === "Escape") { setSearch(""); setQuery(""); } }} />
        <button type="submit" className="map-search-submit" aria-label="Найти на карте" title="Найти на карте">
          <Search size={18} aria-hidden="true" />
        </button>
        {query ? <div className="map-search-results" aria-live="polite">
          {searchQuery.isPending ? <p>Ищем…</p>
            : searchQuery.isError ? <ErrorState error={searchQuery.error} onRetry={() => void searchQuery.refetch()} />
            : !searchQuery.data?.length ? <p>Ничего не найдено</p>
            : kinds.map(kind => {
              const matches = searchQuery.data.filter(node => node.kind === kind);
              return matches.length ? <div key={kind}>
                <strong>{KIND_LABELS[kind]}</strong>
                {matches.map(node => <button type="button" key={node.id} onClick={() => choose(node)}>
                  {node.name}<small>{node.address || node.region_name}{node.kind === "branch" && !node.coordinate ? " · Без координат" : ""}</small>
                </button>)}
              </div> : null;
            })}
        </div> : null}
      </form>
      <label>Состояние<SelectField value={status} onChange={e => update({ map_status: e.target.value, map_branch: null })}>
        <option value="">Все состояния</option>
        {Object.entries(STATUS_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </SelectField></label>
      <label>Сеть<SelectField value={network} onChange={e => {
        setLocalSelection(null);
        update({ map_network: e.target.value, map_region: null, map_city: null, map_branch: null, map_outline: null });
      }}>
        <option value="">Все доступные сети</option>
        {data?.networks.map(node => <option key={node.id} value={node.id}>{node.name}</option>)}
      </SelectField></label>
      <label className="map-check">
        <input type="checkbox" checked={activeOnly} onChange={e => update({ map_active: e.target.checked ? "1" : null, map_branch: null })} />
        С активными заявками
      </label>
      <button className="text-action" type="button" onClick={() => {
        setLocalSelection(null);
        setSearch("");
        update({ map_status: null, map_network: null, map_active: null, map_region: null, map_city: null, map_branch: null, map_outline: null, map_mode: null });
      }}>Сбросить всё</button>
    </div> : null}

    <nav className="map-breadcrumbs" aria-label="Географическая навигация">
      <button type="button" onClick={resetGeo}>{single ? "Моё ОПС" : engineer ? "Мои ОПС" : "Россия"}</button>
      {region ? <><span>›</span><button type="button" onClick={() => update({ map_city: null, map_branch: null })}>{nodes[0]?.region_name || "Регион"}</button></> : null}
      {settlement ? <><span>›</span><button type="button" onClick={() => update({ map_branch: null })}>{nodes[0]?.settlement_name || "Населённый пункт"}</button></> : null}
      {detail ? <><span>›</span><span>ОПС № {detail.name}</span></> : null}
      {region || settlement || branch || outlinedIso ? <button type="button" className="map-back" onClick={back}>← Назад</button> : null}
    </nav>

    {mapQuery.isError ? <ErrorState error={mapQuery.error} onRetry={() => void mapQuery.refetch()} /> : <>
      {data ? <div className="map-kpis">
        <strong>{data.branch_count} <span>доступных ОПС</span></strong>
        {Object.entries(STATUS_LABELS).map(([key, label]) => <span key={key}>
          <i style={{ background: STATUS_COLORS[key as keyof typeof STATUS_COLORS] }} />{label}: <b>{data.counts[key] ?? 0}</b>
        </span>)}
        {data.is_demo ? <span className="map-demo">Синтетические данные</span> : null}
      </div> : null}
      <div className="map-main-column" aria-busy={mapQuery.isFetching}>
        {mapQuery.isFetching ? <p className="map-filter-note" role="status">{data ? "Обновляем карту…" : "Загрузка карты…"}</p> : null}
        {data && !nodes.length ? <EmptyState title={single ? "Нет назначенного отделения" : emptyTitle}
          description={engineer && !user.branch_ids.length ? "Проверьте назначение ОПС." : "Проверьте выбранные фильтры."} />
          : list ? data ? <div className="map-list" aria-label="Список объектов">
            {nodes.map(node => <button type="button" key={node.id} onClick={() => choose(node)}>
              <i style={{ background: STATUS_COLORS[node.status] }} /><strong>{node.name}</strong>
              <span>{node.address || `${node.branch_count} ОПС`}</span>
              <small>{STATUS_LABELS[node.status]}{!node.coordinate ? " · Без координат" : ""}</small>
            </button>)}
          </div> : <LoadingState title="Загрузка объектов" />
          : <Suspense fallback={<div className="network-map-stage"><div className="network-map-canvas"><LoadingState title="Подготовка карты" /></div></div>}>
            <Canvas navigationNodes={navigationNodes}
              navigationEnabled={Boolean(region) || nodes.some(node => node.kind === "branch")}
              navigationLoading={navigationQuery.isFetching && !navigationQuery.data}
              navigationFailed={navigationQuery.isError} onNavigationRetry={() => void navigationQuery.refetch()}
              areaLabel={geography} ready={Boolean(data) && !mapQuery.isPlaceholderData}
              nodes={nodes} bounds={bounds} focusKey={focusKey} selectedId={detail?.id} regionIso={regionIso}
              onOutlineRegion={owner ? chooseOutline : undefined}
              countryView={owner && !region && !settlement && !branch && !network}
              initialView={initialView}
              onViewportChange={view => update({ map_lat: view.lat.toFixed(5), map_lon: view.lon.toFixed(5), map_zoom: String(view.zoom) }, true)}
              onOpenBranch={node => navigate(`/branches/${node.id}?month=${month}`)}
              onSelect={choose}
              onZoomOut={() => { if (settlement) update({ map_city: null, map_branch: null }); else if (region) resetGeo(); }} />
          </Suspense>}
        {data ? <div className="map-notes">
          <details className="map-color-rules">
            <summary>Как определяется цвет</summary>
            <p>{data.status_note}</p>
          </details>
          <details className="map-sources">
            <summary>Источники геоданных</summary>
            <p>Линии показывают схематические связи объектов. Центры населённых пунктов указаны в карточках.</p>
            <a href="https://www.openstreetmap.org/copyright">© OpenStreetMap / Wambacher, ODbL</a> · <a href="https://www.geoboundaries.org/">geoBoundaries</a>
          </details>
          {data.missing_coordinates ? <p className="meta-note">Без координат: {data.missing_coordinates}. Эти ОПС доступны в поиске и списке.</p> : null}
        </div> : null}
        {detail ? <article className="map-object-card" aria-label="Выбранное отделение">
          <div className="map-card-heading">
            <div>
              <span className={`map-status map-status-${detail.status}`}>{STATUS_LABELS[detail.status]}</span>
              <h2>ОПС № {detail.name}</h2>
            </div>
            {!single ? <button type="button" className="text-action" onClick={() => {
              setLocalSelection(null);
              update({ map_branch: null });
            }}>Закрыть</button> : null}
          </div>
          <p>{detail.region_name} · {detail.settlement_name}</p>
          <p>{detail.address}</p>
          <div className="map-object-meta">
            <span>Сеть: {detail.network_name || "Не указана"}</span>
            {owner ? <span>Место в выбранной области: {detail.rank ?? detail.ranking_reason ?? "Нет оценки"}</span> : null}
            <span>Индекс расхода тепла: {detail.score == null ? detail.ranking_reason || "Нет оценки" : number(detail.score) + "% к ориентиру"}</span>
            <span>Активных заявок: {detail.active_requests}</span>
          </div>
          {detail.assessment_note ? <p>{detail.assessment_note}</p> : null}
          <p>{detail.problems.join(" · ") || (detail.status === "unknown"
            ? "Для оценки нужны фактические данные и сопоставимые отделения."
            : "Выявленных проблем в выбранном срезе нет.")}</p>
          <small>{detail.coordinate ? `${detail.coordinate.precision === "city_centroid" ? "Центр населённого пункта" : "Координаты адреса"} · ${detail.coordinate.source}` : "Координаты не указаны"}</small>
          <div className="state-actions">
            <Link className="action-button" to={`/branches/${detail.id}?month=${month}`}>Перейти в отделение</Link>
            {detail.request_ids.map((id, index) => <Link key={id} className="secondary-button" to={`/requests/${id}`}>Заявка {index + 1}</Link>)}
          </div>
        </article> : null}
      </div>
    </>}
  </section>;
}
