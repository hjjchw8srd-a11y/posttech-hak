import { Link } from "react-router";

import { StatusBadge } from "../../shared/ui/StatusBadge";
import type { BranchOptionSchema } from "../branches/branchesApi";
import type { ResourceTypeSchema } from "../resources/resourcesApi";
import {
  formatCurrencyValue,
  formatMetricOrMissing,
  formatDeviation,
  formatReasonLabel,
  QUALITY_LABELS,
  QUALITY_TONES,
  type RecommendationSchema,
} from "./analyticsApi";

interface RecommendationCardProps {
  recommendation: RecommendationSchema;
  branch?: Pick<BranchOptionSchema, "id" | "postal_code">;
  resourceType?: ResourceTypeSchema;
}

export function RecommendationCard({
  recommendation,
  branch,
  resourceType,
}: RecommendationCardProps) {
  const unitLabel = resourceType?.unit_label ?? "";

  return (
    <article className="recommendation-item" aria-label={`Рекомендация ${recommendation.id}`}>
      <div className="feature-header" style={{ marginBottom: 0 }}>
        <div>
          <h3 className="card-title" style={{ marginBottom: 4 }}>
            {branch ? (
              <Link to={`/branches/${branch.id}`} className="table-link">
                Отделение {branch.postal_code}
              </Link>
            ) : (
              "Отделение"
            )}
            {resourceType ? ` · ${resourceType.name}` : ""}
          </h3>
          <p className="meta-note" style={{ marginTop: 0 }}>
            Период: {recommendation.month} · Методика {recommendation.method_version} · Ревизия{" "}
            {recommendation.source_revision}
          </p>
        </div>
        <StatusBadge tone={QUALITY_TONES[recommendation.quality]}>
          {QUALITY_LABELS[recommendation.quality]}
        </StatusBadge>
      </div>

      <p style={{ margin: 0 }}>
        <strong>Проблема:</strong> {recommendation.problem}
      </p>

      <dl className="info-grid">
        <div className="info-item">
          <dt>Факт</dt>
          <dd>
            {formatMetricOrMissing(recommendation.observed, unitLabel)}
          </dd>
        </div>
        <div className="info-item">
          <dt>Ожидаемое</dt>
          <dd>
            {recommendation.expected !== null
              ? formatMetricOrMissing(recommendation.expected, unitLabel)
              : "Недостаточно данных"}
          </dd>
        </div>
        <div className="info-item">
          <dt>Отклонение</dt>
          <dd>
            {formatDeviation(recommendation.deviation_pct)}
          </dd>
        </div>
        <div className="info-item">
          <dt>Оценка потенциала экономии</dt>
          <dd>{formatCurrencyValue(recommendation.potential_saving_rub)}</dd>
        </div>
      </dl>

      <p style={{ margin: 0 }}>
        <strong>Возможная причина (гипотеза):</strong> {recommendation.hypothesis}
      </p>
      <p style={{ margin: 0 }}>
        <strong>Рекомендуемое действие:</strong> {recommendation.action}
      </p>

      {recommendation.reason ? (
        <p className="meta-note" style={{ marginTop: 0 }}>
          Причина ограничения оценки: {formatReasonLabel(recommendation.reason)}
        </p>
      ) : null}

      <details className="details-block">
        <summary className="details-summary">Условия оценки</summary>
        <p style={{ margin: "6px 0" }}>
          <strong>Как оцениваем экономию:</strong> расход сверх ориентира сопоставимых отделений переводится в рубли по действующему тарифу. Это верхняя оценка возможной экономии при устранении всего превышения, а не гарантированное снижение платежа.
        </p>
        {recommendation.assumptions.length > 0 ? (
          <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
            {recommendation.assumptions.map((assumption, index) => (
              <li key={`${recommendation.id}-assumption-${index}`}>{assumption}</li>
            ))}
          </ul>
        ) : (
          <p className="meta-note">Дополнительные допущения не указаны.</p>
        )}
      </details>
    </article>
  );
}
