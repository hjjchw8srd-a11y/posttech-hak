import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ArrowRight, Cable, PanelsTopLeft, RefreshCw, ShieldCheck } from "lucide-react";
import { useDeferredValue, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import {
  CartesianGrid, Legend, Line, LineChart, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

import type { components } from "../../shared/api/schema";
import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { SearchableSelect, type SearchOption } from "../../shared/ui/SearchableSelect";
import { SelectField } from "../../shared/ui/SelectField";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge, type BadgeTone } from "../../shared/ui/StatusBadge";
import { useAuth } from "../auth/authContext";
import { fetchBranches } from "../branches/branchesApi";
import type { Incident, TelemetryNotices } from "./engineeringApi";
import "./engineering.css";
import "./zont-monitoring.css";

type Schemas = components["schemas"];
type Overview = Schemas["MonitorOverview"];
type Device = Schemas["MonitorDeviceView"];
type History = Schemas["MonitorHistory"];
type Scenario = Schemas["DemoCommand"]["scenario"];
const STATUS: Record<Device["status"], string> = {
  normal: "В норме", warning: "Замечания", critical: "Критическое событие", unknown: "Недостаточно данных",
};
const CONNECTION: Record<Device["connection"], string> = {
  connected: "На связи", offline: "Нет свежих данных", unknown: "Ожидание показаний", api_error: "Ошибка API ZONT",
};
const TONE: Record<Device["status"], BadgeTone> = {
  normal: "success", warning: "warning", critical: "danger", unknown: "neutral",
};
const METRICS: Record<string, string> = {
  room_c: "Температура помещения", outside_c: "Наружная температура", supply_c: "Температура подачи",
  return_c: "Температура обратки", target_c: "Заданная температура", voltage: "Напряжение",
  boiler_error: "Признак ошибки котла", burner_running: "Работа горелки", gas_total: "Газ: суточный расход",
  temperature: "Температурный датчик", connection: "Свежесть данных", heating_active: "Активность выхода термостата",
};
const DEMO: readonly [Scenario, string][] = [
  ["normal", "Нормальная работа"], ["gas", "Симулировать повышенный расход"],
  ["cold", "Симулировать падение температуры"], ["offline", "Симулировать потерю связи"],
  ["restore", "Восстановить нормальную работу"], ["reset", "Сбросить демонстрацию"],
];
const date = (value?: string | null) => value ? new Date(value).toLocaleString("ru-RU") : "Данные не получены";
const num = (value?: number | null) => value == null ? "Нет данных" : new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(value);
const ALL_EQUIPMENT_BRANCHES: SearchOption = { value: "", label: "Все доступные ОПС" };
const EQUIPMENT_BRANCH_PAGE_SIZE = 50;

export function ZontMonitoringPage() {
  const client = useApiClient();
  const cache = useQueryClient();
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const [query, setQuery] = useState("");
  const [equipmentBranch, setEquipmentBranch] = useState("");
  const [status, setStatus] = useState("");
  const [kind, setKind] = useState("");
  const [anomalous, setAnomalous] = useState(false);
  const [demoBranch, setDemoBranch] = useState("");
  const [branchSearch, setBranchSearch] = useState("");
  const branchQuery = useDeferredValue(branchSearch.trim());
  const equipmentRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const scope = { userId: user!.id, scopeRevision: user!.version };
  const key = (name: string) => scopedQueryKey(scope, name);
  const overview = useQuery({ queryKey: key("zont-monitoring"),
    queryFn: ({ signal }) => client.request<Overview>({ method: "GET", path: "/monitoring", signal }),
    refetchInterval: 10000 });
  const notices = useQuery({ queryKey: key("zont-incidents"),
    queryFn: ({ signal }) => client.request<TelemetryNotices>({ method: "GET", path: "/monitoring/incidents", signal }),
    refetchInterval: 10000 });
  const branches = useQuery({ queryKey: scopedQueryKey(scope, "engineering-branches-monitoring", branchQuery),
    queryFn: ({ signal }) => client.request<Schemas["EngineeringBranchList"]>({ method: "GET", path: "/engineering/branches", query: { limit: 50, q: branchQuery }, signal }) });
  const selected = params.get("device") ?? "";
  const picked = overview.data?.devices.find(d => d.id === selected);
  const currentBranchDevice = picked ?? overview.data?.devices[0];
  const refresh = () => {
    void cache.invalidateQueries({ predicate: item => item.queryKey[0] === user!.id });
  };
  const command = useMutation({
    mutationFn: ({ path, scenario }: { path: string; scenario?: Scenario }) => client.request<Overview>({
      method: "POST", path: `/monitoring/${path}`,
      body: scenario ? { scenario, branch_id: demoBranch || currentBranchDevice?.branch_id } : undefined,
    }),
    onSuccess: data => { cache.setQueryData(key("zont-monitoring"), data); refresh(); },
  });
  const read = useMutation({ mutationFn: (id: string) => client.request<Incident>({ method: "POST", path: `/telemetry/incidents/${id}/read` }), onSuccess: refresh });
  const devices = (overview.data?.devices ?? []).filter(d =>
    (!equipmentBranch || d.branch_id === equipmentBranch)
    && `${d.postal_code} ${d.name} ${d.city} ${d.address}`.toLocaleLowerCase("ru").includes(query.toLocaleLowerCase("ru"))
    && (!status || d.status === status) && (!kind || d.equipment_type === kind)
    && (!anomalous || d.active_problems > 0));
  const incidentItems = (notices.data?.items ?? []).filter(i => !selected || i.device_id === selected);
  const activeCount = incidentItems.filter(i => !i.recovered_at).length;
  const hasEquipmentFilter = Boolean(equipmentBranch || query || status || kind || anomalous);

  function clearDeviceSelection() {
    setParams(previous => {
      const next = new URLSearchParams(previous);
      next.delete("device");
      next.delete("incident");
      return next;
    });
  }

  function selectEquipmentBranch(branchId: string) {
    setEquipmentBranch(branchId);
    if (branchId && selected && picked?.branch_id !== branchId) clearDeviceSelection();
  }

  function showAllDevices() {
    setQuery("");
    setEquipmentBranch("");
    setStatus("");
    setKind("");
    setAnomalous(false);
    clearDeviceSelection();
    requestAnimationFrame(() => {
      equipmentRef.current?.scrollIntoView({ behavior: "instant", block: "start" });
      searchRef.current?.focus({ preventScroll: true });
    });
  }

  if (overview.isPending) return <LoadingState title="Загружаем мониторинг оборудования" />;
  if (overview.isError) return <ErrorState error={overview.error} onRetry={() => void overview.refetch()} />;
  const data = overview.data;
  return <section className="page-section engineering-page zont-page">
    <div className="zont-integration-label"><Cable size={16} aria-hidden="true" /> Интеграции <span>/</span> ZONT</div>
    <div className="zont-app-window">
    <div className="zont-window-bar">
      <span className="zont-window-caption"><PanelsTopLeft size={16} aria-hidden="true" /> Окно интеграции</span>
      <span className="zont-window-source">{data.demo_enabled ? "Источник: демонстрационный поставщик" : "Источник: ZONT API"}</span>
      <span className="zont-read-only"><ShieldCheck size={14} aria-hidden="true" /> Только чтение</span>
    </div>
    <div className="zont-app-body">
    <header className="eng-heading zont-app-heading">
      <div className="zont-brand-heading"><div className="zont-wordmark" aria-label="ZONT">ZONT<span>CONNECTED EQUIPMENT</span></div>
      <div className="zont-heading-copy"><p className="zont-eyebrow">Интеграционный модуль · оборудование ОПС</p>
        <h1 className="page-title">Мониторинг оборудования</h1>
        <p className="page-subtitle">Телеметрия ZONT в рабочем пространстве инженера</p></div></div>
      <StatusBadge tone={data.demo_enabled ? "warning" : "info"}>{data.demo_enabled ? "Демонстрационный режим" : "ZONT · только чтение"}</StatusBadge>
    </header>
    <nav className="zont-app-navigation" aria-label="Разделы интеграции ZONT">
      <a href="#zont-overview">Обзор</a><a href="#zont-equipment">Устройства <span>{data.statistics.devices ?? 0}</span></a>
      <a href="#zont-anomalies">Аномалии <span>{data.statistics.anomalies ?? 0}</span></a><a href="#zont-runs">Синхронизация</a>
    </nav>
    <div className="zont-data-flow" aria-label="Поток данных интеграции">
      <span><Cable size={17} aria-hidden="true" /><strong>ZONT</strong> · {data.demo_enabled ? "демотелеметрия" : "телеметрия API"}</span>
      <ArrowRight size={16} aria-hidden="true" /><span>Анализ состояния ОПС</span><ArrowRight size={16} aria-hidden="true" /><span>Уведомления и заявки</span>
    </div>
    <div id="zont-overview" className="zont-statistics" aria-label="Общая статистика">{([
      ["branches", "Доступные ОПС"], ["devices", "Устройства"], ["normal", "В норме"],
      ["anomalies", "Аномалии"], ["critical", "Критические устройства"], ["offline", "Без свежих данных"],
    ] as const).map(([id, label]) => <div className="surface-card zont-stat" key={id}><span>{label}</span><strong>{data.statistics[id] ?? 0}</strong></div>)}</div>
    <section className="surface-card eng-card">
      <div className="eng-section-heading"><h2 className="card-title">Сбор и анализ</h2>
        <span className="meta-note">Синхронизация каждые {data.sync_seconds / 60} мин · полный анализ каждые {data.analysis_seconds / 3600} ч</span></div>
      <div className="button-row">
        <button className="action-button" type="button" disabled={command.isPending} onClick={() => command.mutate({ path: "sync" })}><RefreshCw size={16} aria-hidden="true" /> Синхронизировать сейчас</button>
        <button className="secondary-button" type="button" disabled={command.isPending} onClick={() => command.mutate({ path: "analyze" })}>Запустить анализ сейчас</button>
      </div>
      {data.demo_enabled && <details className="eng-details" open>
        <summary>Панель демонстрации</summary>
        <p className="eng-info">Синтетическая телеметрия проходит общий анализ. Один шаг может переводить демонстрационные часы на следующие сутки. Данные физических устройств не изменяются.</p>
        <label className="field-group"><span className="field-label">Найти ОПС для ZONT</span>
          <input className="field-input" type="search" maxLength={120} value={branchSearch}
            placeholder="Город, адрес или почтовый индекс" onChange={e => { setBranchSearch(e.target.value); setDemoBranch(""); }} />
        </label>
        {branches.isFetching && <p role="status" className="meta-note">Ищем доступные отделения…</p>}
        {branches.isError && <ErrorState error={branches.error} onRetry={() => void branches.refetch()} />}
        {branches.data && <p className="meta-note">Найдено ОПС: {branches.data.total}. {branches.data.total > 50 ? "Уточните город, адрес или индекс, чтобы сузить выбор." : "Выберите отделение для подключения демонстрационного оборудования."}</p>}
        <label className="field-group"><span className="field-label">Демонстрационное ОПС</span>
          <SelectField value={demoBranch} onChange={e => setDemoBranch(e.target.value)} aria-label="Демонстрационное ОПС">
            <option value="">{currentBranchDevice ? `Подключённое ОПС ${currentBranchDevice.postal_code}` : "Первое доступное демонстрационное отделение"}</option>
            {branches.data?.items.map(b => <option key={b.id} value={b.id}>{b.postal_code} · {b.address}</option>)}
          </SelectField></label>
        <div className="button-row">{DEMO.map(([scenario, label]) => <button className="secondary-button" key={scenario} type="button" disabled={command.isPending || Boolean(branchQuery && !demoBranch)}
          onClick={() => command.mutate({ path: "demo", scenario })}>{label}</button>)}</div>
      </details>}
      {command.isPending && <p role="status" className="meta-note">Получаем показания и проверяем оборудование…</p>}
      {command.isError && <ErrorState error={command.error} />}
    </section>
    <div id="zont-equipment" className="zont-workspace" ref={equipmentRef}>
      <section className="surface-card eng-card">
        <h2 className="card-title">Доступное оборудование</h2>
        <div className="zont-filters">
          <input ref={searchRef} className="field-input" type="search" aria-label="Поиск оборудования" placeholder="Номер ОПС или название" value={query} onChange={e => setQuery(e.target.value)} />
          <EquipmentBranchSelect value={equipmentBranch} onChange={selectEquipmentBranch} />
          <SelectField aria-label="Статус оборудования" value={status} onChange={e => setStatus(e.target.value)}><option value="">Все статусы</option>{Object.entries(STATUS).map(([id, label]) => <option value={id} key={id}>{label}</option>)}</SelectField>
          <SelectField aria-label="Тип оборудования" value={kind} onChange={e => setKind(e.target.value)}><option value="">Все типы оборудования</option>{[...new Set(data.devices.map(d => d.equipment_type))].map(type => <option key={type}>{type}</option>)}</SelectField>
          <label className="zont-checkbox"><input type="checkbox" checked={anomalous} onChange={e => setAnomalous(e.target.checked)} /> С аномалиями</label>
        </div>
        {!devices.length && <EmptyState title={data.devices.length ? "Оборудование не найдено" : "Подключённых устройств пока нет"} description={hasEquipmentFilter ? "Выберите другое ОПС или измените фильтры." : data.demo_enabled ? "Начните с кнопки «Нормальная работа»." : "Владелец сети может подключить ZONT ниже."} />}
        <div className="zont-device-list">{devices.map(d => <button type="button" className={`zont-device ${selected === d.id ? "zont-device-selected" : ""}`} key={d.id} onClick={() => setParams({ device: d.id })}>
          <span className="eng-section-heading"><strong>{d.name}</strong><StatusBadge tone={TONE[d.status]}>{STATUS[d.status]}</StatusBadge></span>
          <span>ОПС {d.postal_code} · {d.region}, {d.city}</span><small>{d.equipment_type} · {CONNECTION[d.connection]}</small>
          <small>Последние данные: {date(d.last_reading)} · Активных проблем: {d.active_problems}</small>
        </button>)}</div>
      </section>
      {picked ? <DeviceDetail device={picked} /> : <section className="surface-card eng-card zont-choose"><Activity size={28} aria-hidden="true" /><h2 className="card-title">Выберите оборудование</h2><p className="page-subtitle">Показания, график и рекомендации появятся здесь.</p>{selected && <p role="status">Выбранное устройство недоступно.</p>}</section>}
    </div>
    <section id="zont-anomalies" className="surface-card eng-card">
      <div className="eng-section-heading zont-anomaly-heading"><h2 className="card-title">Центр аномалий · {activeCount} активных</h2>{(selected || hasEquipmentFilter) && <button type="button" className="secondary-button zont-show-all" onClick={showAllDevices}><PanelsTopLeft size={16} aria-hidden="true" />Показать все устройства</button>}</div>
      {notices.isError && <ErrorState error={notices.error} onRetry={() => void notices.refetch()} />}
      {read.isError && <ErrorState error={read.error} />}
      {!incidentItems.length && <p className="page-subtitle">Обнаруженных проблем нет.</p>}
      <div className="zont-incidents">{incidentItems.map(i => {
        const d = data.devices.find(device => device.id === i.device_id);
        return <article id={`incident-${i.id}`} key={i.id} className={`zont-incident ${params.get("incident") === i.id ? "zont-highlight" : ""}`}>
          <div className="eng-section-heading"><h3>{i.title}</h3><StatusBadge tone={i.recovered_at ? "success" : i.severity === "critical" ? "danger" : "warning"}>{i.recovered_at ? "Устранена по показаниям" : i.severity === "critical" ? "Критическая" : "Предупреждение"}</StatusBadge></div>
          <p>ОПС {d?.postal_code} · {d?.address} · {date(i.opened_at)}</p>
          {i.detail && <><p>Факт: <strong>{num(i.detail.actual)} {i.detail.unit}</strong> · Ожидание: {num(i.detail.expected)}
            {i.detail.lower != null || i.detail.upper != null ? ` · Допустимо: ${i.detail.lower ?? "…"} — ${i.detail.upper ?? "…"}` : ""}
            {i.detail.deviation_pct != null ? ` · Отклонение: ${num(i.detail.deviation_pct)}%` : ""}</p>
            <p>{i.detail.possible_cause}</p><p><strong>Рекомендация:</strong> {i.detail.recommendation}</p>
            <small>{i.detail.method} · Анализ: {date(i.detail.analysis_at)}</small></>}
          <div className="button-row"><Link className="text-action" to={`/branches/${i.branch_id}`}>Открыть ОПС</Link><Link className="text-action" to={`/?map_branch=${i.branch_id}`}>На карте</Link>
            {i.request_id && <Link className="action-button" to={`${user?.role_code === "engineer" ? "/work-orders" : "/maintenance/work"}/${i.request_id}`}>Открыть рабочую заявку</Link>}
            {!i.read_at && <button className="secondary-button" type="button" disabled={read.isPending} onClick={() => read.mutate(i.id)}>Ознакомился</button>}</div>
          {!i.recovered_at && <small>Завершение работы не закрывает аномалию. Нужны новые нормальные показания.</small>}
        </article>;
      })}</div>
    </section>
    {user?.role_code === "network_owner" && <ZontConnection onChange={refresh} />}
    <section id="zont-runs" className="surface-card eng-card"><h2 className="card-title">История запусков</h2>
      {!data.runs.length && <p className="page-subtitle">Запусков ещё не было.</p>}
      {data.runs.map(run => <div className="eng-monitor-row" key={run.id}><div><strong>{run.kind === "analysis" ? "Анализ показаний" : "Синхронизация"}</strong><small>{date(run.started_at)} · Устройств: {run.device_count}</small>{run.message && <small>{run.message}</small>}</div><StatusBadge tone={run.status === "success" ? "success" : run.status === "running" ? "info" : "danger"}>{run.status === "success" ? "Завершён" : run.status === "running" ? "Выполняется" : "Ошибка"}</StatusBadge></div>)}
    </section>
    <footer className="zont-app-footer"><span>ZONT · интеграция с Энергоконтролем</span><span>{data.demo_enabled ? "Синтетические данные для демонстрации" : "Данные подключённого аккаунта ZONT"}</span></footer>
    </div>
    </div>
  </section>;
}

function EquipmentBranchSelect({ value, onChange }: { value: string; onChange: (branchId: string) => void }) {
  const client = useApiClient();
  const { user } = useAuth();
  const scope = { userId: user!.id, scopeRevision: user!.version };
  const [input, setInput] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [chosenLabel, setChosenLabel] = useState("");
  const search = input?.trim().replace(/^опс\s+/iu, "") ?? "";

  useEffect(() => {
    if (search === query) return;
    const timer = setTimeout(() => setQuery(search), search ? 220 : 0);
    return () => clearTimeout(timer);
  }, [search, query]);

  const branches = useInfiniteQuery({
    queryKey: scopedQueryKey(scope, "zont-equipment-branches", { query }),
    queryFn: ({ pageParam, signal }) => fetchBranches(client, { q: query || undefined, offset: pageParam, limit: EQUIPMENT_BRANCH_PAGE_SIZE }, signal),
    initialPageParam: 0,
    enabled: input !== null,
    staleTime: 60_000,
    getNextPageParam: (last) => {
      const end = last.offset + last.items.length;
      return last.items.length > 0 && end < last.total ? end : undefined;
    },
  });
  const current = query === search;
  const options = search ? [] : [ALL_EQUIPMENT_BRANCHES];
  if (current) for (const page of branches.data?.pages ?? []) {
    for (const branch of page.items) {
      options.push({ value: branch.id, label: `ОПС ${branch.postal_code} · ${branch.address}` });
    }
  }
  return <div className="field-group">
    <label className="field-label" htmlFor="zont-branch-filter">Отделение</label>
    <SearchableSelect
      id="zont-branch-filter" ariaLabel="Отделение" value={value}
      placeholder="Поиск по индексу или адресу" options={options}
      selectedLabel={value ? chosenLabel : ALL_EQUIPMENT_BRANCHES.label}
      onChange={(branchId) => {
        setChosenLabel(options.find(option => option.value === branchId)?.label ?? "");
        onChange(branchId);
      }}
      remote={{
        onSearch: setInput,
        loading: !current || branches.isPending || branches.isFetchingNextPage,
        loadMore: current && branches.hasNextPage ? () => { void branches.fetchNextPage(); } : undefined,
        retry: current && branches.isError ? () => { void branches.refetch(); } : undefined,
      }}
    />
  </div>;
}

function DeviceDetail({ device }: { device: Device }) {
  const client = useApiClient();
  const { user } = useAuth();
  const [days, setDays] = useState(1);
  const [choice, setChoice] = useState("");
  const scope = { userId: user!.id, scopeRevision: user!.version };
  const history = useQuery({ queryKey: scopedQueryKey(scope, "zont-history", { device: device.id, days }),
    queryFn: ({ signal }) => client.request<History>({ method: "GET", path: `/monitoring/devices/${device.id}`, query: { days }, signal }), refetchInterval: 10000 });
  const series = [...new Map((history.data?.chart ?? []).map(p => [`${p.metric}|${p.channel}`, { metric: p.metric, channel: p.channel }])).entries()];
  const selected = series.find(([id]) => id === choice)?.[1] ?? series[0]?.[1];
  const graph = (history.data?.chart ?? []).filter(p => p.metric === selected?.metric && p.channel === selected?.channel).map(p => ({ ...p, timestamp: new Date(p.at).getTime() }));
  return <section className="surface-card eng-card">
    <div className="eng-section-heading"><h2 className="card-title">{device.name}</h2><StatusBadge tone={TONE[device.status]}>{CONNECTION[device.connection]}</StatusBadge></div>
    <p className="meta-note">Источник: {device.simulated ? "Демонстрационный поставщик" : "ZONT API"} · Анализ: {date(device.last_analysis)}</p>
    <div className="zont-current">{device.current.map(p => <div key={`${p.metric}-${p.channel}`}><small>{p.metric === "gas_total" ? "Накопительный счётчик газа" : METRICS[p.metric]}{p.channel && ` · ${p.channel}`}</small><strong>{p.quality === "good" ? num(p.value) : "Нет данных"} {p.unit}</strong><small>{date(p.at)}</small></div>)}</div>
    {!device.current.length && <p className="page-subtitle">Устройство ещё не передало показания.</p>}
    <div className="zont-filters"><SelectField aria-label="Период истории" value={days} onChange={e => setDays(Number(e.target.value))}><option value={1}>Последние 24 часа</option><option value={7}>Последние 7 дней</option><option value={30}>Последние 30 дней</option></SelectField>
      <SelectField aria-label="Параметр графика" value={selected ? `${selected.metric}|${selected.channel}` : ""} onChange={e => setChoice(e.target.value)}>{series.map(([id, p]) => <option value={id} key={id}>{METRICS[p.metric] ?? p.metric}{p.channel && ` · ${p.channel}`}</option>)}</SelectField></div>
    {history.isPending && <LoadingState title="Загружаем историю" />}
    {history.isError && <ErrorState error={history.error} onRetry={() => void history.refetch()} />}
    {!history.isPending && !graph.length && <p className="page-subtitle">История за выбранный период отсутствует.</p>}
    {!!graph.length && <div className="zont-chart" role="img" aria-label="Фактические и ожидаемые показания с допустимым диапазоном">
      <ResponsiveContainer width="100%" height={290}><LineChart data={graph} margin={{ top: 16, right: 20, bottom: 12, left: 0 }}>
        <CartesianGrid vertical={false} stroke="#dce7ed" /><XAxis dataKey="timestamp" type="number" domain={["dataMin", "dataMax"]} tickFormatter={v => new Date(Number(v)).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" })} minTickGap={35} />
        <YAxis width={52} domain={["auto", "auto"]} /><Tooltip labelFormatter={v => date(new Date(Number(v)).toISOString())} formatter={(v, name) => [`${num(Number(v))} ${graph[0]?.unit ?? ""}`, name]} /><Legend />
        <Line dataKey="actual" name={`Факт, ${graph[0]?.unit ?? ""}`} stroke="#0a496d" strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={false} />
        <Line dataKey="expected" name="Ожидаемое" stroke="#2c8762" strokeDasharray="5 3" dot={false} connectNulls={false} isAnimationActive={false} />
        <Line dataKey="lower" name="Нижняя граница" stroke="#a56a13" strokeDasharray="3 4" dot={false} isAnimationActive={false} />
        <Line dataKey="upper" name="Верхняя граница" stroke="#a56a13" strokeDasharray="3 4" dot={false} isAnimationActive={false} />
        {graph.filter(p => p.anomaly && p.actual != null).map(p => <ReferenceDot key={p.at} x={p.timestamp} y={p.actual!} r={5} fill="#bf3a3a" stroke="white" />)}
      </LineChart></ResponsiveContainer>
    </div>}
    {history.data?.truncated && <p className="meta-note">Показаны последние 20 000 показаний за период.</p>}
    <p className="meta-note">Красные точки — выход за диапазон. Газ сравнивается по разности накопительных показаний за полные местные сутки. При нехватке истории ожидание отсутствует.</p>
  </section>;
}

function ZontConnection({ onChange }: { onChange: () => void }) {
  const client = useApiClient();
  const { user } = useAuth();
  const scope = { userId: user!.id, scopeRevision: user!.version };
  const [branch, setBranch] = useState("");
  const [equipment, setEquipment] = useState("");
  const [remote, setRemote] = useState("");
  const [branchSearch, setBranchSearch] = useState("");
  const branchQuery = useDeferredValue(branchSearch.trim());
  const branches = useQuery({ queryKey: scopedQueryKey(scope, "zont-binding-branches", branchQuery),
    queryFn: ({ signal }) => client.request<Schemas["EngineeringBranchList"]>({ method: "GET", path: "/engineering/branches", query: { limit: 50, q: branchQuery }, signal }) });
  const equipmentList = useQuery({ queryKey: scopedQueryKey(scope, "zont-binding-equipment", branch), enabled: Boolean(branch),
    queryFn: ({ signal }) => client.request<Schemas["EquipmentList"]>({ method: "GET", path: "/equipment", query: { branch_id: branch, limit: 100 }, signal }) });
  const check = useMutation({ mutationFn: () => client.request<Schemas["ConnectionCheck"]>({ method: "POST", path: "/monitoring/connection" }) });
  const bind = useMutation({ mutationFn: () => client.request<Device>({ method: "POST", path: "/monitoring/devices", body: { branch_id: branch, equipment_id: equipment, remote_id: Number(remote) } }), onSuccess: onChange });
  return <details className="surface-card eng-card"><summary>Подключение аккаунта ZONT · для владельца</summary>
    <p className="page-subtitle">Владелец сервера задаёт токен, контакт приложения и сеть в настройках backend. Секреты в браузер не передаются.</p>
    <button type="button" className="secondary-button" disabled={check.isPending} onClick={() => check.mutate()}>Проверить подключение и доступные устройства</button>
    {check.isError && <ErrorState error={check.error} />}{check.data && <p role="status">{check.data.message}</p>}
    {check.data?.connected && <form className="eng-form" onSubmit={e => { e.preventDefault(); bind.mutate(); }}>
      <label className="field-group"><span className="field-label">Найти своё ОПС</span><input className="field-input" type="search" maxLength={120} value={branchSearch} placeholder="Город, адрес или индекс" onChange={e => { setBranchSearch(e.target.value); setBranch(""); setEquipment(""); }} /></label>
      <label className="field-group"><span className="field-label">Устройство ZONT</span><SelectField aria-label="Устройство ZONT" value={remote} onChange={e => setRemote(e.target.value)} required><option value="">Выберите устройство</option>{check.data.devices.map(d => <option key={d.id} value={d.id}>{d.name} · {d.id}</option>)}</SelectField></label>
      <label className="field-group"><span className="field-label">Своё отделение</span><SelectField value={branch} onChange={e => { setBranch(e.target.value); setEquipment(""); }} required><option value="">Выберите ОПС</option>{branches.data?.items.map(b => <option key={b.id} value={b.id}>{b.postal_code} · {b.address}</option>)}</SelectField></label>
      <label className="field-group"><span className="field-label">Оборудование из паспорта</span><SelectField value={equipment} onChange={e => setEquipment(e.target.value)} required disabled={!branch}><option value="">Выберите оборудование</option>{equipmentList.data?.items.map(e => <option key={e.id} value={e.id}>{e.name}</option>)}</SelectField></label>
      {branches.isError && <ErrorState error={branches.error} />}{equipmentList.isError && <ErrorState error={equipmentList.error} />}
      <button className="action-button" disabled={bind.isPending}>Привязать оборудование</button>
    </form>}{bind.isError && <ErrorState error={bind.error} />}{bind.isSuccess && <p role="status">Оборудование подключено. Запустите синхронизацию.</p>}
  </details>;
}
