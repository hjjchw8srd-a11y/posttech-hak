import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import {
  Area, CartesianGrid, ComposedChart, Legend, Line, ReferenceLine, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from "recharts";

import { createIdempotencyKey } from "../../shared/api/client";
import { SelectField } from "../../shared/ui/SelectField";
import { ErrorState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import {
  type Diagnosis, type Inspection, type InspectionInput, type Profile, type ProfileView, type Resource,
  num, RESOURCE_NAMES, rub, useEngineeringClient,
} from "./engineeringApi";

const RESOURCE_STATES = {
  missing: "Нет данных", first_receipt: "Первая квитанция", insufficient_history: "Мало истории",
  normal: "В пределах ожидания", watch: "Наблюдать", decline: "Проверить",
};
const SOURCE = { receipt: "Квитанция", meter: "Прибор учёта", dataset: "Датасет / демопоказания", missing: "Нет данных" };
const CONDITIONS = { unknown: "Требует проверки", normal: "Исправно", degraded: "Снижение эффективности", fault: "Неисправность" };
const MEASUREMENTS = {
  filter_pressure_pa: ["Перепад давления на фильтре", "Па"],
  airflow_m3h: ["Подача воздуха", "м³/ч"],
  unoccupied_water_m3h: ["Расход воды в закрытые часы", "м³/ч"],
  temperature_c: ["Температура в помещении", "°C"],
  lighting_outside_hours: ["Часы освещения вне графика за год", "ч"],
} as const;

export function DiagnosticsPanel({ branchId, month, data, onMonitor, onMaintenance, onImprovements }: {
  branchId: string; month: string; data: Diagnosis; onMonitor: (resource: Resource) => void;
  onMaintenance: (proposal: { id?: string; title: string }) => void;
  onImprovements?: (resource: Resource) => void;
}) {
  const [picked, setPicked] = useState<Resource>();
  const row = data.resources.find(item => item.resource === picked)
    ?? data.resources.find(item => item.status === "decline")
    ?? data.resources[0];
  if (!row) return <p className="eng-info">Для ОПС пока нет данных по ресурсам.</p>;
  const point = row.points.at(-1);
  const x = row.points.filter(item => item.actual != null || item.expected != null).slice(-15);
  const graph = row.points.slice(-15).map(item => ({
    month: item.month, actual: item.actual == null ? null : Number(item.actual),
    expected: item.expected == null ? null : Number(item.expected),
    range: item.lower != null && item.upper != null ? [Number(item.lower), Number(item.upper)] : null,
  }));
  const interesting = data.signals.filter(item => item.resource === row.resource || item.state === "scheduled");
  return <div className="eng-stack">
    <div className="eng-resources" aria-label="Ресурсы">
      {data.resources.map(item => <button key={item.resource} type="button" className="eng-resource"
        aria-pressed={item.resource === row.resource} onClick={() => setPicked(item.resource)}>
        <span>{RESOURCE_NAMES[item.resource]}</span>
        <strong>{num(item.points.at(-1)?.actual)} <small>{item.unit}</small></strong>
        <span data-state={item.status}>{RESOURCE_STATES[item.status]}</span>
      </button>)}
    </div>
    <div className="eng-diagnostic-grid">
      <section className="surface-card eng-card">
        <h2 className="card-title">Расход · {RESOURCE_NAMES[row.resource]}</h2>
        <div className="eng-chart-summary">
          <div><small>За {month}</small><strong>{num(point?.actual)} {row.unit}</strong></div>
          <div><small>Ожидание</small><strong>{num(point?.expected)} {row.unit}</strong></div>
          <div><small>Стоимость</small><strong>{rub(point?.cost_rub)}</strong></div>
        </div>
        {row.peers && <p className="eng-info">
          Первая квитанция. Ожидание по похожим ОПС {num(row.peers.expected)} {row.unit}.
          {" "}Наблюдений {row.peers.count}{row.peers.month && ` за ${row.peers.month}`}.
          {row.peers.synthetic_possible && " Группа может включать синтетические аналоги."}
        </p>}
        {x.length > 0 ? <div className="eng-chart" role="img" aria-label="Факт, прогноз и диапазон расхода">
          <ResponsiveContainer width="100%" height={263}>
            <ComposedChart data={graph} margin={{ left: 3, right: 12, top: 12 }}>
              <CartesianGrid vertical={false} stroke="#dce7ed" />
              <XAxis dataKey="month" tickFormatter={value => value.slice(2)} minTickGap={20} />
              <YAxis width={53} tickFormatter={value => num(value, 1)} />
              <Tooltip formatter={(value, name) => [Array.isArray(value) ? value.map(v => num(v)).join("–") : num(String(value)), name]} />
              <Legend />
              <Area dataKey="range" name="Диапазон" fill="#d0e8f4" stroke="none" isAnimationActive={false} />
              <Line dataKey="expected" name="Ожидание" stroke="#326c8e" strokeDasharray="4 4" strokeWidth={2} dot={false} isAnimationActive={false} />
              <Line dataKey="actual" name="Факт" stroke="#0b466a" strokeWidth={2.5} dot={{ r: 2 }} isAnimationActive={false} />
              {graph.filter(p => data.markers[p.month]?.length).map(p =>
                <ReferenceLine key={p.month} x={p.month} stroke="#a56a13" strokeDasharray="5 3" />)}
            </ComposedChart>
          </ResponsiveContainer>
        </div> : <p className="eng-info">За этот период подтверждённых данных нет. Выберите месяц с показаниями.</p>}
        {point?.flags?.length ? <ul className="eng-inline-list">{point.flags.map(flag => <li key={flag}>{flag}</li>)}</ul> : null}
        {point?.disagree_quantity != null && <p className="page-subtitle">По прибору {num(point.disagree_quantity)} {row.unit}. На графике использована подтверждённая квитанция.</p>}
        <details className="eng-details">
          <summary>Показания, условия и точность прогноза</summary>
          <p>Проверено месячных прогнозов с сезонным сравнением {row.validation.observations}. Ошибка MAE {num(row.validation.mae)} против {num(row.validation.seasonal_mae)} у того же месяца прошлого года.</p>
          <p>Покрытие интервала {num(row.validation.interval_coverage == null ? null : Number(row.validation.interval_coverage) * 100, 0)}% по {row.validation.interval_count} месяцам.</p>
          <div className="eng-table-wrap">
            <table className="eng-table"><thead><tr><th>Месяц</th><th>Факт</th><th>Ожидание</th><th>Входные данные</th><th>Работы и изменения</th></tr></thead>
              <tbody>{[...row.points].reverse().map(item => <tr key={item.month}>
                <th scope="row">{item.month}</th><td>{num(item.actual)}</td>
                <td>{num(item.expected)}{item.expected_source && <small>{item.expected_source}</small>}</td>
                <td>{SOURCE[item.source]}{item.driver_source && ` · ${item.driver_source}`}
                  {item.opening_hours != null && ` · ${num(item.opening_hours)} ч`}
                  {item.hdd != null && ` · ${num(item.hdd)} градусо-суток`}
                  {item.visitors != null && ` · ${item.visitors} посещений`}</td>
                <td>{[...(data.markers[item.month] ?? []), ...(item.flags ?? [])].join(", ") || "—"}</td>
              </tr>)}</tbody></table>
          </div>
        </details>
      </section>
      <section className="surface-card eng-card eng-alerts">
        <div className="eng-section-heading">
          <h2 className="card-title">Приоритет осмотра</h2>
          <StatusBadge tone={data.priority === "urgent" ? "danger" : data.priority === "inspect" ? "warning" : "neutral"}>
            {{ urgent: "Срочно", inspect: "Проверить", normal: "Обычный" }[data.priority]}
          </StatusBadge>
        </div>
        {interesting.length ? interesting.map(signal => <article key={`${signal.key}:${signal.equipment_id}`} className="eng-signal">
          <small>{signal.state === "measured" ? "По замеру" : signal.state === "scheduled" ? "Просроченная работа" : "Гипотеза"}</small>
          <h3>{signal.title}</h3>
          <p>{signal.detail}</p><p>{signal.next_step}</p>
          {signal.state !== "scheduled" && <button className="secondary-button" type="button" onClick={() => onMaintenance({
            id: signal.equipment_id ?? undefined, title: signal.title,
          })}>Добавить в план обслуживания</button>}
        </article>) : <p className="page-subtitle">По выбранному ресурсу нет причины для срочного осмотра.</p>}
        <div className="button-row eng-diagnostic-actions">
          <button type="button" className="action-button" onClick={() => onMonitor(row.resource)}>Проверить оборудование за период</button>
          {onImprovements && (row.status === "watch" || row.status === "decline") &&
            <button type="button" className="secondary-button"
              onClick={() => onImprovements(row.resource)}>Подобрать оборудование</button>}
        </div>
      </section>
    </div>
    <div className="eng-diagnostic-grid">
      <InspectionPanel branchId={branchId} data={data} />
      <section className="surface-card eng-card">
        <h2 className="card-title">Открытые работы</h2>
        {data.works.length ? <ul className="eng-log">{data.works.map(work => <li key={work.id}>
          <div><strong>{work.title}</strong><small>{new Date(work.due_at).toLocaleDateString("ru-RU")}{work.recurring && " · По регламенту"}</small></div>
          {work.overdue && <StatusBadge tone="danger">Просрочено</StatusBadge>}
        </li>)}</ul> : <p className="page-subtitle">Открытых работ нет.</p>}
        <Link className="text-action" to={`/work-orders?branch_id=${branchId}`}>Открыть работы</Link>
        <ProfileEditor key={`${data.profile.version}:${month}`} branchId={branchId} month={month} data={data} />
      </section>
    </div>
  </div>;
}

function InspectionPanel({ branchId, data }: { branchId: string; data: Diagnosis }) {
  const { client, key } = useEngineeringClient();
  const cache = useQueryClient();
  const [shown, setShown] = useState(false);
  const [equipment, setEquipment] = useState("");
  const [date, setDate] = useState("");
  const [condition, setCondition] = useState<InspectionInput["condition"]>("degraded");
  const [note, setNote] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [photo, setPhoto] = useState<File | null>(null);
  const attempt = useRef({ signature: "", id: "" });
  const save = useMutation({
    mutationFn: async (payload: InspectionInput) => {
      const signature = JSON.stringify(payload);
      if (attempt.current.signature !== signature) attempt.current = { signature, id: createIdempotencyKey() };
      const path = `/engineering/branches/${branchId}/inspections`;
      const saved = await client.request<Inspection>({ method: "POST", path, body: payload,
        idempotencyKey: attempt.current.id, allowExplicitRetryWithSameKey: true });
      if (photo) {
        const formData = new FormData();
        formData.append("file", photo);
        await client.request<Inspection>({ method: "POST", path: `${path}/${saved.id}/photo`, body: formData });
      }
      return saved;
    },
    onSuccess: () => {
      attempt.current = { signature: "", id: "" };
      setShown(false); setNote(""); setValues({}); setPhoto(null);
      void cache.invalidateQueries({ queryKey: key("engineering-diagnosis").slice(0, 3) });
    },
    onError: () => void cache.invalidateQueries({ queryKey: key("engineering-diagnosis").slice(0, 3) }),
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!date) return;
    save.mutate({
      observed_at: new Date(date).toISOString(), condition, note, equipment_id: equipment || null,
      measurements: (Object.keys(MEASUREMENTS) as Array<keyof typeof MEASUREMENTS>).flatMap(type => {
        const value = values[type];
        return value?.trim() ? [{ key: type, value, reference: values[`${type}-ref`] || null }] : [];
      }),
    });
  };
  return <section className="surface-card eng-card">
    <div className="eng-section-heading"><h2 className="card-title">Осмотры</h2>
      <button className="secondary-button" type="button" onClick={() => {
        if (!date) {
          const now = new Date();
          setDate(new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16));
        }
        setShown(!shown);
      }}>{shown ? "Скрыть форму" : "Записать осмотр"}</button>
    </div>
    {shown && <form className="eng-form" onSubmit={submit}>
      <div className="eng-fields">
        <label className="field-group"><span className="field-label">Узел</span>
          <SelectField aria-label="Узел осмотра" value={equipment} onChange={e => setEquipment(e.target.value)}>
            <option value="">Отделение целиком</option>{data.equipment.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </SelectField>
        </label>
        <label className="field-group"><span className="field-label">Дата и время осмотра</span><input className="field-input" type="datetime-local" value={date} required onChange={e => setDate(e.target.value)} /></label>
        <label className="field-group"><span className="field-label">Состояние</span>
          <SelectField aria-label="Состояние узла" value={condition} onChange={e => setCondition(e.target.value as InspectionInput["condition"])}>
            {Object.entries(CONDITIONS).map(([id, label]) => <option value={id} key={id}>{label}</option>)}
          </SelectField>
        </label>
      </div>
      <label className="field-group"><span className="field-label">Наблюдения</span>
        <textarea className="field-input" rows={2} maxLength={1400} value={note} onChange={e => setNote(e.target.value)} /></label>
      <details className="eng-details"><summary>Добавить замеры</summary>
        <div className="eng-fields">{Object.entries(MEASUREMENTS).flatMap(([id, [label, unit]]) =>
          ([[id, label], [`${id}-ref`, `Предел или норма · ${label.toLowerCase()}`]] as const).map(([key, title]) =>
            <label key={key} className="field-group"><span className="field-label">{title}, {unit}</span>
              <input className="field-input" type="number" step="any" value={values[key] ?? ""}
                onChange={e => setValues(old => ({ ...old, [key]: e.target.value }))} /></label>))}</div>
      </details>
      <label className="field-group"><span className="field-label">Фото осмотра (JPEG или PNG)</span>
        <input type="file" accept="image/jpeg,image/png" onChange={e => setPhoto(e.target.files?.[0] ?? null)} /></label>
      {save.isError && <ErrorState error={save.error} />}
      <button className="action-button" disabled={save.isPending} type="submit">Сохранить осмотр</button>
    </form>}
    {data.inspections.length ? <ul className="eng-log">{data.inspections.map(({ id, inspection }) => <li key={id}>
      <div><strong>{data.equipment.find(e => e.id === inspection.equipment_id)?.name ?? "ОПС"} · {CONDITIONS[inspection.condition]}</strong>
        <small>{new Date(inspection.observed_at).toLocaleString("ru-RU")}</small>
        {inspection.note && <p>{inspection.note}</p>}
        {inspection.measurements?.map(m => <small key={m.key}>{MEASUREMENTS[m.key][0]} · {num(m.value)} {MEASUREMENTS[m.key][1]}</small>)}
        {inspection.photo_id && <a className="text-action" target="_blank" rel="noreferrer"
          href={`/api/v1/engineering/branches/${branchId}/inspections/${id}/photo`}>Фото осмотра</a>}
      </div>
    </li>)}</ul> : <p className="page-subtitle">После осмотра добавьте состояние и замеры узла.</p>}
  </section>;
}

function ProfileEditor({ branchId, data, month }: { branchId: string; data: Diagnosis; month: string }) {
  const { client, key } = useEngineeringClient();
  const cache = useQueryClient();
  const { profile, version } = data.profile;
  const [draft, setDraft] = useState<Profile>(profile);
  const current = profile.regimes?.find(row => row.month === month);
  const [hours, setHours] = useState(String(current?.opening_hours ?? ""));
  const [hdd, setHdd] = useState(String(current?.hdd ?? ""));
  const [source, setSource] = useState(current?.source ?? "");
  const mutation = useMutation({
    mutationFn: () => client.request<ProfileView>({
      method: "PUT", path: `/engineering/branches/${branchId}/profile`, ifMatch: version,
      body: { ...draft, regimes: [
        ...(draft.regimes ?? []).filter(row => row.month !== month),
        ...(hours || hdd ? [{ month, opening_hours: hours || null, hdd: hdd || null, source }] : []),
      ] },
    }),
    onSuccess: () => void cache.invalidateQueries({ queryKey: key("engineering-diagnosis").slice(0, 3) }),
  });
  return <details className="eng-details">
    <summary>Технический профиль и условия за {month}</summary>
    <form className="eng-form" onSubmit={e => { e.preventDefault(); mutation.mutate(); }}>
      <div className="eng-fields">
        <label className="field-group"><span className="field-label">Горячая вода</span>
          <SelectField aria-label="Источник горячей воды" value={draft.hot_water ?? "unknown"} onChange={e => setDraft({ ...draft, hot_water: e.target.value as Profile["hot_water"] })}>
            <option value="unknown">Требует уточнения</option><option value="none">Нет</option><option value="central">Центральная</option>
            <option value="gas">Газ</option><option value="electric">Электричество</option>
          </SelectField></label>
        <label className="field-group"><span className="field-label">Оплата тепла</span>
          <SelectField aria-label="Оплата тепла" value={draft.heating_billing ?? "unknown"} onChange={e => setDraft({ ...draft, heating_billing: e.target.value as Profile["heating_billing"] })}>
            <option value="unknown">Требует уточнения</option><option value="metered">По расходу</option><option value="fixed">Фиксированная</option>
          </SelectField></label>
        <label className="field-group"><span className="field-label">Месяцев до конца аренды</span><input type="number" min={1} max={360} className="field-input"
          value={draft.lease_months ?? ""} onChange={e => setDraft({ ...draft, lease_months: e.target.value ? Number(e.target.value) : null })} /></label>
        <label className="field-group"><span className="field-label">Градусо-сутки отопления</span><input type="number" step="any" min={0} className="field-input" value={hdd} onChange={e => setHdd(e.target.value)} /></label>
        <label className="field-group"><span className="field-label">Часы работы за месяц</span><input type="number" step="any" min={0} max={744} className="field-input" value={hours} onChange={e => setHours(e.target.value)} /></label>
        <label className="field-group"><span className="field-label">Источник условий</span><input className="field-input" value={source} maxLength={100} required={Boolean(hours || hdd)} onChange={e => setSource(e.target.value)} /></label>
      </div>
      <details className="eng-details"><summary>Пороги отклонения по ресурсам</summary><div className="eng-fields">
        {data.resources.map(({ resource }) => <label key={resource} className="field-group"><span className="field-label">{RESOURCE_NAMES[resource]}, %</span>
          <input type="number" min={5} max={100} className="field-input" value={draft.deviation_pct?.[resource] ?? 15}
            onChange={e => setDraft({ ...draft, deviation_pct: { ...draft.deviation_pct, [resource]: e.target.value || 15 } })} />
        </label>)}
      </div></details>
      <label className="field-group"><span className="field-label">Примечание к профилю</span>
        <textarea className="field-input" value={draft.note ?? ""} maxLength={1400} onChange={e => setDraft({ ...draft, note: e.target.value })} /></label>
      {mutation.isError && <ErrorState error={mutation.error} onRetry={() => void cache.invalidateQueries({ queryKey: key("engineering-diagnosis").slice(0, 3) })} />}
      <button type="submit" className="secondary-button" disabled={mutation.isPending}>Сохранить технический профиль</button>
    </form>
  </details>;
}
