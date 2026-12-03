import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { SelectField } from "../../shared/ui/SelectField";
import { ErrorState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { type BranchList, type ClosureInput, type ClosureResult, num, rub, useEngineeringClient } from "./engineeringApi";
import { NumberField } from "./MeasuresPanel";
import "./engineering.css";

const LABELS = {
  investigate: "Нужны данные для обследования",
  review_closure: "Рассмотреть перенос обслуживания",
  keep: "Сохранить обслуживание на месте",
  blocked: "Действуют ограничения доступности",
};
const SCORES: Record<string, string> = {
  keep: "Оставить и обслуживать", improve: "Пакет улучшений", relocate: "Новое помещение или формат",
  transfer: "Перенос обслуживания", transfer_conservative: "Перенос · консервативная оценка",
};
const RETAINED = [
  ["capital_rub", "Вложения и разовые расходы, ₽"],
  ["annual_cost_rub", "Ежегодные расходы, ₽"],
  ["annual_contribution_rub", "Годовой маржинальный вклад, ₽"],
] as const;
const TRANSFER = [
  ["exit_rub", "Выход из помещения, ₽"], ["move_rub", "Переезд, ₽"],
  ["lease_obligations_rub", "Обязательства по аренде, ₽"],
  ["annual_remaining_cost_rub", "Остающиеся расходы, ₽/год"],
  ["annual_destination_cost_rub", "Дополнительные расходы точки переноса, ₽/год"],
  ["annual_retained_contribution_rub", "Маржинальный вклад после потери части спроса, ₽/год"],
  ["conservative_extra_cost_rub", "Дополнительный риск, ₽/год"],
] as const;

export function ClosurePanel({ branchId, month }: { branchId: string; month: string }) {
  const { client, key } = useEngineeringClient();
  const [draft, setDraft] = useState<ClosureInput>({ month, horizon_years: 5, discount_rate: "0.08" });
  const [alternative, setAlternative] = useState("");
  const endpoint = `/engineering/branches/${branchId}/closure-assessment`;
  const query = useQuery({
    queryKey: key("closure-destinations", { alternative }),
    enabled: Boolean(draft.transfer),
    queryFn: ({ signal }) => client.request<BranchList>({
      method: "GET", path: "/engineering/branches", query: { q: alternative, limit: 50 }, signal,
    }),
  });
  const evaluate = useMutation({
    mutationFn: (body: ClosureInput) =>
      client.request<ClosureResult>({ method: "POST", path: endpoint, body: { ...body, month } }),
  });
  const transfer = draft.transfer;
  function enable(key: "keep" | "improve" | "relocate", active: boolean) {
    setDraft({ ...draft, [key]: active ? { capital_rub: 0, annual_cost_rub: 0, annual_contribution_rub: 0 } : null });
  }
  return <section className="surface-card eng-card">
    <div className="eng-section-heading"><h2 className="card-title">Сценарии обслуживания</h2>
      <button className="secondary-button" type="button" disabled={evaluate.isPending}
        onClick={() => evaluate.mutate({ month })}>Проверить наличие данных</button></div>
    <p className="page-subtitle">Сравните затраты сети на сохранение ОПС и перенос потока. Нужны данные за 12 полных месяцев и оценка доступности.</p>
    <form className="eng-form" onSubmit={e => { e.preventDefault(); evaluate.mutate(draft); }}>
      <div className="eng-fields">
        <NumberField label="Горизонт, лет" min={1} max={30} integer value={draft.horizon_years} onChange={v => setDraft({ ...draft, horizon_years: Number(v ?? 5) })} />
        <NumberField label="Реальная ставка, %" min={0} max={100} value={Number(draft.discount_rate) * 100}
          onChange={v => setDraft({ ...draft, discount_rate: Number(v ?? 8) / 100 })} />
      </div>
      {(["keep", "improve", "relocate"] as const).map(kind => <fieldset className="eng-fieldset" key={kind}>
        <legend>{SCORES[kind]}</legend>
        <label className="eng-check"><input type="checkbox" checked={Boolean(draft[kind])}
          onChange={e => enable(kind, e.target.checked)} /> Ввести финансовые данные</label>
        {draft[kind] ? <div className="eng-fields">
          {RETAINED.map(([id, label]) => <NumberField key={id} label={label}
            value={draft[kind]?.[id]} onChange={v => {
              const values = draft[kind];
              if (values) setDraft({ ...draft, [kind]: { ...values, [id]: v ?? 0 } });
            }} />)}
        </div> : kind !== "keep" && <label className="field-group">
          <span className="field-label">Почему вариант недоступен</span>
          <input className="field-input" value={draft[`${kind}_unavailable_reason`] ?? ""}
            onChange={e => setDraft({ ...draft, [`${kind}_unavailable_reason`]: e.target.value })} maxLength={1400} />
        </label>}
      </fieldset>)}
      <fieldset className="eng-fieldset"><legend>Перенос в другое ОПС</legend>
        <label className="eng-check"><input type="checkbox" checked={Boolean(transfer)} onChange={e => setDraft({
          ...draft, transfer: e.target.checked ? {
            destination_id: "", exit_rub: 0, move_rub: 0, lease_obligations_rub: 0,
            annual_remaining_cost_rub: 0, annual_destination_cost_rub: 0, annual_retained_contribution_rub: 0,
            conservative_extra_cost_rub: 0, monthly_capacity: 0, travel_minutes: 0, max_travel_minutes: 0,
            preserves_services: false, accessible: false, mandatory_presence: false,
          } : null,
        })} /> Ввести альтернативное отделение</label>
        {transfer && <>
          <div className="eng-fields">
            <label className="field-group"><span className="field-label">Поиск точки переноса</span>
              <input className="field-input" placeholder="Индекс или адрес" value={alternative}
                onChange={e => setAlternative(e.target.value)} /></label>
            <label className="field-group"><span className="field-label">Отделение, которое примет поток</span>
              <SelectField aria-label="Отделение для переноса" required value={transfer.destination_id}
                onChange={e => setDraft({ ...draft, transfer: { ...transfer, destination_id: e.target.value } })}>
                <option value="">Выберите ОПС</option>
                {query.data?.items.filter(item => item.id !== branchId).map(item =>
                  <option value={item.id} key={item.id}>{item.postal_code} · {item.address}</option>)}
              </SelectField>
            </label>
            {TRANSFER.map(([id, label]) => <NumberField key={id} label={label} value={transfer[id]}
              onChange={v => setDraft({ ...draft, transfer: { ...transfer, [id]: v ?? 0 } })} />)}
            {([
              ["monthly_capacity", "Свободная мощность, посещений в месяц"],
              ["travel_minutes", "Время пути, мин."],
              ["max_travel_minutes", "Предельное время пути, мин."],
            ] as const).map(([id, label]) => <NumberField key={id} label={label} integer value={transfer[id]}
              onChange={v => setDraft({ ...draft, transfer: { ...transfer, [id]: Number(v ?? 0) } })} />)}
          </div>
          {([
            ["preserves_services", "Обязательные услуги сохраняются"],
            ["accessible", "Точка доступна маломобильным клиентам"],
            ["mandatory_presence", "Требуется сохранить отделение в этой точке"],
          ] as const).map(([id, label]) => <label className="eng-check" key={id}>
            <input type="checkbox" checked={transfer[id]} onChange={e => setDraft({ ...draft, transfer: { ...transfer, [id]: e.target.checked } })} /> {label}
          </label>)}
        </>}
      </fieldset>
      <button type="submit" className="action-button" disabled={evaluate.isPending || Boolean(transfer && !transfer.destination_id)}>Сравнить сценарии</button>
    </form>
    {evaluate.isError && <ErrorState error={evaluate.error} />}
    {evaluate.data && <section className="eng-quote">
      <StatusBadge tone={evaluate.data.status === "blocked" ? "danger" : "info"}>{LABELS[evaluate.data.status]}</StatusBadge>
      <p>Подтверждённые месяцы {evaluate.data.full_months} из 12. Пиковый поток {num(evaluate.data.peak_monthly_visitors, 0)} посещений.</p>
      {evaluate.data.destination && <p>Точка переноса · {evaluate.data.destination}</p>}
      {evaluate.data.screen_percentiles && <p>Расходы на посетителя по полугодиям · {evaluate.data.screen_percentiles.map(v => num(v, 0)).join(" / ")} перцентиль.</p>}
      <ul className="eng-inline-list">{evaluate.data.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>
      <dl className="eng-finance-list">{Object.entries(evaluate.data.scores_rub).map(([id, value]) =>
        <div key={id}><dt>{SCORES[id]}</dt><dd>{rub(value)}</dd></div>)}</dl>
    </section>}
  </section>;
}
