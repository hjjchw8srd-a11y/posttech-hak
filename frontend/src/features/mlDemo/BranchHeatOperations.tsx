import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";

import type { components } from "../../shared/api/schema";
import { useApiClient } from "../../shared/lib/apiContext";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { useAuth } from "../auth/authContext";
import { normalizeDecimalInput } from "../resources/resourcesApi";
import { useHeatOperations } from "./mlDemoApi";
import { heatTaskStatuses, mlMoney, mlQuantity } from "./presentation";

type Quality = components["schemas"]["HeatQualityCaseDTO"];

const qualityStatuses: Record<string, string> = {
  prepare_claim: "Готово к предъявлению",
  needs_measurements: "Нужны интервальные замеры на вводе",
  below_minimum_duration: "Нужно подтвердить длительность нарушения",
  inspect_building: "Параметры на вводе соблюдены. Проверьте здание",
  conditions_met: "Условия подачи соблюдены",
  review_contract_party: "Уточнить сторону договора",
  counterparty_confirmed: "Подтверждено контрагентом",
  received: "Перерасчёт получен",
};

export function BranchHeatOperations({ branchId, month }: { branchId: string; month: string }) {
  const client = useApiClient();
  const cache = useQueryClient();
  const { user } = useAuth();
  const query = useHeatOperations(branchId, month, true);
  const base = `/branches/${branchId}/heat-operations/${month}`;
  const isManager = user?.role_code === "manager" || user?.role_code === "admin";
  const canAssign = isManager || user?.role_code === "maintenance";
  const action = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) =>
      client.request({ method: "PUT", path, body }),
    onSuccess: async () => { await cache.invalidateQueries(); },
  });

  function setPayment(item: Quality, status: "counterparty_confirmed" | "received", amount: string) {
    action.mutate({ path: `${base}/claims/${item.episode_id}`, body: { status, amount } });
  }

  if (query.isPending) return <LoadingState title="Загрузка договора и задач" />;
  if (query.isError) return <ErrorState error={query.error} />;
  const data = query.data;
  if (!data) return null;
  const fixed = data.payment_scheme === "fixed_rent_all_inclusive";

  return (
    <section className="surface-card">
      <h2 className="card-title">Договор и действия</h2>
      <dl className="info-grid">
        <div className="info-item"><dt>Схема оплаты</dt><dd>{fixed ? "Фиксированная плата"
          : data.payment_scheme === "two_part_gcal" ? "Двухставочный тариф"
            : data.payment_scheme === "gcal_metered" ? "Переменный тариф" : "Расход отдельно не тарифицируется"}</dd></div>
        <div className="info-item"><dt>Начисление за период</dt><dd>{mlMoney(data.bill_rub)}</dd></div>
        <div className="info-item"><dt>{fixed ? "Эффект от сокращения Гкал" : "Возможный эффект регулировки"}</dt>
          <dd>{mlMoney(data.variable_savings_rub)}</dd></div>
      </dl>
      {fixed ? <p className="meta-note">Расход тепла входит в фиксированную плату за период.</p> : (
        data.variable_savings_rub && <p className="meta-note">Оценка при снижении расхода до нормы аналогов по ставке периода.</p>
      )}
      {data.quality.map((item) => (
        <section className="info-item" key={item.episode_id ?? item.contract_id}>
          <h3>Качество подачи</h3>
          <p>{qualityStatuses[item.status] ?? item.status}</p>
          <p className="meta-note">{item.contract_id} · {item.counterparty}</p>
          <dl className="info-grid">
            <div className="info-item"><dt>Подтверждено</dt><dd>{mlQuantity(item.hours, "ч")}</dd></div>
            <div className="info-item"><dt>Ставка договора</dt><dd>{item.hourly_rate
              ? `${mlMoney(item.hourly_rate)}/ч` : "—"}</dd></div>
            <div className="info-item"><dt>{item.status === "prepare_claim"
              ? "К предъявлению" : "Расчётное требование"}</dt><dd>{mlMoney(item.claim_rub)}</dd></div>
            <div className="info-item"><dt>Получено</dt><dd>{mlMoney(item.received_rub)}</dd></div>
          </dl>
          {item.draft ? <details><summary>Черновик обращения и замеры</summary>
            {item.draft.split("\n").map((line) => <p key={line}>{line}</p>)}
          </details> : null}
          {isManager && item.status === "prepare_claim" && item.episode_id ? (
            <button type="button" className="secondary-button" disabled={action.isPending}
              onClick={() => setPayment(item, "counterparty_confirmed", "0")}>Отметить подтверждение контрагента</button>
          ) : null}
          {isManager && item.status === "counterparty_confirmed" ? (
            <form className="button-row" onSubmit={(event) => {
              event.preventDefault();
              const amount = normalizeDecimalInput(String(new FormData(event.currentTarget).get("amount")), { allowZero: false });
              if (amount) setPayment(item, "received", amount);
            }}>
              <label>Фактически получено, ₽ <input className="field-input" name="amount" inputMode="decimal"
                type="number" min="0.01" max={Number(item.claim_rub)} step="0.01" required /></label>
              <button className="secondary-button" disabled={action.isPending}>Записать получение</button>
            </form>
          ) : null}
        </section>
      ))}
      {canAssign ? <div className="button-row">{data.actions.map((next) => (
        <button className="action-button" type="button" key={`${next.kind}/${next.episode_id}`}
          disabled={action.isPending}
          onClick={() => action.mutate({
            path: `${base}/tasks`, body: { kind: next.kind, episode_id: next.episode_id },
          })}>Назначить инженеру · {next.title}</button>
      ))}</div> : null}
      {action.isError ? <ErrorState error={action.error} /> : null}
      {data.tasks.map((task) => <div className="info-item" key={task.id}>
        <Link className="table-link" to={`/maintenance#${task.id}`}>{task.title}</Link>
        <p>{heatTaskStatuses[task.status]} · {task.assignee}</p>
        {task.result ? <p>{task.result}</p> : null}
      </div>)}
    </section>
  );
}
