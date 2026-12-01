import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, useRef } from "react";

import { createIdempotencyKey } from "../../shared/api/client";
import { SelectField } from "../../shared/ui/SelectField";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import {
  type Catalog, type CatalogItem, type Diagnosis, type Estimate, type EstimateInput, type Measure,
  type Plan, type PlanInput, type Recommendations, type Resource,
  currentMonth, num, PHASE_NAMES, quoteTone, RESOURCE_NAMES, RESOURCE_UNITS, RESOURCES,
  rub, STATUS_LABELS, useEngineeringClient,
} from "./engineeringApi";

const ACTIONS = { maintain: "Обслужить", replace: "Заменить", install: "Установить", observe: "Наблюдать" };

type Props = {
  branchId: string; month: string; data: Diagnosis; draft: PlanInput | null;
  setDraft: (value: PlanInput) => void; editing: Plan | null;
  proposal?: { id?: string; title: string }; onPlanSaved: () => void;
};

function initDraft(month: string, proposal: Props["proposal"]): PlanInput {
  return {
    title: "План работ ОПС", assessment_month: month,
    estimate: {
      start_month: currentMonth(), horizon_months: 120, discount_rate: "0.08",
      measures: proposal ? [{
        equipment_id: proposal.id, action: "maintain", target: proposal.title.slice(0, 100),
        reason: proposal.title, quantity: 1,
      }] : [],
    },
  };
}

export function MeasuresPanel({ branchId, month, data, draft, setDraft, editing, proposal, onPlanSaved }: Props) {
  const { client, key } = useEngineeringClient();
  const cache = useQueryClient();
  const [resource, setResource] = useState<Resource | "">("");
  const [search, setSearch] = useState("");
  const [model, setModel] = useState(false);
  const [focused, setFocused] = useState(0);
  const [calculation, setCalculation] = useState<{ value: Estimate; signature: string }>();
  const attempt = useRef({ signature: "", id: "" });
  const state = draft ?? initDraft(month, proposal);
  const { estimate } = state;
  const path = `/engineering/branches/${branchId}`;
  const catalog = useQuery({
    queryKey: key("improvement-catalog"),
    queryFn: ({ signal }) => client.request<Catalog>({ method: "GET", path: "/engineering/catalog", signal }),
    staleTime: 300000,
  });
  const suggestions = useQuery({
    queryKey: key("improvement-recommendations", { branchId, month, budget: estimate.budget_limit_rub }),
    queryFn: ({ signal }) => client.request<Recommendations>({
      method: "GET", path: `${path}/recommendations`, query: {
        month, budget_rub: estimate.budget_limit_rub == null ? undefined : Number(estimate.budget_limit_rub),
      }, signal,
    }),
    enabled: model,
  });
  const calculate = useMutation({
    mutationFn: async () => ({ value: await client.request<Estimate>({
      method: "POST", path: `${path}/estimate`, query: { month: state.assessment_month }, body: estimate,
    }), signature: JSON.stringify(estimate) }),
    onSuccess: setCalculation,
  });
  const save = useMutation({
    mutationFn: () => {
      const signature = JSON.stringify(state);
      if (attempt.current.signature !== signature) attempt.current = { signature, id: createIdempotencyKey() };
      return client.request<Plan>({
        method: editing ? "PUT" : "POST", path: `${path}/plans${editing ? `/${editing.id}` : ""}`,
        body: state, ifMatch: editing?.version, idempotencyKey: attempt.current.id, allowExplicitRetryWithSameKey: true,
      });
    },
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: key("engineering-plans", { branchId }) });
      onPlanSaved();
    },
  });
  const rows = (catalog.data?.items ?? []).filter(item =>
    (!resource || item.resources.includes(resource))
    && `${item.title} ${item.application} ${item.unit}`.toLowerCase().includes(search.trim().toLowerCase()),
  );
  const setEstimate = (next: EstimateInput) => setDraft({ ...state, estimate: next });
  function add(measure: Measure | undefined) {
    if (!measure || estimate.measures.length >= 20) return;
    setFocused(estimate.measures.length);
    setEstimate({ ...estimate, measures: [...estimate.measures, measure] });
  }
  const editingIndex = Math.min(focused, Math.max(0, estimate.measures.length - 1));
  const measure = estimate.measures[editingIndex];
  const item = catalog.data?.items.find(i => i.id === measure?.catalog_id);
  const checked = calculation?.signature === JSON.stringify(estimate) ? calculation.value : null;

  return <div className="eng-stack">
    <section className="surface-card eng-card">
      <div className="eng-section-heading">
        <h2 className="card-title">Варианты для ОПС</h2>
        <button type="button" className="secondary-button" onClick={() => setModel(!model)}>
          {model ? "Скрыть рекомендации" : "Сравнить рекомендации"}
        </button>
      </div>
      {model && suggestions.isPending && <LoadingState title="Рассчитываем подходящие меры" />}
      {model && suggestions.isError && <ErrorState error={suggestions.error} onRetry={() => void suggestions.refetch()} />}
      {model && suggestions.data && <div>
        <p>Оценено {suggestions.data.considered} вариантов. Сначала показаны меры с положительной приведённой выгодой на общем горизонте.</p>
        <div className="eng-recommend">
          {suggestions.data.candidates.slice(0, 4).map(({ estimate, inputs }, index) => {
            const line = estimate.lines[0];
            if (!line) return null;
            const base = estimate.scenarios[1];
            return <article className="eng-signal" key={`${line.catalog_id}:${line.target}:${index}`}>
              <StatusBadge tone={quoteTone(estimate.status)}>{STATUS_LABELS[estimate.status]}</StatusBadge>
              <h3>{line.title}</h3>
              {line.reasons.length ? <p>{line.reasons[0]}</p> :
                <p>{rub(base?.annual_net_rub)} в год · {base?.payback_months == null ? "Окупаемость не достигнута" : `${base.payback_months} мес.`}</p>}
              <button type="button" className="secondary-button" onClick={() => add(inputs.measures[0])}>Добавить в расчёт</button>
            </article>;
          })}
        </div>
        <details className="eng-details"><summary>Остальные варианты и проверенные пакеты</summary>
          <div className="eng-table-wrap"><table className="eng-table">
            <thead><tr><th>Мера</th><th>Вывод</th><th>Приведённая выгода</th><th>Действие</th></tr></thead>
            <tbody>{suggestions.data.candidates.slice(4).map(({ estimate, inputs }, index) => (
              <tr key={`${estimate.lines[0]?.catalog_id}:${index}`}>
                <td>{estimate.lines[0]?.title}</td><td>{STATUS_LABELS[estimate.status]}<br />{estimate.reasons[0]}</td>
                <td>{estimate.reasons.length ? "—" : rub(estimate.scenarios[1]?.horizon_npv_rub)}</td>
                <td><button className="secondary-button" type="button" onClick={() => add(inputs.measures[0])}>Добавить</button></td>
              </tr>))}</tbody></table></div>
          {suggestions.data.compared_packages.length > 0 ? <ul>
            {suggestions.data.compared_packages.map(q => <li key={q.lines.map(l => l.catalog_id + l.target).join(",")}>
              {q.lines.map(l => l.title).join(" + ")} · {STATUS_LABELS[q.status]} · {rub(q.scenarios[1]?.horizon_npv_rub)}
            </li>)}
          </ul> : <p>Для сравнения пакетов нужны хотя бы две меры с денежной оценкой.</p>}
        </details>
      </div>}
    </section>

    <section className="surface-card eng-card" aria-labelledby="measure-builder">
      <div className="eng-section-heading"><h2 className="card-title" id="measure-builder">
        {editing ? "Редактирование плана" : "Расчёт и план работ"}
      </h2>
        <div className="button-row">
          <button type="button" className="secondary-button" onClick={() =>
            add({ action: "maintain", target: "Осмотр узла", quantity: 1 })}>Добавить обслуживание</button>
          <button type="button" className="secondary-button" onClick={() =>
            add({ action: "observe", target: "Наблюдение за расходом", quantity: 1 })}>Добавить наблюдение</button>
        </div>
      </div>
      {estimate.measures.length === 0 ? <p className="page-subtitle">Добавьте позицию из каталога или выберите обслуживание.</p> :
        <form className="eng-form" onSubmit={event => { event.preventDefault(); calculate.mutate(); }}>
          <div className="eng-fields">
            <label className="field-group"><span className="field-label">Название плана</span>
              <input className="field-input" required maxLength={100} value={state.title}
                onChange={event => setDraft({ ...state, title: event.target.value })} /></label>
            <label className="field-group"><span className="field-label">Начало расчёта</span>
              <input className="field-input" type="month" required value={estimate.start_month}
                onChange={event => setEstimate({ ...estimate, start_month: event.target.value })} /></label>
            <NumberField label="Горизонт, мес." min={12} max={360} integer value={estimate.horizon_months ?? 120}
              onChange={value => setEstimate({ ...estimate, horizon_months: value == null ? undefined : Number(value) })} />
            <NumberField label="Реальная ставка, %" min={0} max={100}
              value={Number(estimate.discount_rate ?? 0.08) * 100}
              onChange={value => setEstimate({ ...estimate, discount_rate: value == null ? undefined : Number(value) / 100 })} />
            <NumberField label="Месяцев до конца аренды" min={1} max={360} integer
              value={estimate.lease_months ?? data.profile.profile.lease_months}
              onChange={value => setEstimate({ ...estimate, lease_months: value == null ? null : Number(value) })} />
            <NumberField label="Лимит бюджета, ₽" value={estimate.budget_limit_rub}
              onChange={value => setEstimate({ ...estimate, budget_limit_rub: value })} />
          </div>
          <nav className="eng-tabs" aria-label="Позиции пакета">{estimate.measures.map((m, index) => (
            <button type="button" key={index} className="eng-tab" aria-current={index === editingIndex ? "page" : undefined}
              onClick={() => setFocused(index)}>{catalog.data?.items.find(i => i.id === m.catalog_id)?.title ?? ACTIONS[m.action ?? "install"]}</button>
          ))}</nav>
          {measure && <MeasureEditor key={editingIndex} item={item} measure={measure} data={data}
            onChange={next => setEstimate({ ...estimate, measures: estimate.measures.map((m, i) => i === editingIndex ? next : m) })}
            onRemove={() => setEstimate({ ...estimate, measures: estimate.measures.filter((_, i) => i !== editingIndex) })} />}
          <TariffEditor estimate={estimate} historical={data.tariffs} setEstimate={setEstimate} />
          {calculate.isError && <ErrorState error={calculate.error} />}
          {save.isError && <ErrorState error={save.error} />}
          <div className="button-row">
            <button className="action-button" type="submit" disabled={calculate.isPending || save.isPending}>Рассчитать экономию</button>
            <button className="secondary-button" type="button" disabled={!state.title.trim() || save.isPending}
              onClick={() => save.mutate()}>{editing ? "Сохранить изменения" : "Сохранить черновик"}</button>
          </div>
          {checked && <QuoteDetails quote={checked} />}
        </form>}
    </section>

    <section className="surface-card eng-card">
      <div className="eng-section-heading"><h2 className="card-title">Каталог улучшений</h2><span className="meta-note">{rows.length} позиций</span></div>
      <p className="page-subtitle">Цены за указанную единицу. Для сметы ОПС внесите предложение поставщика и стоимость работ.</p>
      <div className="eng-fields">
        <label className="field-group"><span className="field-label">Поиск по каталогу</span><input className="field-input" type="search" value={search}
          placeholder="Например, тамбур или котёл" onChange={e => setSearch(e.target.value)} /></label>
        <label className="field-group"><span className="field-label">Ресурс</span>
          <SelectField aria-label="Ресурс каталога" value={resource} onChange={e => setResource(e.target.value as Resource | "")}>
            <option value="">Все ресурсы</option>{RESOURCES.map(key => <option key={key} value={key}>{RESOURCE_NAMES[key]}</option>)}
          </SelectField></label>
      </div>
      {catalog.isPending && <LoadingState title="Загружаем каталог" />}
      {catalog.isError && <ErrorState error={catalog.error} onRetry={() => void catalog.refetch()} />}
      {catalog.data && <div className="eng-table-wrap">
        <table className="eng-table eng-catalog">
          <thead><tr><th>Мера и применимость</th><th>Оборудование</th><th>Монтаж</th><th>Срок службы</th><th>Действие</th></tr></thead>
          <tbody>{rows.map(item => (
            <tr key={item.id}>
              <th scope="row"><strong>{item.title}</strong><small>{item.unit}</small>
                <details><summary>Применимость и источники</summary><p>{item.application}</p>
                  <p>Проектные ориентиры. {item.sources?.length ? "Опорные предложения ниже." : "Уточните региональные цены."}</p>
                  {item.sources?.map(source => <p key={source.url}><a href={source.url} target="_blank" rel="noreferrer">{source.label}</a>
                    {" "}· {source.region} · {source.checked_on}</p>)}
                </details>
              </th>
              <td>{rub(item.equipment_rub.low)}–{rub(item.equipment_rub.high)}</td>
              <td>{rub(item.installation_rub.low)}–{rub(item.installation_rub.high)}</td>
              <td>{item.life_years} лет<small>{item.life_range_years.join("–")} лет</small></td>
              <td><button type="button" className="secondary-button" aria-label={`Добавить ${item.title}`}
                onClick={() => {
                  add({ catalog_id: item.id, target: item.unit, action: "install", quantity: 1 });
                  document.getElementById("measure-builder")?.scrollIntoView({ block: "nearest" });
                }}>В расчёт</button></td>
            </tr>
          ))}</tbody>
        </table>
        {rows.length === 0 && <p className="eng-info">По этому фильтру мер нет.</p>}
      </div>}
    </section>
  </div>;
}

export function NumberField({ label, value, onChange, min = 0, max, integer, placeholder, required }: {
  label: string; value?: string | number | null; onChange: (value: string | null) => void;
  min?: number; max?: number; integer?: boolean; placeholder?: string; required?: boolean;
}) {
  return <label className="field-group"><span className="field-label">{label}</span>
    <input className="field-input" type="number" step={integer ? "1" : "any"} min={min} max={max}
      required={required} placeholder={placeholder} value={value ?? ""}
      onChange={event => onChange(event.target.value || null)} />
  </label>;
}

function MeasureEditor({ item, measure, data, onChange, onRemove }: {
  item?: CatalogItem; measure: Measure; data: Diagnosis;
  onChange: (measure: Measure) => void; onRemove: () => void;
}) {
  const budget = measure.budget ?? {};
  const setBudget = (value: Measure["budget"]) => onChange({ ...measure, budget: value });
  return <fieldset className="eng-fieldset">
    <legend>{item?.title ?? ACTIONS[measure.action ?? "install"]}</legend>
    {item && <p className="page-subtitle">{item.application}. Смета за {item.unit}.</p>}
    <div className="eng-fields">
      <label className="field-group"><span className="field-label">Действие</span>
        <SelectField aria-label="Действие по мере" value={measure.action ?? "install"}
          onChange={event => onChange({ ...measure, action: event.target.value as Measure["action"] })}>
          {Object.entries(ACTIONS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </SelectField></label>
      <label className="field-group"><span className="field-label">Узел из паспорта</span>
        <SelectField aria-label="Узел из паспорта для меры" value={measure.equipment_id ?? ""}
          onChange={event => onChange({ ...measure, equipment_id: event.target.value || null,
            target: data.equipment.find(e => e.id === event.target.value)?.name.slice(0, 100) ?? measure.target })}>
          <option value="">Ввести название зоны</option>{data.equipment.map(e => <option value={e.id} key={e.id}>{e.name}</option>)}
        </SelectField></label>
      <label className="field-group"><span className="field-label">Зона или узел</span>
        <input className="field-input" required maxLength={100} value={measure.target}
          onChange={e => onChange({ ...measure, target: e.target.value })} /></label>
      <NumberField label="Количество" required min={0.001} value={measure.quantity ?? 1}
        onChange={value => onChange({ ...measure, quantity: value ?? 1 })} />
      <label className="field-group"><span className="field-label">Плановая дата</span>
        <input className="field-input" type="date" value={measure.planned_on ?? ""}
          onChange={e => onChange({ ...measure, planned_on: e.target.value || null })} /></label>
    </div>
    <label className="field-group"><span className="field-label">Обоснование для владельца</span>
      <textarea className="field-input" rows={2} maxLength={1400} value={measure.reason ?? ""}
        onChange={e => onChange({ ...measure, reason: e.target.value })} />
    </label>
    <div className="eng-fields">
      {item?.parameters?.map(field => <NumberField key={field.key} label={`${field.label}, ${field.unit}`}
        value={measure.parameters?.[field.key]} onChange={value => {
          const parameters = { ...measure.parameters };
          if (value == null) delete parameters[field.key]; else parameters[field.key] = value;
          onChange({ ...measure, parameters });
        }} />)}
      {item?.heating_based && <label className="field-group"><span className="field-label">Ресурс отопления</span>
        <SelectField aria-label="Ресурс отопления" value={measure.heating_resource ?? ""}
          onChange={e => onChange({ ...measure, heating_resource: e.target.value as Measure["heating_resource"] || null })}>
          <option value="">По паспорту ОПС</option><option value="heat">Покупное тепло</option>
          <option value="gas">Газ</option><option value="electricity">Электроотопление</option>
        </SelectField></label>}
    </div>
    {item?.id && ["18", "19", "28", "31", "33", "34", "35", "36", "37"].includes(item.id) &&
      <label className="eng-check"><input type="checkbox" checked={measure.compatibility_confirmed ?? false}
        onChange={e => onChange({ ...measure, compatibility_confirmed: e.target.checked })} /> Совместимость подтверждена осмотром</label>}
    {item?.affects_other_resources && <label className="eng-check">
      <input type="checkbox" checked={measure.ancillary_reviewed ?? false}
        onChange={e => onChange({ ...measure, ancillary_reviewed: e.target.checked })} />
      Добавочный расход других ресурсов внесён или его отсутствие подтверждено
    </label>}
    <details className="eng-details" open={item?.method === "metered" || !item ? true : undefined}>
      <summary>Помесячный профиль и расход до и после</summary>
      <p>Для каждого ряда введите 12 значений от января до декабря через пробел. Расход вводится на одну единицу меры.</p>
      <MonthlyField label="Веса сезонного профиля" value={measure.monthly_weights} onChange={value => onChange({ ...measure, monthly_weights: value })} />
      <EffectsEditor measure={measure} onChange={onChange} />
    </details>
    <details className="eng-details" open>
      <summary>Смета и срок службы</summary>
      <div className="eng-fields">
        <NumberField label="Оборудование на единицу, ₽" value={budget.equipment_rub}
          placeholder={item ? `${item.equipment_rub.low}–${item.equipment_rub.high}` : "0"}
          onChange={value => setBudget({ ...budget, equipment_rub: value })} />
        <NumberField label="Монтаж на единицу, ₽" value={budget.installation_rub}
          placeholder={item ? `${item.installation_rub.low}–${item.installation_rub.high}` : undefined}
          onChange={value => setBudget({ ...budget, installation_rub: value })} />
        <NumberField label="Доставка, демонтаж, простой и прочее, ₽" value={budget.related_rub}
          onChange={value => setBudget({ ...budget, related_rub: value ?? 0 })} />
        <NumberField label="Стоимость обычной замены для сравнения, ₽" value={budget.reference_rub}
          onChange={value => setBudget({ ...budget, reference_rub: value ?? 0 })} />
        <NumberField label="Дополнительное обслуживание всего узла, ₽/год" value={budget.annual_service_rub}
          onChange={value => setBudget({ ...budget, annual_service_rub: value })} />
        <NumberField label="Срок службы или эффекта, мес." value={budget.life_months}
          min={1} max={600} integer placeholder={item && String(item.life_years * 12)}
          onChange={value => setBudget({ ...budget, life_months: value ? Number(value) : null })} />
        <NumberField label="Интервал обслуживания, мес." value={budget.service_interval_months ?? 12}
          min={1} max={120} integer onChange={value => setBudget({ ...budget, service_interval_months: value ? Number(value) : 12 })} />
      </div>
      <label className="eng-check"><input type="checkbox" checked={budget.repeat ?? false}
        onChange={e => setBudget({ ...budget, repeat: e.target.checked })} /> Повторить меру по окончании срока</label>
      <label className="eng-check"><input type="checkbox" checked={budget.incomplete ?? false}
        onChange={e => setBudget({ ...budget, incomplete: e.target.checked })} /> Есть статьи сметы, которые нужно уточнить</label>
    </details>
    <button className="secondary-button" type="button" onClick={onRemove}>Убрать позицию</button>
  </fieldset>;
}

type Series = Array<string | number>;
function MonthlyField({ label, value, onChange }: { label: string; value?: Series | null; onChange: (values: Series | null) => void }) {
  const [text, setText] = useState(value?.join(" ") ?? "");
  const tokens = text.trim() ? text.trim().split(/\s+/).map(item => item.replace(",", ".")) : [];
  const valid = tokens.length === 0 || tokens.length === 12 && tokens.every(item => /^\d+(\.\d+)?$/.test(item));
  return <label className="field-group"><span className="field-label">{label}</span>
    <input className="field-input" inputMode="text" value={text} aria-invalid={!valid}
      onChange={e => {
        setText(e.target.value);
        const series = e.target.value.trim().split(/\s+/).map(item => item.replace(",", "."));
        if (!e.target.value.trim()) onChange(null);
        else if (series.length === 12 && series.every(item => /^\d+(\.\d+)?$/.test(item))) onChange(series);
      }} />
    {!valid && <small className="field-error">Нужно 12 неотрицательных чисел.</small>}
  </label>;
}

function EffectsEditor({ measure, onChange }: { measure: Measure; onChange: (value: Measure) => void }) {
  const [selected, setSelected] = useState<Resource>("electricity");
  const effects = measure.effects ?? [];
  const [before, setBefore] = useState<Series | null>(null);
  const [after, setAfter] = useState<Series | null>(null);
  return <div className="eng-form">
    {effects.map(effect => <div key={effect.resource} className="eng-section-heading">
      <span>{RESOURCE_NAMES[effect.resource]} · {effect.before.join(" ")} → {effect.after.join(" ")}</span>
      <button type="button" className="secondary-button" onClick={() =>
        onChange({ ...measure, effects: effects.filter(row => row.resource !== effect.resource) })}>Убрать ряд</button>
    </div>)}
    <SelectField aria-label="Ресурс помесячного расхода" value={selected} onChange={event => setSelected(event.target.value as Resource)}>
      {RESOURCES.map(resource => <option key={resource} value={resource}>{RESOURCE_NAMES[resource]}</option>)}
    </SelectField>
    <div className="eng-fields">
      <MonthlyField label={`До, ${RESOURCE_UNITS[selected]}`} onChange={setBefore} />
      <MonthlyField label={`После, ${RESOURCE_UNITS[selected]}`} onChange={setAfter} />
    </div>
    <button className="secondary-button" type="button" disabled={!before || !after} onClick={() => {
      if (before && after) onChange({ ...measure, effects: [
        ...effects.filter(item => item.resource !== selected), { resource: selected, before, after },
      ] });
    }}>Применить ряд расхода</button>
  </div>;
}

type Tariffs = NonNullable<EstimateInput["tariffs"]>;
function TariffEditor({ estimate, historical, setEstimate }: {
  estimate: EstimateInput; historical: Diagnosis["tariffs"]; setEstimate: (value: EstimateInput) => void;
}) {
  const [resource, setResource] = useState<Resource>("electricity");
  const [month, setMonth] = useState("");
  const base = estimate.tariffs?.[resource];
  const override = month ? base?.months?.[month] : base?.rate;
  const rate = override ?? historical[resource]?.rate;
  function setRate(next: NonNullable<NonNullable<Tariffs[Resource]>["rate"]> | null) {
    const tariffs = { ...estimate.tariffs };
    if (month) {
      const months = { ...base?.months };
      if (next) months[month] = next; else delete months[month];
      tariffs[resource] = { rate: base?.rate ?? historical[resource]?.rate, months };
    } else if (next) tariffs[resource] = { ...base, rate: next };
    else if (base?.months && Object.keys(base.months).length) tariffs[resource] = { months: base.months, rate: historical[resource]?.rate };
    else delete tariffs[resource];
    setEstimate({ ...estimate, tariffs });
  }
  return <details className="eng-details">
    <summary>Тарифы и договорные условия расчёта</summary>
    <p>По умолчанию используется тариф ОПС за месяц оценки. Можно задать свою ставку или ступени по договору.</p>
    <div className="eng-fields">
      <SelectField aria-label="Ресурс тарифа" value={resource} onChange={e => setResource(e.target.value as Resource)}>
        {RESOURCES.map(r => <option key={r} value={r}>{RESOURCE_NAMES[r]}</option>)}
      </SelectField>
      <SelectField aria-label="Месяц действия тарифа" value={month} onChange={e => setMonth(e.target.value)}>
        <option value="">Все месяцы</option>{Array.from({ length: 12 }, (_, i) => (
          <option key={i} value={i + 1}>{new Intl.DateTimeFormat("ru", { month: "long" }).format(new Date(2026, i, 1))}</option>
        ))}
      </SelectField>
      <SelectField aria-label="Тип тарифа" value={rate?.kind ?? ""}
        onChange={e => {
          const kind = e.target.value;
          if (!kind) setRate(null);
          else if (kind === "linear" || kind === "fixed") setRate({ kind, unit_price: kind === "linear" ? 0 : null });
          else setRate({ kind: "tiers", tiers: [{ up_to: 100, price: 0 }, { price: 0 }] });
        }}>
        <option value="">Тариф отсутствует</option><option value="linear">По объёму</option>
        <option value="fixed">Фиксированный</option><option value="tiers">Ступенчатый</option>
      </SelectField>
      <NumberField label={`Ставка, ₽/${RESOURCE_UNITS[resource]}`} value={rate?.kind === "linear" ? rate.unit_price : null}
        onChange={value => {
          if (value !== null) setRate({ kind: "linear", unit_price: value, fixed_rub: rate?.fixed_rub ?? 0 });
          else setRate(null);
        }} />
    </div>
    {rate && <p className="meta-note">{rate.reference ?? "Условия, введённые в расчёт"}</p>}
    {rate?.kind === "tiers" && <div className="eng-form">
      <div className="eng-fields">{rate.tiers?.flatMap((tier, i) => [
        ...(tier.up_to == null ? [] : [<NumberField key={`limit${i}`} label={`Граница ступени ${i + 1}`}
          value={tier.up_to} onChange={v => setRate({ ...rate, tiers: rate.tiers?.map((t, j) => i === j ? { ...t, up_to: v ?? 1 } : t) })} />]),
        <NumberField key={`price${i}`} label={`Ставка ступени ${i + 1}, ₽`} value={tier.price}
          onChange={v => setRate({ ...rate, tiers: rate.tiers?.map((t, j) => i === j ? { ...t, price: v ?? 0 } : t) })} />,
      ])}</div>
      <button type="button" className="secondary-button" onClick={() => {
        const tiers = rate.tiers ?? [];
        if (tiers.length >= 20) return;
        const upper = Number(tiers.at(-2)?.up_to ?? 0) + 100;
        setRate({ ...rate, tiers: [...tiers.slice(0, -1), { up_to: upper, price: tiers.at(-1)?.price ?? 0 }, { price: 0 }] });
      }}>Добавить ступень</button>
      <MonthlyField key={resource} label={`Объём всего счёта по месяцам, ${RESOURCE_UNITS[resource]}`}
        value={estimate.billing_baselines?.[resource]} onChange={value => {
          const billing_baselines = { ...estimate.billing_baselines };
          if (value) billing_baselines[resource] = value; else delete billing_baselines[resource];
          setEstimate({ ...estimate, billing_baselines });
        }} />
    </div>}
  </details>;
}

export function QuoteDetails({ quote }: { quote: Estimate }) {
  const base = quote.scenarios[1];
  return <section className="eng-quote">
    <div className="eng-section-heading"><h3>Оценка экономии</h3>
      <StatusBadge tone={quoteTone(quote.status)}>{STATUS_LABELS[quote.status]}</StatusBadge></div>
    <div className="eng-chart-summary">
      <div><small>Полная смета</small><strong>{rub(quote.investment_rub)}</strong></div>
      <div><small>Чистыми за первый год</small><strong>{quote.reasons.length ? "—" : rub(base?.annual_net_rub)}</strong></div>
      <div><small>Простая окупаемость</small><strong>{quote.reasons.length || !base ? "—" :
        base.payback_months == null ? "В пределах срока отсутствует" : `${base.payback_months} мес.`}</strong></div>
    </div>
    {quote.reasons.length > 0 && <ul className="eng-inline-list">{quote.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>}
    {quote.scenarios.length > 0 && <div className="eng-table-wrap"><table className="eng-table">
      <thead><tr><th>Сценарий</th><th>Вложения к сравнению</th><th>Чистыми за год</th><th>Приведённая выгода (NPV)</th><th>Окупаемость</th></tr></thead>
      <tbody>{quote.scenarios.map(s => <tr key={s.name}><td>{PHASE_NAMES[s.name]}</td><td>{rub(s.investment_rub)}</td>
        <td>{quote.reasons.length ? "—" : rub(s.annual_net_rub)}</td>
        <td>{quote.reasons.length ? "—" : rub(s.horizon_npv_rub)}</td><td>{!quote.reasons.length && s.payback_months != null ? `${s.payback_months} мес.` : "—"}</td></tr>)}</tbody>
    </table></div>}
    <p className="meta-note">Горизонт {quote.horizon_months} мес. Ставка {num(Number(quote.discount_rate) * 100)}%. Вложения резервируются в начале расчёта.</p>
    <details className="eng-details"><summary>Состав сметы и натуральный эффект</summary>
      {quote.lines.map((line, index) => <div className="eng-signal" key={index}>
        <strong>{line.title} · {line.target}</strong>
        <p>Оборудование {rub(line.cost.equipment)}, монтаж {rub(line.cost.installation)}, прочие работы {rub(line.cost.related)}.</p>
        <p>Обслуживание {rub(line.cost.annual_service)}/год. Срок {line.cost.life_months} мес.{line.cost.provisional && " Часть сметы взята из проектных допущений."}</p>
        {line.break_even_hours != null && <p>Безубыточность по времени работы от {num(line.break_even_hours, 0)} ч/год.</p>}
        {line.effects.map(effect => <p key={effect.resource}>{RESOURCE_NAMES[effect.resource]} · {num(effect.before)} → {num(effect.after)} {RESOURCE_UNITS[effect.resource]}</p>)}
      </div>)}
      {quote.first_year.some(row => row.resources.length) && <div className="eng-table-wrap">
        <table className="eng-table"><thead><tr><th>Месяц</th><th>Экономия ресурсов пакета</th><th>Чистый поток</th></tr></thead>
          <tbody>{quote.first_year.map(row => <tr key={row.month}><td>{row.month}</td>
            <td>{row.resources.map(effect => `${RESOURCE_NAMES[effect.resource]} ${num(effect.savings)} ${RESOURCE_UNITS[effect.resource]}`).join(", ") || "—"}</td>
            <td>{quote.reasons.length ? "—" : rub(row.net_rub)}</td>
          </tr>)}</tbody></table>
      </div>}
    </details>
  </section>;
}
