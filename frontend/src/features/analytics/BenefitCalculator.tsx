import { SelectField } from "../../shared/ui/SelectField";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { useAuth } from "../auth/authContext";
import { MonthInput } from "./MonthInput";
import {
  DEFAULT_ANALYTICS_MONTH,
  UNIT_LABELS,
  fetchBenefit,
  isValidIsoMonth,
  type BenefitSchema,
} from "./analyticsApi";

const MONEY = new Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB" });
const NUMBER = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const REASONS: Record<string, string> = {
  no_peers: "Недостаточно данных для сравнения с другими ОПС.",
  missing_visitors: "Для сравнения расхода воды нужна посещаемость.",
  missing_area: "Для сравнения нужна площадь отделения.",
  missing_readings: "Нет достоверных показаний на границах месяца.",
  month_open: "Расчёт по факту доступен после закрытия месяца.",
  forecast_unavailable: "Для этого отделения, ресурса и месяца прогноз отсутствует.",
};
const RESOURCES = [
  ["heat", "Тепло"], ["electricity", "Электричество"], ["water", "Вода"], ["gas", "Газ"],
] as const;
type DemoResource = typeof RESOURCES[number][0];

function BenefitResult({ item }: { item: BenefitSchema }) {
  const unit = UNIT_LABELS[item.unit as keyof typeof UNIT_LABELS] ?? item.unit;
  const quantity = (value: string | null) =>
    value === null ? "—" : `${NUMBER.format(Number(value))} ${unit}`;
  const rubles = (value: string | null) => value === null ? "—" : MONEY.format(Number(value));
  const hasEstimate = item.excess !== null;
  return (
    <article className="recommendation-item">
      <h3 className="card-title">{item.resource_name} · ОПС {item.branch_label}</h3>
      <dl className="info-grid">
        <div className="info-item">
          <dt>{item.mode === "actual" ? "Фактический расход" : "Прогноз расхода"}</dt>
          <dd>{quantity(item.quantity)}</dd>
        </div>
        <div className="info-item"><dt>Ориентир</dt><dd>{quantity(item.expected)}</dd></div>
        <div className="info-item"><dt>Перерасход</dt><dd>{quantity(item.excess)}</dd></div>
        <div className="info-item">
          <dt>Тариф</dt>
          <dd>{item.tariff !== null ? `${NUMBER.format(Number(item.tariff))} ₽/${unit}` : "—"}</dd>
        </div>
        <div className="info-item">
          <dt>Стоимость перерасхода</dt><dd>{rubles(item.amount_rub)}</dd>
        </div>
        <div className="info-item">
          <dt>Экономия при устранении {item.fraction_pct}%</dt><dd>{rubles(item.saving_rub)}</dd>
        </div>
      </dl>
      {item.reason && <p>{REASONS[item.reason] ?? item.reason}</p>}
      {hasEstimate && (
        <>
          <p>
            {item.leader_label === item.branch_label
              ? "У этого ОПС минимальный удельный расход в группе."
              : `Ориентир — ОПС ${item.leader_label}.`}
            {" "}Подходящих аналогов: {item.peer_count}.
            База сравнения — {item.denominator}.
            {item.peer_count === 1 && " Оценка основана на одном аналоге."}
          </p>
          <p className="meta-note">
            Сравниваем отделения похожей площади и одного типа.
            {item.is_demo ? " Учитываем населённый пункт и график работы."
              : " Учитываем климатическую зону и число рабочих часов в неделю."}
            {["heat", "gas"].includes(item.resource) && " Учитываем также вид отопления."}
          </p>
          {item.tariff_status === "fixed" && <p>При фиксированной оплате счёт не снизится.</p>}
          {item.tariff_status === "changed" && item.amount_rub === null && (
            <p>Тариф менялся. Для денежной оценки нужны данные о перерасходе по каждому тарифу.</p>
          )}
          {item.tariff_status === "missing" && item.amount_rub === null && (
            <p>Денежная оценка появится после добавления тарифа за этот месяц.</p>
          )}
          {item.evidence && <p><strong>Наблюдение.</strong> {item.evidence}</p>}
          {item.hypothesis && <p><strong>Возможная причина.</strong> {item.hypothesis}</p>}
          {item.action && <p><strong>Что проверить.</strong> {item.action}</p>}
          {item.tariff !== null && (
            <p className="meta-note">Стоимость перерасхода = перерасход × тариф.
              Экономия зависит от выбранной доли, которую получится устранить.</p>
          )}
        </>
      )}
    </article>
  );
}

export function BenefitCalculator({ branchId }: { branchId?: string }) {
  const demo = branchId === undefined;
  const [month, setMonth] = useState(demo ? "2025-01" : DEFAULT_ANALYTICS_MONTH);
  const [demoBranch, setDemoBranch] = useState("OPS-0057");
  const [resource, setResource] = useState<DemoResource>("heat");
  const [mode, setMode] = useState<"actual" | "forecast">("actual");
  const [fraction, setFraction] = useState(100);
  const client = useApiClient();
  const { user } = useAuth();
  const scope = { userId: user?.id ?? "anonymous", scopeRevision: user?.version ?? 0 };
  const params = { month, branch_id: branchId, demo_branch: demo ? demoBranch : undefined,
    resource, mode, fraction_pct: fraction };
  const valid = isValidIsoMonth(month) && (!demo || /^OPS-[0-9]{4}$/.test(demoBranch));
  const query = useQuery({
    queryKey: scopedQueryKey(scope, "benefit", params),
    queryFn: ({ signal }) => fetchBenefit(client, params, signal),
    enabled: valid && Boolean(user),
  });

  return (
    <section className="surface-card">
      <h2 className="card-title">{demo ? "Демо калькулятора выгоды" : "Калькулятор выгоды"}</h2>
      <div className="info-grid">
        <label className="field-label">
          Месяц
          <MonthInput value={month} min={demo ? "2023-01" : undefined}
            max={demo ? "2025-12" : undefined} onChange={setMonth} />
        </label>
        <label className="field-label">
          Устранить перерасход
          <SelectField value={fraction} onChange={(e) => setFraction(Number(e.target.value))}>
            {[25, 50, 75, 100].map((value) => <option key={value} value={value}>{value}%</option>)}
          </SelectField>
        </label>
        {demo && (
          <>
            <label className="field-label">
              ОПС
              <input value={demoBranch} placeholder="OPS-0057"
                onChange={(e) => setDemoBranch(e.target.value.toUpperCase())} />
            </label>
            <label className="field-label">
              Ресурс
              <SelectField value={resource} onChange={(e) => setResource(e.target.value as DemoResource)}>
                {RESOURCES.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </SelectField>
            </label>
            <label className="field-label">
              Режим
              <SelectField value={mode} onChange={(e) => setMode(e.target.value as typeof mode)}>
                <option value="actual">Факт</option>
                <option value="forecast">Прогноз</option>
              </SelectField>
            </label>
          </>
        )}
      </div>
      {demo ? (
        <p className="meta-note">
          Синтетическая сеть v2. Прогнозы Ridge + LightGBM доступны за 2025 год,
          при известной синтетической погоде месяца. Для примера прогноза выберите OPS-0004.
        </p>
      ) : (
        <p className="meta-note">
          Сравнение рассчитывается по закрытым показаниям за выбранный месяц.
          Прогноз доступен в <Link to="/analytics/benefit-demo">демонстрационной сети</Link>.
        </p>
      )}
      {!valid && <p role="status">Укажите месяц и корректный код отделения.</p>}
      {valid && query.isLoading && <LoadingState title="Рассчитываем перерасход" />}
      {valid && query.isError && <ErrorState error={query.error} onRetry={() => void query.refetch()} />}
      {query.data?.items.length === 0 && <EmptyState title="Нет данных"
        description="За выбранный месяц у отделения нет активных приборов по этим ресурсам." />}
      {query.data?.items.map((item) => <BenefitResult key={item.resource_name} item={item} />)}
    </section>
  );
}
