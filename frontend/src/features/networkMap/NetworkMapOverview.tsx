import { Search } from "lucide-react";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { FeatureCollection } from "geojson";
import { Link, useNavigate, useNavigation, useSearchParams } from "react-router";
import { useAuth } from "../auth/authContext";
import { useApiClient } from "../../shared/lib/apiContext";
import { scopedQueryKey } from "../../shared/api/queries";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { MonthInput } from "../analytics/MonthInput";
import { SelectField } from "../../shared/ui/SelectField";
import { STATUS_LABELS, STATUS_COLORS, KIND_LABELS, regionIsoForName, type MapData, type MapNode } from "./mapGeometry";
import "./network-map.css";

const Canvas = lazy(() => import("./NetworkMapCanvas"));
const NO_BRANCHES: MapNode[] = [];

async function loadMapGeometry(): Promise<FeatureCollection> {
  const response = await fetch("/geo/russia-regions.geojson");
  if (!response.ok) throw new Error("Границы недоступны");
  const geometry: FeatureCollection = await response.json();
  if (geometry?.type !== "FeatureCollection" || !Array.isArray(geometry.features)) {
    throw new Error("Некорректная геометрия карты");
  }
  return geometry;
}
const number = (value: string | null | undefined) => value == null ? "Нет оценки" : new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(Number(value));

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
  const geometryQuery = useQuery({
    queryKey: ["network-map-geometry"],
    queryFn: loadMapGeometry,
    enabled: Boolean(user) && !list,
    staleTime: Infinity,
    retry: false,
  });
  const data = mapQuery.isError ? undefined : mapQuery.data;
  const ready = Boolean(data) && !mapQuery.isPlaceholderData;
  const month = requestedMonth ?? data?.month ?? "";
  const searchQuery = useQuery({ queryKey: scopedQueryKey(scope, "network-map-search", { month, query, status, activeOnly, network }),
    queryFn: ({ signal }) => client.request<MapNode[]>({ method: "GET", path: "/network-map/search", query: { month, q: query, status: status || undefined, active_only: activeOnly, network_id: network || undefined }, signal }),
    enabled: Boolean(user && query && month), staleTime: 0 });
  const topFilters = { month: month || undefined, region_id: region || undefined, settlement_id: settlement || undefined, network_id: network || undefined, status: status || undefined, active_only: activeOnly, direction };
  const topQuery = useQuery({ queryKey: scopedQueryKey(scope, "network-map-top", topFilters),
    queryFn: ({ signal }) => client.request<MapNode[]>({ method: "GET", path: "/network-map/top", query: topFilters, signal }),
    enabled: user?.role_code === "network_owner" && Boolean(month), refetchInterval: 30_000 });
  const selected = (data?.selected?.id === branch ? data.selected : null) ?? (localSelection?.kind === "branch" && localSelection.id === branch && data?.nodes.find(n => n.id === localSelection.id) ? localSelection : null);
  const nodes = data?.nodes ?? NO_BRANCHES;
  const regionName = region ? nodes.find(node => node.region_id === region)?.region_name : undefined;
  const regionIso = outlinedIso ?? regionIsoForName(regionName ?? "");
  const navigationFilters = { month: month || undefined, region_id: region || undefined, settlement_id: settlement || undefined, network_id: network || undefined, status: status || undefined, active_only: activeOnly };
  const navigationQuery = useQuery({ queryKey: scopedQueryKey(scope, "network-map-branches", navigationFilters),
    queryFn: ({ signal }) => client.request<MapNode[]>({ method: "GET", path: "/network-map/branches", query: navigationFilters, signal }),
    enabled: user?.role_code === "network_owner" && Boolean(region && month), refetchInterval: 30_000 });
  const navigationNodes = user?.role_code === "network_owner" && region ? navigationQuery.data ?? NO_BRANCHES : nodes.every(node => node.kind === "branch") ? nodes : NO_BRANCHES;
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
  return <section className="network-map-overview" aria-label="Карта сети ОПС">
    <header className="map-page-heading"><div><div className="map-eyebrow">МОНИТОРИНГ СЕТИ</div><h1 className="page-title">{single ? "Моё отделение на карте" : user?.role_code === "engineer" ? "Карта рабочих объектов" : "Карта сети ОПС"}</h1><p className="page-subtitle">{user?.role_code === "engineer" ? "Ваши заявки и назначенные работы" : "От общего вида России — к конкретному отделению"}</p></div>
      <div className="map-heading-controls"><label>Период<MonthInput id="map-month" value={month} onChange={value => update({ month: value, map_branch: null })} /></label><div className="map-view-toggle" aria-label="Представление"><button type="button" aria-pressed={!list} onClick={() => update({ map_view: null })}>Карта</button><button type="button" aria-pressed={list} onClick={() => update({ map_view: "list" })}>Список</button></div></div>
    </header>
    {!single ? <div className="map-toolbar">
      <form className="map-search" onSubmit={event => { event.preventDefault(); submitSearch(); }}><label className="sr-only" htmlFor="map-search">Поиск региона, города, ОПС или сети</label><input id="map-search" type="search" autoComplete="off" className="field-input" value={search} maxLength={200} placeholder="Найти регион, город, номер ОПС или адрес" onChange={e => setSearch(e.target.value)} onKeyDown={e => { if (e.key === "Escape") { setSearch(""); setQuery(""); } }} /><button type="submit" className="map-search-submit" aria-label="Найти на карте" title="Найти на карте"><Search size={18} aria-hidden="true" /></button>
        {query ? <div className="map-search-results" aria-live="polite">{searchQuery.isPending ? <p>Ищем…</p> : searchQuery.isError ? <ErrorState error={searchQuery.error} onRetry={() => void searchQuery.refetch()} /> : !searchQuery.data?.length ? <p>Ничего не найдено</p> : kinds.map(kind => <div key={kind}>{searchQuery.data.some(n => n.kind === kind) ? <strong>{KIND_LABELS[kind]}</strong> : null}{searchQuery.data.filter(n => n.kind === kind).map(node => <button type="button" key={`${node.kind}-${node.id}`} onClick={() => choose(node)}>{node.name}<small>{node.address || node.region_name}{node.kind === "branch" && !node.coordinate ? " · Без координат" : ""}</small></button>)}</div>)}</div> : null}
      </form>
      <label>Состояние<SelectField value={status} onChange={e => update({ map_status: e.target.value, map_branch: null })}><option value="">Все состояния</option>{Object.entries(STATUS_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</SelectField></label>
      <label>Сеть<SelectField value={network} onChange={e => { setLocalSelection(null); update({ map_network: e.target.value, map_region: null, map_city: null, map_branch: null, map_outline: null }); }}><option value="">Все доступные сети</option>{data?.networks.map(node => <option key={node.id} value={node.id}>{node.name}</option>)}</SelectField></label>
      <label className="map-check"><input type="checkbox" checked={activeOnly} onChange={e => update({ map_active: e.target.checked ? "1" : null, map_branch: null })} />С активными заявками</label>
      <button className="text-action" onClick={() => { setLocalSelection(null); setSearch(""); update({ map_status: null, map_network: null, map_active: null, map_region: null, map_city: null, map_branch: null, map_outline: null, map_mode: null }); }}>Сбросить всё</button>
    </div> : null}
    <nav className="map-breadcrumbs" aria-label="Географическая навигация"><button onClick={resetGeo}>{single ? "Моё ОПС" : "Россия"}</button>{region ? <><span>›</span><button onClick={() => update({ map_city: null, map_branch: null })}>{nodes[0]?.region_name || "Регион"}</button></> : null}{settlement ? <><span>›</span><button onClick={() => update({ map_branch: null })}>{nodes[0]?.settlement_name || "Населённый пункт"}</button></> : null}{detail ? <><span>›</span><span>ОПС № {detail.name}</span></> : null}{region || settlement || branch || outlinedIso ? <button className="map-back" onClick={back}>← Назад</button> : null}</nav>
    {mapQuery.isPending ? <LoadingState title="Загрузка карты" description="Получаем только доступные вам объекты…" /> : mapQuery.isError ? <ErrorState error={mapQuery.error} onRetry={() => void mapQuery.refetch()} /> : null}
    {data ? <>
      <div className="map-kpis"><strong>{data.branch_count} <span>доступных ОПС</span></strong>{Object.entries(STATUS_LABELS).map(([key, label]) => <span key={key}><i style={{ background: STATUS_COLORS[key as keyof typeof STATUS_COLORS] }} />{label}: <b>{data.counts[key] ?? 0}</b></span>)}{data.is_demo ? <span className="map-demo">Синтетические данные</span> : null}</div>
      <details className="map-color-rules"><summary>Как определяется цвет</summary><p>{data.status_note}</p></details>
      {data && !nodes.length ? <EmptyState title={user?.role_code === "engineer" ? "Нет доступных рабочих вызовов" : single ? "Нет назначенного отделения" : "Нет отделений по выбранным фильтрам"} description="Проверьте назначение или сбросьте фильтры. Другие объекты недоступны." /> : null}
    </> : null}
      <div className={`map-workspace ${single || user?.role_code === "engineer" ? "map-workspace-personal" : ""}`}>
        <div className="map-main-column" aria-busy={mapQuery.isFetching}>{data && mapQuery.isFetching ? <span className="map-filter-note" role="status">Обновляем карту…</span> : null}{list ? data && <div className="map-list" aria-label="Список объектов">{nodes.map(node => <button key={node.id} onClick={() => choose(node)}><i style={{ background: STATUS_COLORS[node.status] }} /><strong>{node.name}</strong><span>{node.address || `${node.branch_count} ОПС`}</span><small>{STATUS_LABELS[node.status]}{!node.coordinate ? " · Без координат" : ""}</small></button>)}</div> : <Suspense fallback={<LoadingState title="Подготовка карты" />}><Canvas geometry={geometryQuery.data} geoError={geometryQuery.isError} onGeometryRetry={() => void geometryQuery.refetch()} navigationNodes={navigationNodes} navigationEnabled={ready && (Boolean(region) || nodes.some(node => node.kind === "branch"))} navigationLoading={navigationQuery.isFetching && !navigationQuery.data} navigationFailed={navigationQuery.isError} onNavigationRetry={() => void navigationQuery.refetch()} areaLabel={geography} ready={ready} nodes={nodes} bounds={bounds} focusKey={focusKey} selectedId={detail?.id} regionIso={regionIso} onOutlineRegion={user?.role_code === "network_owner" ? chooseOutline : undefined} countryView={user?.role_code === "network_owner" && !region && !settlement && !branch && !network} initialView={initialView} onViewportChange={view => update({ map_lat: view.lat.toFixed(5), map_lon: view.lon.toFixed(5), map_zoom: String(view.zoom) }, true)} onOpenBranch={node => navigate(`/branches/${node.id}?month=${month}`)} onSelect={choose} onZoomOut={() => { if (settlement) update({ map_city: null, map_branch: null }); else if (region) resetGeo(); }} /></Suspense>}
          {data ? <>
          <div className="map-footnote">Линии показывают схематические связи объектов, а не маршруты. Рейтинг тепла · {month}. Состояние учитывает все ресурсы и активные работы. Центры населённых пунктов помечены в карточке.{data.missing_coordinates ? ` Без координат: ${data.missing_coordinates}; доступны через поиск и список.` : ""}</div>
          <details className="map-sources"><summary>Источники геоданных</summary><a href="https://www.openstreetmap.org/copyright">© OpenStreetMap / Wambacher, ODbL</a> · <a href="https://www.geoboundaries.org/">geoBoundaries</a></details>
          {detail ? <article className="map-object-card" aria-label="Выбранное отделение"><div className="map-card-heading"><div><span className={`map-status map-status-${detail.status}`}>{STATUS_LABELS[detail.status]}</span><h2>ОПС № {detail.name}</h2></div>{!single ? <button className="text-action" onClick={() => { setLocalSelection(null); update({ map_branch: null }); }}>Закрыть</button> : null}</div><p>{detail.region_name} · {detail.settlement_name}</p><p>{detail.address}</p><div className="map-object-meta"><span>Сеть: {detail.network_name || "Не указана"}</span>{user?.role_code === "network_owner" ? <span>Место в выбранной области: {detail.rank ?? detail.ranking_reason ?? "Нет оценки"}</span> : null}<span>Индекс расхода тепла: {detail.score == null ? detail.ranking_reason || "Нет оценки" : number(detail.score) + "% к ориентиру"}</span><span>Активных заявок: {detail.active_requests}</span></div>{detail.assessment_note ? <p>{detail.assessment_note}</p> : null}<p>{detail.problems.join(" · ") || (detail.status === "unknown" ? "Для оценки состояния недостаточно фактических данных или сопоставимых отделений. Показания доступны в карточке." : "Выявленных проблем в выбранном срезе нет. Подробные показания и расчёты доступны в карточке отделения.")}</p><small>{detail.coordinate ? `${detail.coordinate.precision === "city_centroid" ? "Центр населённого пункта, не адрес ОПС" : "Координаты адреса"} · ${detail.coordinate.source}` : "Координаты не указаны"}</small><div className="state-actions"><Link className="action-button" to={`/branches/${detail.id}?month=${month}`}>Перейти в отделение</Link>{detail.request_ids.map((id, index) => <Link key={id} className="secondary-button" to={`/requests/${id}`}>Заявка {index + 1}</Link>)}</div></article> : <div className="map-selection-hint">Выберите территорию или отделение на карте, в поиске или в списке справа.</div>}
          </> : null}
        </div>
        {data && !single && user?.role_code === "network_owner" ? <aside className="map-leaderboard" aria-label="Рейтинг на карте"><div className="map-leaderboard-heading"><span className="map-eyebrow">ЭФФЕКТИВНОСТЬ</span><h2>Топ-5 отделений</h2><p>{geography} · {month} · Тепло · % к ориентиру</p></div><SelectField aria-label="Направление рейтинга" value={direction} onChange={e => update({ map_direction: e.target.value })}><option value="leaders">Лучшие показатели</option><option value="attention">Требуют внимания</option></SelectField><p className="map-filter-note">Места в выбранной области. Оценено: {nodes.reduce((sum, node) => sum + node.scored_count, 0)} из {data.branch_count} ОПС.</p><div className="map-ranking-rows">{topQuery.isPending ? <p>Загружаем топ-5…</p> : topQuery.isError ? <ErrorState error={topQuery.error} onRetry={() => void topQuery.refetch()} /> : !topQuery.data?.length ? <p>Нет отделений для рейтинга</p> : null}{topQuery.data?.slice(0, 5).map(node => <button key={node.id} className={node.id === detail?.id ? "map-rank-row selected" : "map-rank-row"} onClick={() => choose(node)}><span className="map-rank-number">{node.rank ?? "—"}</span><span className="map-rank-name"><strong>{node.name}</strong><small>{node.branch_count} ОПС · {STATUS_LABELS[node.status]}</small><small>{node.kind !== "branch" ? `Оценено: ${node.scored_count} из ${node.branch_count}` : node.ranking_reason}</small></span><span className="map-rank-score">{number(node.score)}%</span><i style={{ background: STATUS_COLORS[node.status] }} /></button>)}</div><details><summary>Как считается рейтинг</summary><p>{data.ranking_note}</p></details><a className="text-action" href="#overview-leaderboard">Общий рейтинг ниже ↓</a></aside> : null}
      </div>
  </section>;
}
