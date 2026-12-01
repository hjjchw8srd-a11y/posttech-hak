import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link } from "react-router";

import { createIdempotencyKey } from "../../shared/api/client";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { REQUEST_LABELS, WORK_LABELS } from "../serviceRequests/workflowApi";
import { QuoteDetails } from "./MeasuresPanel";
import { type Plan, type PlanEffect, num, RESOURCE_NAMES, RESOURCE_UNITS, rub, useEngineeringClient } from "./engineeringApi";

export function PlansPanel({ branchId, onEdit }: { branchId: string; onEdit: (plan: Plan) => void }) {
  const { client, key, user } = useEngineeringClient();
  const cache = useQueryClient();
  const [detail, setDetail] = useState<string>();
  const attempts = useRef(new Map<string, string>());
  const path = `/engineering/branches/${branchId}/plans`;
  const query = useQuery({
    queryKey: key("engineering-plans", { branchId }),
    queryFn: ({ signal }) => client.request<Plan[]>({ method: "GET", path, signal }),
  });
  const submit = useMutation({
    mutationFn: (plan: Plan) => {
      const signature = `${plan.id}:${plan.version}`;
      if (!attempts.current.has(signature)) attempts.current.set(signature, createIdempotencyKey());
      return client.request<Plan>({ method: "POST", path: `${path}/${plan.id}/submit`, ifMatch: plan.version,
        idempotencyKey: attempts.current.get(signature), allowExplicitRetryWithSameKey: true });
    },
    onSuccess: value => {
      setDetail(value.id);
      void cache.invalidateQueries({ queryKey: key("engineering-plans", { branchId }) });
      void cache.invalidateQueries({ queryKey: key("workflow-notifications") });
    },
  });
  if (query.isPending) return <LoadingState title="Загружаем планы" />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  if (!query.data.length) return <EmptyState title="Планов ещё нет"
    description="Откройте каталог оборудования, добавьте работы в расчёт и сохраните черновик." />;
  return <section className="eng-stack">
    <h2 className="card-title">Планы отделения</h2>
    {submit.isError && <ErrorState error={submit.error} />}
    {query.data.map(plan => {
      const opened = detail === plan.id;
      const links = plan.links ?? [];
      return <article className="surface-card eng-card" key={plan.id}>
        <div className="eng-section-heading">
          <div><h3 className="card-title">{plan.plan.title}</h3>
            <p className="page-subtitle">Оценка за {plan.plan.assessment_month} · {rub(plan.calculation.investment_rub)} · {plan.plan.estimate.measures.length} поз.</p></div>
          <StatusBadge tone={links.length ? "info" : "neutral"}>{links.length ? "Передан в работу" : "Черновик"}</StatusBadge>
        </div>
        <div className="button-row">
          <button type="button" className="secondary-button" aria-expanded={opened}
            onClick={() => setDetail(opened ? undefined : plan.id)}>{opened ? "Скрыть расчёт" : "Открыть расчёт"}</button>
          {!links.length && <>
            <button type="button" className="secondary-button" onClick={() => onEdit(plan)}>Редактировать</button>
            <button type="button" className="action-button" disabled={submit.isPending}
              onClick={() => submit.mutate(plan)}>{user?.role_code === "network_owner" ? "Создать заявки" : "Отправить владельцу"}</button>
          </>}
        </div>
        {links.length > 0 && <ul className="eng-log">{links.map(link => {
          const request = link.request;
          const taskStatus = request?.data.work_status;
          return <li key={link.request_id}>
            <Link className="text-action" to={`${request?.data.task_id ? "/work-orders" : "/requests"}/${link.request_id}`}>
              {request?.title ?? plan.calculation.lines[link.index]?.title ?? "Открыть заявку"}
            </Link>
            {request && <StatusBadge tone={taskStatus === "completed" ? "success" : "neutral"}>
              {taskStatus ? WORK_LABELS[taskStatus] : REQUEST_LABELS[request.data.status]}
            </StatusBadge>}
          </li>;
        })}</ul>}
        {opened && <>
          <QuoteDetails quote={plan.calculation} />
          {links.length > 0 && <EffectPanel branchId={branchId} planId={plan.id} />}
        </>}
      </article>;
    })}
  </section>;
}

function EffectPanel({ branchId, planId }: { branchId: string; planId: string }) {
  const { client, key } = useEngineeringClient();
  const query = useQuery({
    queryKey: key("engineering-verified", { branchId, planId }),
    queryFn: ({ signal }) => client.request<PlanEffect>({
      method: "GET", path: `/engineering/branches/${branchId}/plans/${planId}/effect`, signal,
    }),
  });
  if (query.isPending) return <LoadingState title="Сверяем эффект работ" />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  const record = query.data;
  return <section className="eng-quote">
    <h3>Эффект после выполнения</h3>
    <div className="eng-chart-summary">
      <div><small>Прогноз экономии за год</small><strong>{rub(record.predicted_annual_rub)}</strong></div>
      <div><small>Фактические вложения</small><strong>{rub(record.actual_cost_rub)}</strong></div>
      <div><small>Полных месяцев для сравнения</small><strong>{record.comparable_months}</strong></div>
    </div>
    <ul className="eng-inline-list">{record.warnings.map(value => <li key={value}>{value}</li>)}</ul>
    {!!record.effects.length && <div className="eng-table-wrap"><table className="eng-table">
      <thead><tr><th>Месяц и ресурс</th><th>Факт</th><th>Ожидание без работ</th><th>Оценка экономии</th></tr></thead>
      <tbody>{record.effects.map(item => <tr key={`${item.month}:${item.resource}`}>
        <td>{item.month} · {RESOURCE_NAMES[item.resource]}</td>
        <td>{num(item.actual)} {RESOURCE_UNITS[item.resource]}</td><td>{num(item.expected_without)}</td>
        <td>{num(item.saved_quantity)} {RESOURCE_UNITS[item.resource]} · {rub(item.estimated_rub)}
          {item.interval_low != null && item.interval_high != null && <small>Диапазон {num(item.interval_low)}–{num(item.interval_high)}</small>}</td>
      </tr>)}</tbody>
    </table></div>}
  </section>;
}
