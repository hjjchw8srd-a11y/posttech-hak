import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { createIdempotencyKey } from "../../shared/api/client";
import { SelectField } from "../../shared/ui/SelectField";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import type { ServiceRequest } from "../serviceRequests/workflowApi";
import {
  type Diagnosis, type Gateway, type Incident, type Monitoring, type Resource,
  currentMonth, num, RESOURCE_NAMES, useEngineeringClient,
} from "./engineeringApi";

const COVERAGE = {
  not_connected: "Оборудование для этой проверки ещё не подключено",
  insufficient: "Недостаточно наблюдений",
  signals: "Обнаружены события оборудования",
  clear: "По доступным параметрам отклонений не обнаружено",
};
const CONNECTION = { connected: "На связи", awaiting: "Ожидает первый пакет", offline: "Нет связи · состояние неизвестно" };

export function MonitoringPanel({ branchId, month, data, resource, highlighted, owner, onLive }: {
  branchId: string; month: string; data: Diagnosis; resource: Resource | null;
  highlighted: string | null; owner: boolean; onLive: () => void;
}) {
  const { client, key, isDemoMode } = useEngineeringClient();
  const cache = useQueryClient();
  const [picked, setPicked] = useState("");
  const [focused, setFocused] = useState<string | null>(highlighted);
  const [registerAsset, setRegisterAsset] = useState("");
  const [external, setExternal] = useState("");
  const [interval, setInterval] = useState(60);
  const path = `/telemetry/branches/${branchId}`;
  const monitor = useQuery({
    queryKey: key("equipment-monitoring", { branchId, month, picked, resource }),
    queryFn: ({ signal }) => client.request<Monitoring>({
      method: "GET", path, query: { month, equipment_id: picked || undefined, resource: resource || undefined }, signal,
    }),
    refetchInterval: month === currentMonth() ? 10000 : false,
  });
  const register = useMutation({
    mutationFn: () => client.request<Gateway>({ method: "POST", path: `${path}/devices`,
      body: { equipment_id: registerAsset, external_id: external, interval_seconds: interval } }),
    onSuccess: () => void monitor.refetch(),
  });
  const refresh = () => {
    void cache.invalidateQueries({ queryKey: key("equipment-monitoring").slice(0, 3) });
    void cache.invalidateQueries({ queryKey: key("telemetry-notifications") });
  };
  const demo = useMutation({
    mutationFn: async (scenario: "fault" | "normal") => {
      const gateway = await client.request<Gateway>({ method: "POST", path: `${path}/demo-device` });
      for (const [index, running] of (scenario === "fault" ? [true, false] : [true, true]).entries()) {
        const response = await fetch("/api/v1/telemetry/events", {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${gateway.token}` },
          body: JSON.stringify({
            event_id: createIdempotencyKey(), external_id: gateway.external_id,
            observed_at: new Date(Date.now() - (1 - index) * 1000 - 20).toISOString(),
            mode: "heating", heat_requested: true, burner_running: running,
            supply_c: running ? 51 : 34, return_c: 29, setpoint_c: 55,
            active_codes: running ? [] : ["SIM_LOCKOUT"],
          }),
        });
        if (!response.ok) throw new Error("Сервер отклонил пакет демонстрационного шлюза.");
      }
    },
    onSuccess: () => {
      refresh();
      void cache.invalidateQueries({ queryKey: key("engineering-diagnosis").slice(0, 3) });
      onLive();
    },
  });
  const read = useMutation({
    mutationFn: (id: string) => client.request<Incident>({ method: "POST", path: `/telemetry/incidents/${id}/read` }),
    onSuccess: refresh,
  });
  const request = useMutation({
    mutationFn: (id: string) => client.request<ServiceRequest>({ method: "POST", path: `/telemetry/incidents/${id}/request` }),
    onSuccess: refresh,
  });

  if (monitor.isPending) return <LoadingState title="Загружаем мониторинг" />;
  if (monitor.isError) return <ErrorState error={monitor.error} onRetry={() => void monitor.refetch()} />;
  const record = monitor.data;
  const device = record.devices[0];
  const canChart = record.devices.length === 1;
  const graph = canChart ? record.samples.filter(row => row.quality === "good").map(row => ({
    event: new Date(row.observed_at).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" }),
    supply: row.supply_c, return: row.return_c, target: row.setpoint_c,
  })) : [];
  return <div className="eng-stack">
    <section className="surface-card eng-card">
      <div className="eng-section-heading"><h2 className="card-title">Мониторинг оборудования</h2>
        <Link className="text-action" to="/monitoring">Открыть мониторинг ZONT и центр аномалий</Link>
        {month !== currentMonth() && <button className="secondary-button" type="button" onClick={onLive}>Текущий месяц</button>}
      </div>
      {resource && <p className="page-subtitle">Проверка за {month} · {RESOURCE_NAMES[resource]}.
        {resource === "electricity" && " При остановке котла проверьте, включался ли резервный обогрев."}</p>}
      <p className="eng-info">{COVERAGE[record.status]}.{record.status === "insufficient" || record.status === "not_connected"
        ? " Дополните наблюдение осмотром." : ""}</p>
      {Boolean(record.devices.length) && <div className="eng-chart-summary">
        <div><small>Достоверные наблюдения</small><strong>{num(record.observed_hours)} ч</strong></div>
        <div><small>Пробелы по подключённым узлам</small><strong>{num(record.missing_hours)} ч</strong></div>
        <div><small>Известные простои</small><strong>{num(record.downtime_hours)} ч</strong></div>
        <div><small>Сервисные окна</small><strong>{num(record.maintenance_hours)} ч</strong></div>
      </div>}
      {record.devices.length > 1 && <SelectField aria-label="Узел мониторинга" value={picked} onChange={event => {
        setPicked(event.target.value);
      }}><option value="">Все подключённые узлы</option>{record.devices.map(d =>
        <option value={d.equipment_id} key={d.id}>{d.equipment}</option>)}</SelectField>}
      {picked && <button type="button" className="secondary-button" onClick={() => setPicked("")}>Показать все узлы</button>}
      {record.devices.map(d => <div className="eng-monitor-row" key={d.id}>
        <div><strong>{d.equipment}</strong><small>{d.simulated ? "Демонстрационный контроллер" : d.external_id}</small>
          {d.latest && <small>Последний пакет {new Date(d.latest.observed_at).toLocaleString("ru-RU")}
            {d.latest.quality !== "good" && " · Качество данных требует проверки"}</small>}</div>
        <StatusBadge tone={d.link === "offline" ? "danger" : d.link === "connected" ? "success" : "neutral"}>{CONNECTION[d.link]}</StatusBadge>
      </div>)}
      {canChart && device && !!graph.length && <div className="eng-chart" role="img" aria-label="Температура подачи, обратки и уставка">
        <ResponsiveContainer width="100%" height={220}>
          <LineChart data={graph} margin={{ left: 3, right: 12, top: 9 }}>
            <CartesianGrid vertical={false} stroke="#dce7ed" /><XAxis dataKey="event" minTickGap={45} />
            <YAxis width={47} unit=" °C" /><Legend /><Tooltip />
            <Line type="linear" dataKey="supply" name="Подача" stroke="#0a496d" strokeWidth={2} dot={{ r: 2 }} isAnimationActive={false} />
            <Line type="linear" dataKey="return" name="Обратка" stroke="#4a8ba9" dot={false} isAnimationActive={false} />
            <Line type="linear" dataKey="target" name="Уставка" stroke="#a56a13" dot={false} strokeDasharray="4 4" isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>}
      {record.truncated && <p className="meta-note">На графике показаны последние измерения за период.</p>}
      {isDemoMode && <div className="button-row">
        <button type="button" className="action-button" disabled={demo.isPending}
          onClick={() => demo.mutate("fault")}>Имитировать блокировку котла</button>
        <button type="button" className="secondary-button" disabled={demo.isPending}
          onClick={() => demo.mutate("normal")}>Имитировать восстановление</button>
      </div>}
      {demo.isError && <ErrorState error={demo.error} />}
      {owner && <details className="eng-details">
        <summary>Подключить шлюз к котлу из паспорта</summary>
        <form className="eng-form" onSubmit={e => { e.preventDefault(); register.mutate(); }}>
          <div className="eng-fields">
            <SelectField aria-label="Котёл для подключения" value={registerAsset} required onChange={e => setRegisterAsset(e.target.value)}>
              <option value="">Выберите котёл</option>{data.equipment.filter(item => item.type_code === "boiler").map(item =>
                <option key={item.id} value={item.id}>{item.name}</option>)}
            </SelectField>
            <label className="field-group"><span className="field-label">Идентификатор на шлюзе</span><input className="field-input"
              value={external} required pattern="[a-zA-Z0-9._:\-]{1,80}" onChange={e => setExternal(e.target.value)} /></label>
            <label className="field-group"><span className="field-label">Интервал пакетов, с</span><input className="field-input" type="number" min={15}
              max={3600} value={interval} required onChange={e => setInterval(Number(e.target.value))} /></label>
          </div>
          <p>Профиль без справочника показывает необработанные коды контроллера. Известные коды можно задать при регистрации через API.</p>
          <button type="submit" className="secondary-button" disabled={register.isPending}>Выпустить ключ шлюза</button>
        </form>
        {register.isError && <ErrorState error={register.error} />}
        {register.data && <div className="eng-info">
          <p>Ключ виден до закрытия страницы. Используйте его при отправке пакета на <code>POST /api/v1/telemetry/events</code>.</p>
          <code className="eng-token">{register.data.token}</code>
        </div>}
      </details>}
    </section>
    <section className="surface-card eng-card">
      <h2 className="card-title">Инциденты за период</h2>
      {!record.incidents.length && <p className="page-subtitle">За выбранный период событий нет.</p>}
      {read.isError && <ErrorState error={read.error} />}
      {request.isError && <ErrorState error={request.error} />}
      <ol className="eng-incidents">{record.incidents.map(item => (
        <li className={focused === item.id ? "eng-incident eng-incident-focus" : "eng-incident"} key={item.id}>
          <div className="eng-section-heading"><div>
            <h3>{item.title}</h3>
            <p>{item.equipment}{item.simulated && " · Демо"} · {new Date(item.opened_at).toLocaleString("ru-RU")}{item.code && ` · ${item.code}`}</p>
          </div>
            <StatusBadge tone={item.recovered_at ? "success" : item.severity === "critical" ? "danger" : "warning"}>
              {item.recovered_at ? "Восстановлено" : "Открыт"}
            </StatusBadge>
          </div>
          {item.occurrences && item.occurrences > 1 ? <p>{item.occurrences} перебоя · {num((item.downtime_seconds ?? 0) / 60)} мин простоя</p> : null}
          {item.rule === "connection" && <p>Проверьте шлюз и связь с контроллером.</p>}
          <div className="button-row">
            <button type="button" className="secondary-button" aria-expanded={focused === item.id}
              onClick={() => setFocused(focused === item.id ? null : item.id)}>Показания и время</button>
            {item.request_id ? <Link className="text-action" to={`/requests/${item.request_id}`}>Открыть заявку</Link> :
              <button type="button" className="action-button" disabled={request.isPending}
                onClick={() => request.mutate(item.id)}>Создать заявку</button>}
            {!item.read_at && <button type="button" className="secondary-button" disabled={read.isPending}
              onClick={() => read.mutate(item.id)}>Ознакомился</button>}
          </div>
          {focused === item.id && <div className="eng-evidence">
            <p>Последнее подтверждение {new Date(item.last_at).toLocaleString("ru-RU")}.
              {item.recovered_at && ` Восстановление ${new Date(item.recovered_at).toLocaleString("ru-RU")}.`}</p>
            {!!item.evidence?.length && <div className="eng-table-wrap">
              <table className="eng-table"><thead><tr><th>Время</th><th>Запрос тепла</th><th>Горелка</th><th>Подача</th><th>Обратка</th></tr></thead>
                <tbody>{item.evidence.map(row => <tr key={row.event_id}>
                  <td>{new Date(row.observed_at).toLocaleString("ru-RU")}</td>
                  <td>{row.heat_requested == null ? "—" : row.heat_requested ? "Есть" : "Нет"}</td>
                  <td>{row.burner_running == null ? "—" : row.burner_running ? "Включена" : "Выключена"}</td>
                  <td>{num(row.supply_c)} °C</td><td>{num(row.return_c)} °C</td>
                </tr>)}</tbody></table>
            </div>}
          </div>}
        </li>
      ))}</ol>
    </section>
  </div>;
}
