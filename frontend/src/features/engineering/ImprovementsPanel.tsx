import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import {
  type Diagnosis, type EstimateInput, type Measure, type Resource,
  num, RESOURCE_NAMES, rub, useImprovementCatalog, useImprovementRecommendations,
} from "./engineeringApi";

type Props = {
  branchId: string;
  month: string;
  data: Diagnosis;
  resource: string | null;
  budget?: EstimateInput["budget_limit_rub"];
  draftBlocked: boolean;
  onResource: (resource: Resource) => void;
  onAdd: (measure: Measure, startMonth: string) => void;
  onCatalog: () => void;
};

export function ImprovementsPanel({
  branchId, month, data, resource, budget, draftBlocked, onResource, onAdd, onCatalog,
}: Props) {
  const excess = data.resources.filter(row => row.status === "watch" || row.status === "decline");
  const selected = excess.find(row => row.resource === resource) ?? excess[0];
  const suggestions = useImprovementRecommendations(branchId, month, Boolean(selected), budget);
  const catalog = useImprovementCatalog(Boolean(selected));
  const point = selected?.points.at(-1);
  const options = (suggestions.data?.candidates ?? []).flatMap(({ estimate, inputs }, index) => {
    const measure = inputs.measures[0];
    const line = estimate.lines[0];
    if (!selected || !line?.catalog_id || !measure || !["install", "replace"].includes(measure.action)) return [];
    const item = catalog.data?.items.find(entry => entry.id === line.catalog_id);
    if (!item || item.method === "monitor" || !item.resources.includes(selected.resource)) return [];
    const base = estimate.scenarios.find(scenario => scenario.name === "base");
    const payback = base?.payback_months;
    const reasons = estimate.reasons;
    const relevantEffect = line.effects.some(effect =>
      effect.resource === selected.resource && Number(effect.savings) > 0);
    const meritsRecommendation = !reasons.length && estimate.status !== "inapplicable"
      && estimate.within_budget !== false && relevantEffect && Number(base?.annual_net_rub) > 0
      && payback != null && payback < line.cost.life_months;
    return [{
      item, line, measure, base, reasons, meritsRecommendation, startMonth: inputs.start_month,
      key: `${line.catalog_id}:${measure.equipment_id ?? index}`,
    }];
  });
  const recommended = options.filter(option => option.meritsRecommendation).sort((a, b) =>
    Number(a.base?.payback_months) - Number(b.base?.payback_months)
    || Number(b.base?.annual_net_rub) - Number(a.base?.annual_net_rub));
  const toCheck = options.filter(option => option.line.status === "missing" && option.reasons.length);
  const average = recommended.length > 1
    ? recommended.reduce((sum, option) => sum + Number(option.base?.payback_months), 0) / recommended.length
    : null;

  return <section className="surface-card eng-card eng-improvements" aria-labelledby="ops-improvement-title">
    <div className="eng-section-heading">
      <h2 className="card-title" id="ops-improvement-title">Рекомендации по перерасходу</h2>
      <button type="button" className="secondary-button" onClick={onCatalog}>Открыть каталог и расчёт</button>
    </div>
    {!selected ? <p className="eng-info">{data.resources.some(row => row.status === "normal")
      ? "За выбранный месяц диагностика не выявила перерасхода."
      : "Для выявления перерасхода выберите месяц с подтверждёнными показаниями и прогнозом."}</p> : <>
      {excess.length > 1 && <div className="eng-tabs" role="group" aria-label="Ресурсы с перерасходом">
        {excess.map(row => <button key={row.resource} type="button" className="eng-tab"
          aria-pressed={row.resource === selected.resource} onClick={() => onResource(row.resource)}>
          {RESOURCE_NAMES[row.resource]}
        </button>)}
      </div>}
      <p className="eng-info"><strong>{RESOURCE_NAMES[selected.resource]}</strong>
        {" · "}Расход {num(point?.actual)} {selected.unit} при ожидаемых {num(point?.expected)} {selected.unit}.
        {selected.status === "decline" && " Превышение держится два месяца."}
      </p>
      {suggestions.isPending || catalog.isPending ? <LoadingState title="Подбираем оборудование для ОПС" />
        : suggestions.isError || catalog.isError
          ? <ErrorState error={suggestions.error ?? catalog.error} onRetry={() => {
            if (suggestions.isError) void suggestions.refetch();
            if (catalog.isError) void catalog.refetch();
          }} />
          : <>
            <p className="page-subtitle">Вложения включают монтаж. Чистая экономия за первый год учитывает обслуживание и тариф ОПС.</p>
            {draftBlocked && <p className="eng-info">Откройте расчёт, чтобы завершить текущий черновик или освободить в нём место.</p>}
            {average != null && <p className="meta-note">Средняя окупаемость отобранных мер {num(average, 1)} мес.</p>}
            {recommended.length ? <ul className="eng-improvement-list">{recommended.map(option => (
              <li key={option.key} className="eng-improvement">
                <div className="eng-section-heading">
                  <div><h3>{option.line.title}</h3><p>{option.line.target}</p></div>
                  <button type="button" className="secondary-button" disabled={draftBlocked}
                    onClick={() => onAdd(option.measure, option.startMonth)}>Добавить в расчёт</button>
                </div>
                <dl className="eng-improvement-metrics">
                  <div><dt>Вложения</dt><dd>{rub(option.line.cost.total)}</dd></div>
                  <div><dt>Чистая экономия за год</dt><dd>{rub(option.base?.annual_net_rub)}</dd></div>
                  <div><dt>Окупаемость</dt><dd>{option.base?.payback_months} мес.</dd></div>
                  <div><dt>Срок службы</dt><dd>{option.line.cost.life_months} мес.</dd></div>
                </dl>
                <p className="meta-note">{option.measure.reason || option.item.application}</p>
              </li>
            ))}</ul> : <p className="eng-info">Пока нет мер с расчётной окупаемостью раньше срока службы.</p>}
            {recommended.length > 0 && <p className="meta-note">Экономия и окупаемость указаны по базовому сценарию. Проверьте цены и условия монтажа перед согласованием.</p>}
            {toCheck.length > 0 && <details className="eng-details" open={!recommended.length}>
              <summary>Оборудование, для которого нужны замеры и условия расчёта</summary>
              <ul className="eng-improvement-list">{toCheck.map(option => (
                <li key={option.key} className="eng-improvement eng-improvement-check">
                  <div className="eng-section-heading">
                    <div><h3>{option.line.title}</h3><p>{option.item.application}</p></div>
                    <button type="button" className="secondary-button" disabled={draftBlocked}
                      onClick={() => onAdd(option.measure, option.startMonth)}>Уточнить в расчёте</button>
                  </div>
                  <p className="meta-note">Ориентир с монтажом {rub(option.line.cost.total)} · Срок службы {option.line.cost.life_months} мес.</p>
                  <details><summary>Чего не хватает для оценки</summary>
                    <ul className="eng-inline-list">{option.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>
                  </details>
                </li>
              ))}</ul>
            </details>}
          </>}
    </>}
  </section>;
}
