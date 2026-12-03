import { Component, lazy, Suspense, type ReactNode } from "react";

import { StatusBadge } from "../../shared/ui/StatusBadge";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { DatasetForecast } from "./DatasetForecast";
import { useBranchDataset } from "./branchDataset";
import {
  formatCurrencyValue,
  formatMetricOrMissing,
  QUALITY_LABELS,
  QUALITY_TONES,
  UNIT_LABELS,
  type DashboardSchema,
} from "./analyticsApi";

const CostsChart = lazy(() => import("./OverviewCharts"));

class ChartErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    return this.state.failed
      ? <p role="status">График недоступен. Данные по месяцам приведены в таблице.</p>
      : this.props.children;
  }
}

export function CostDynamics({ dashboard, employeeBranchId }: {
  dashboard: DashboardSchema;
  employeeBranchId?: string;
}) {
  const dataset = useBranchDataset(employeeBranchId, dashboard.month);

  return <div className="space-y-4">
    <section className="surface-card overview-charts" aria-labelledby="costs-dynamics-heading">
      <article>
        <h2 id="costs-dynamics-heading" className="card-title">Динамика расходов</h2>
        <ChartErrorBoundary><Suspense fallback={<LoadingState title="Загрузка графика расходов" />}>
          <CostsChart dynamics={dashboard.dynamics} />
        </Suspense></ChartErrorBoundary>
      </article>
      <article>
        <h2 className="card-title">Расходы по категориям</h2>
        <p className="meta-note">
          Данные о стоимости: {dashboard.complete_count} из {dashboard.total_count} записей.
        </p>
        {dashboard.costs.length ? <div className="overview-resource-list">
          {dashboard.costs.map(part => <div key={part.resource_id} className="cost-category">
            <div>
              <strong>{part.name}</strong>
              {part.quantity !== null ? <p className="meta-note">{formatMetricOrMissing(part.quantity, UNIT_LABELS[part.unit])}</p> : null}
            </div>
            <div className="cost-category-value">
              {formatCurrencyValue(part.cost_rub ?? (part.quality === "partial" ? part.known_total_rub : null))}
              {part.quality === "partial" ? <small>Часть начислений</small> : null}
            </div>
          </div>)}
        </div> : <p className="meta-note">Нет расходов за выбранный период.</p>}
      </article>
      <details className="section-disclosure overview-dynamics-details">
        <summary>Начисления по месяцам</summary>
        <div className="table-scroll"><table className="data-table" aria-label="Начисления по месяцам">
          <thead><tr><th>Месяц</th><th className="num-cell">Полная стоимость</th><th className="num-cell">Подтверждённая сумма</th><th>Качество</th></tr></thead>
          <tbody>{dashboard.dynamics.map(period => <tr key={period.month}>
            <td>{period.month}</td>
            <td className="num-cell">{formatCurrencyValue(period.cost_rub)}</td>
            <td className="num-cell">{period.quality === "insufficient" && Number(period.known_total_rub) === 0
              ? "—" : formatCurrencyValue(period.known_total_rub)}</td>
            <td><StatusBadge tone={QUALITY_TONES[period.quality]}>{QUALITY_LABELS[period.quality]}</StatusBadge></td>
          </tr>)}</tbody>
        </table></div>
      </details>
    </section>
    {employeeBranchId && dataset.isError ? <ErrorState error={dataset.error} onRetry={() => void dataset.refetch()} />
      : dataset.data ? <DatasetForecast dataset={dataset.data} month={dashboard.month} />
      : null}
  </div>;
}
