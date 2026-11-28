import { Link } from "react-router";

import { StatusBadge } from "../../shared/ui/StatusBadge";
import { useAuth } from "../auth/authContext";
import type { BranchSchema } from "../branches/branchesApi";
import type { ResourceTypeSchema } from "../resources/resourcesApi";
import {
  formatCurrencyValue,
  formatDeviation,
  formatReasonLabel,
  QUALITY_LABELS,
  QUALITY_TONES,
  type RecommendationSchema,
} from "./analyticsApi";

interface RecommendationCardProps {
  recommendation: RecommendationSchema;
  branch?: BranchSchema;
  resourceType?: ResourceTypeSchema;
}

export function RecommendationCard({
  recommendation,
  branch,
  resourceType,
}: RecommendationCardProps) {
  const unitLabel = resourceType?.unit_label ?? "";
  const { user } = useAuth();
  const showTechnical = user?.role_code === "admin" || user?.role_code === "maintenance";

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
            {recommendation.observed} {unitLabel}
          </dd>
        </div>
        <div className="info-item">
          <dt>Ожидаемое</dt>
          <dd>
            {recommendation.expected !== null
              ? `${recommendation.expected} ${unitLabel}`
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

      <details className="details-block" open>
        <summary className="details-summary">Условия оценки</summary>
        {showTechnical ? <p style={{ margin: "6px 0" }}>
          <strong>Формула:</strong> {recommendation.formula}
        </p> : null}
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
