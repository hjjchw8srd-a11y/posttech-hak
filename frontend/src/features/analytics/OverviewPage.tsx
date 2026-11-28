import { useQuery } from "@tanstack/react-query";
import { Component, lazy, Suspense, useCallback, useMemo, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";

import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { formatUserScopeSummary } from "../../shared/lib/roles";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { useAuth } from "../auth/authContext";
import {
  fetchAllBranches,
  fetchRegions,
  fetchSettlements,
} from "../branches/branchesApi";
import "../branches/feature-layout.css";
import {
  LeaderboardSection,
  type LeaderboardFilterState,
} from "../leaderboard/LeaderboardSection";
import { pickDefaultMetricForResource } from "../leaderboard/leaderboardApi";
import { fetchResourceTypes } from "../resources/resourcesApi";
import "./analytics-layout.css";
import {
  DEFAULT_ANALYTICS_MONTH,
  fetchDashboard,
  fetchRecommendations,
  formatCurrencyValue,
  formatReasonLabel,
  isValidIsoMonth,
  QUALITY_LABELS,
  QUALITY_TONES,
  UNIT_LABELS,
} from "./analyticsApi";
import { RecommendationCard } from "./RecommendationCard";

const LazyOverviewCharts = lazy(() => import("./OverviewCharts"));

interface ChartErrorBoundaryState {
  hasError: boolean;
}

class ChartErrorBoundary extends Component<{ children: ReactNode }, ChartErrorBoundaryState> {
  state: ChartErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ChartErrorBoundaryState {
    return { hasError: true };
  }

  render() {
    if (this.state.hasError) {
      return (
        <p className="meta-note" role="status">
          Не удалось отобразить интерактивный график. Используйте табличное резюме ниже.
        </p>
      );
    }
    return this.props.children;
  }
}

export function OverviewPage() {
  const client = useApiClient();
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const monthParam = searchParams.get("month") ?? DEFAULT_ANALYTICS_MONTH;
  const regionParam = searchParams.get("region_id") ?? "";
  const settlementParam = searchParams.get("settlement_id") ?? "";
  const branchParam = searchParams.get("branch_id") ?? "";
  const resourceParam = searchParams.get("resource_id") ?? "";

  const isMonthValid = isValidIsoMonth(monthParam);

  const scope = useMemo(
    () => ({
      userId: user?.id ?? "anonymous",
      scopeRevision: user?.version ?? 0,
    }),
    [user?.id, user?.version],
  );

  const regionsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "regions", { all: true }),
    queryFn: ({ signal }) => fetchRegions(client, {}, signal),
    enabled: Boolean(user),
  });

  const settlementsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "settlements", { all: true }),
    queryFn: ({ signal }) => fetchSettlements(client, {}, signal),
    enabled: Boolean(user),
  });

  const branchesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "branches", { all: true }),
    queryFn: ({ signal }) => fetchAllBranches(client, signal),
    enabled: Boolean(user),
  });

  const resourceTypesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "resource-types", { all: true }),
    queryFn: ({ signal }) => fetchResourceTypes(client, signal),
    enabled: Boolean(user),
  });

  const regions = useMemo(() => regionsQuery.data?.items ?? [], [regionsQuery.data?.items]);
  const settlements = useMemo(
    () => settlementsQuery.data?.items ?? [],
    [settlementsQuery.data?.items],
  );
  const branches = useMemo(() => branchesQuery.data?.items ?? [], [branchesQuery.data?.items]);
  const resourceTypes = useMemo(
    () => resourceTypesQuery.data?.items ?? [],
    [resourceTypesQuery.data?.items],
  );

  const branchesById = useMemo(() => new Map(branches.map((b) => [b.id, b])), [branches]);
  const resourceTypesById = useMemo(
    () => new Map(resourceTypes.map((rt) => [rt.id, rt])),
    [resourceTypes],
  );

  const filteredSettlements = useMemo(() => {
    if (!regionParam) {
      return [];
    }
    return settlements.filter((item) => item.region_id === regionParam);
  }, [regionParam, settlements]);

  const validSettlementParam = useMemo(() => {
    if (!regionParam || !settlementParam) {
      return "";
    }
    if (settlementsQuery.isPending) {
      return settlementParam;
    }
    return filteredSettlements.some((s) => s.id === settlementParam) ? settlementParam : "";
  }, [filteredSettlements, regionParam, settlementParam, settlementsQuery.isPending]);

  const filteredBranches = useMemo(() => {
    const settlementIdsInRegion = new Set(filteredSettlements.map((s) => s.id));
    return branches.filter((branch) => {
      if (validSettlementParam) {
        return branch.settlement_id === validSettlementParam;
      }
      if (regionParam && settlements.length > 0) {
        return settlementIdsInRegion.has(branch.settlement_id);
      }
      return true;
    });
  }, [branches, filteredSettlements, regionParam, settlements.length, validSettlementParam]);

  const validBranchParam = useMemo(() => {
    if (!branchParam) {
      return "";
    }
    if (branchesQuery.isPending || settlementsQuery.isPending) {
      return branchParam;
    }
    return filteredBranches.some((b) => b.id === branchParam) ? branchParam : "";
  }, [branchParam, branchesQuery.isPending, filteredBranches, settlementsQuery.isPending]);

  const isStaleSettlementMismatch = Boolean(
    regionParam &&
      settlementParam &&
      !settlementsQuery.isPending &&
      !filteredSettlements.some((s) => s.id === settlementParam),
  );

  const dashboardFilters = useMemo(
    () => ({
      month: monthParam,
      region_id: regionParam || undefined,
      settlement_id: validSettlementParam || undefined,
      branch_id: validBranchParam || undefined,
      resource_id: resourceParam || undefined,
    }),
    [monthParam, regionParam, resourceParam, validBranchParam, validSettlementParam],
  );

  const dashboardQuery = useQuery({
    queryKey: scopedQueryKey(scope, "analytics-dashboard", dashboardFilters),
    queryFn: ({ signal }) => fetchDashboard(client, dashboardFilters, signal),
    enabled: Boolean(user) && isMonthValid && !isStaleSettlementMismatch,
  });

  const recommendationFilters = useMemo(
    () => ({
      month: monthParam,
      region_id: regionParam || undefined,
      settlement_id: validSettlementParam || undefined,
      branch_id: validBranchParam || undefined,
      resource_id: resourceParam || undefined,
      sort: "-potential_saving_rub",
      limit: 1,
      offset: 0,
    }),
    [monthParam, regionParam, resourceParam, validBranchParam, validSettlementParam],
  );

  const topRecommendationQuery = useQuery({
    queryKey: scopedQueryKey(scope, "analytics-top-recommendation", recommendationFilters),
    queryFn: ({ signal }) => fetchRecommendations(client, recommendationFilters, signal),
    enabled: Boolean(user) && isMonthValid && !isStaleSettlementMismatch,
  });

  const defaultLeaderboardResource = useMemo(
    () => resourceTypes.find((rt) => rt.code === "electricity") ?? resourceTypes[0],
    [resourceTypes],
  );

  const [leaderboardState, setLeaderboardState] = useState<
    Omit<LeaderboardFilterState, "month" | "q" | "page">
  >({
    level: "country",
    resourceId: "",
    metric: "intensity_area",
    cohortBranchId: "",
    regionId: "",
    settlementId: "",
    direction: "leaders",
  });

  const effectiveLeaderboardFilters: LeaderboardFilterState = useMemo(() => {
    const selectedRt =
      resourceTypes.find((rt) => rt.id === (leaderboardState.resourceId || resourceParam)) ??
      defaultLeaderboardResource;
    return {
      ...leaderboardState,
      month: monthParam,
      resourceId: selectedRt?.id ?? "",
      metric: leaderboardState.metric || pickDefaultMetricForResource(selectedRt),
      q: "",
      page: 1,
    };
  }, [defaultLeaderboardResource, leaderboardState, monthParam, resourceParam, resourceTypes]);

  const handleLeaderboardFiltersChange = useCallback(
    (patch: Partial<LeaderboardFilterState>) => {
      setLeaderboardState((prev) => ({
        level: patch.level ?? prev.level,
        resourceId: patch.resourceId !== undefined ? patch.resourceId : prev.resourceId,
        metric: patch.metric ?? prev.metric,
        cohortBranchId:
          patch.cohortBranchId !== undefined ? patch.cohortBranchId : prev.cohortBranchId,
        regionId: patch.regionId !== undefined ? patch.regionId : prev.regionId,
        settlementId:
          patch.settlementId !== undefined ? patch.settlementId : prev.settlementId,
        direction: patch.direction ?? prev.direction,
      }));
    },
    [],
  );

  const updateFilters = useCallback(
    (patch: Record<string, string | null>) => {
      const next = new URLSearchParams(searchParams);
      for (const [key, value] of Object.entries(patch)) {
        if (value === null || value === "") {
          next.delete(key);
        } else {
          next.set(key, value);
        }
      }
      setSearchParams(next);
    },
    [searchParams, setSearchParams],
  );

  if (!user) {
    return null;
  }

  const dashboard = dashboardQuery.data;
  const topRecommendation = topRecommendationQuery.data?.items[0] ?? null;

  return (
    <div className="overview-page">
      <section className="overview-hero" aria-label="Энергоконтроль сети">
        <p className="overview-eyebrow"><span aria-hidden="true" />Вся сеть. В одном пространстве.</p>
        <p className="overview-statement">Энергия под контролем.<br /><span>Всё остальное — проще.</span></p>
        <p className="overview-intro">Замечайте главное. Снижайте расходы.<br />Принимайте решения на основе данных.</p>
      </section>
      <div className="feature-header">
        <div>
          <h1 className="page-title">Обзор сети</h1>
          <p className="page-subtitle">
            Расходы, отклонения и рейтинг сопоставимых отделений · {formatUserScopeSummary(user)}
          </p>
        </div>
        <div className="badge-row">
          {dashboard?.is_demo ? <StatusBadge tone="info">Демо-данные</StatusBadge> : null}
          {dashboard ? (
            <StatusBadge tone={QUALITY_TONES[dashboard.quality]}>
              {QUALITY_LABELS[dashboard.quality]}
            </StatusBadge>
          ) : null}
          <Link to="/analytics" className="secondary-button">
            Детальная аналитика
          </Link>
        </div>
      </div>

      <section className="surface-card" aria-label="Фильтры обзора">
        <div className="filter-grid">
          <div className="field-group">
            <label htmlFor="overview-month" className="field-label">
              Период
            </label>
            <input
              id="overview-month"
              type="month"
              className="field-input"
              value={monthParam}
              onChange={(event) => {
                updateFilters({ month: event.target.value || DEFAULT_ANALYTICS_MONTH });
              }}
            />
          </div>

          <div className="field-group">
            <label htmlFor="overview-region" className="field-label">
              Регион
            </label>
            <select
              id="overview-region"
              className="field-select"
              value={regionParam}
              onChange={(event) => {
                updateFilters({
                  region_id: event.target.value || null,
                  settlement_id: null,
                  branch_id: null,
                });
              }}
            >
              <option value="">Вся доступная область</option>
              {regions.map((region) => (
                <option key={region.id} value={region.id}>
                  {region.name}
                </option>
              ))}
            </select>
          </div>

          <div className="field-group">
            <label htmlFor="overview-settlement" className="field-label">
              Населённый пункт
            </label>
            <select
              id="overview-settlement"
              className="field-select"
              value={validSettlementParam}
              disabled={!regionParam}
              onChange={(event) => {
                updateFilters({
                  settlement_id: event.target.value || null,
                  branch_id: null,
                });
              }}
            >
              <option value="">Все населённые пункты</option>
              {filteredSettlements.map((settlement) => (
                <option key={settlement.id} value={settlement.id}>
                  {settlement.name}
                </option>
              ))}
            </select>
          </div>

          <div className="field-group">
            <label htmlFor="overview-branch" className="field-label">
              Отделение
            </label>
            <select
              id="overview-branch"
              className="field-select"
              value={validBranchParam}
              onChange={(event) => {
                updateFilters({ branch_id: event.target.value || null });
              }}
            >
              <option value="">Все доступные отделения</option>
              {filteredBranches.map((branch) => (
                <option key={branch.id} value={branch.id}>
                  {branch.postal_code} · {branch.address}
                </option>
              ))}
            </select>
          </div>

          <div className="field-group">
            <label htmlFor="overview-resource" className="field-label">
              Ресурс
            </label>
            <select
              id="overview-resource"
              className="field-select"
              value={resourceParam}
              onChange={(event) => {
                updateFilters({ resource_id: event.target.value || null });
              }}
            >
              <option value="">Все ресурсы</option>
              {resourceTypes.map((rt) => (
                <option key={rt.id} value={rt.id}>
                  {rt.name} ({rt.unit_label})
                </option>
              ))}
            </select>
          </div>
        </div>
      </section>

      {!isMonthValid ? (
        <div className="alert-box alert-danger" role="alert">
          <span>Некорректный период: «{monthParam}». Ожидается формат ГГГГ-ММ.</span>
          <div className="state-actions">
            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                updateFilters({ month: null });
              }}
            >
              Сбросить период
            </button>
          </div>
        </div>
      ) : isStaleSettlementMismatch ? (
        <div className="alert-box alert-warning" role="alert">
          <span>Выбранный населённый пункт не относится к текущему региону.</span>
          <div className="state-actions">
            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                updateFilters({ settlement_id: null, branch_id: null });
              }}
            >
              Сбросить населённый пункт
            </button>
          </div>
        </div>
      ) : dashboardQuery.isPending ? (
        <LoadingState title="Загрузка сводки" description="Получаем агрегированные показатели с сервера…" />
      ) : dashboardQuery.isError ? (
        <ErrorState
          error={dashboardQuery.error}
          title="Не удалось загрузить обзор"
          onRetry={() => {
            void dashboardQuery.refetch();
          }}
        />
      ) : dashboard ? (
        <>
          <div className="kpi-grid" aria-label="Ключевые показатели периода">
            <article className="kpi-card">
              <div className="kpi-label">Отделения в выборке</div>
              <div className="kpi-value">{dashboard.branch_count}</div>
              <div className="kpi-note">
                Полные данные: {dashboard.complete_count} из {dashboard.total_count} отчётов
              </div>
            </article>

            <article className="kpi-card kpi-card-featured">
              <div className="kpi-label">Расходы за месяц ({dashboard.month})</div>
              <div className="kpi-value">{dashboard.total_cost_rub === null && dashboard.complete_count === 0
                ? "Нет подтверждённых расходов" : formatCurrencyValue(dashboard.total_cost_rub ?? dashboard.known_total_rub)}</div>
              <div className="kpi-note">
                {dashboard.total_cost_rub === null
                  ? `Неполный итог: нет подтверждённых расходов по ${dashboard.total_count - dashboard.complete_count} из ${dashboard.total_count} записей. Проверьте граничные и расчётные показания в детальной аналитике.`
                  : `Подтверждённая сумма: ${dashboard.known_total_rub} ₽`}
              </div>
              <div className="featured-card-footer">
                <span>Решения на основе данных.<br />Эффективность в каждой детали.</span>
                <svg width="82" height="36" viewBox="0 0 82 36" fill="none" aria-hidden="true">
                  <path d="M5 29V19M18 29V12M31 29V21M44 29V8M57 29V15M70 29V5" stroke="currentColor" strokeWidth="5" strokeLinecap="round" />
                </svg>
              </div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">Потенциал экономии</div>
              <div className="kpi-value">{formatCurrencyValue(dashboard.potential_saving_rub)}</div>
              <div className="kpi-note">
                {dashboard.potential_saving_rub === null && dashboard.saving_known_total_rub !== null
                  ? `Известно по части рекомендаций: ${dashboard.saving_known_total_rub} ₽`
                  : "Верхняя оценка при устранении отклонений"}
              </div>
            </article>

            <article className="kpi-card">
              <div className="kpi-label">Требуют внимания</div>
              <div className="kpi-value">{dashboard.attention.length}</div>
              <div className="kpi-note">
                Аномалий: {dashboard.anomalies_count} · Просроченных работ: {dashboard.overdue_count}
              </div>
            </article>
          </div>

          <p className="meta-note" style={{ marginBottom: 16 }}>
            Методика расчёта: {dashboard.methodology_version} · Ревизия данных: {dashboard.source_revision}
          </p>

          <div className="split-grid-wide">
            <article className="surface-card" aria-labelledby="dynamics-heading">
              <h2 id="dynamics-heading" className="card-title">
                Динамика расходов по месяцам
              </h2>
              <ChartErrorBoundary>
                <Suspense
                  fallback={
                    <p className="meta-note">Загрузка графика динамики расходов…</p>
                  }
                >
                  <LazyOverviewCharts dynamics={dashboard.dynamics} />
                </Suspense>
              </ChartErrorBoundary>

              <div className="table-scroll">
                <table className="data-table" aria-label="Табличное резюме динамики расходов">
                  <thead>
                    <tr>
                      <th>Месяц</th>
                      <th className="num-cell">Полная стоимость, ₽</th>
                      <th className="num-cell">Известно по данным, ₽</th>
                      <th>Качество</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dashboard.dynamics.map((period) => (
                      <tr key={period.month}>
                        <td>{period.month}</td>
                        <td className="num-cell">
                          {period.cost_rub !== null ? period.cost_rub : "Недостаточно данных"}
                        </td>
                        <td className="num-cell">{period.known_total_rub}</td>
                        <td>
                          <StatusBadge tone={QUALITY_TONES[period.quality]}>
                            {QUALITY_LABELS[period.quality]}
                          </StatusBadge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="meta-note">
                Динамика затрат отражает начисления в рублях и не заменяет оценку физического потребления.
              </p>
            </article>

            <article className="surface-card" aria-labelledby="costs-breakdown-heading">
              <h2 id="costs-breakdown-heading" className="card-title">
                Структура расходов по ресурсам
              </h2>
              {dashboard.costs.length === 0 ? (
                <p className="meta-note">Нет данных по расходам на ресурсы за выбранный период.</p>
              ) : (
                <div>
                  {dashboard.costs.map((part) => (
                    <div key={part.resource_id} className="summary-row">
                      <div>
                        <strong>{part.name}</strong>
                        <div className="meta-note" style={{ marginTop: 2 }}>
                          Потребление:{" "}
                          {part.quantity !== null
                            ? `${part.quantity} ${UNIT_LABELS[part.unit]}`
                            : "Недостаточно данных"}
                          {part.reason ? ` · ${formatReasonLabel(part.reason)}` : ""}
                        </div>
                      </div>
                      <div style={{ textAlign: "right" }}>
                        <strong>
                          {part.cost_rub !== null ? `${part.cost_rub} ₽` : "Недостаточно данных"}
                        </strong>
                        {part.cost_rub === null ? (
                          <div className="meta-note" style={{ marginTop: 2 }}>
                            Известно: {part.known_total_rub} ₽
                          </div>
                        ) : null}
                        <div style={{ marginTop: 4 }}>
                          <StatusBadge tone={QUALITY_TONES[part.quality]}>
                            {QUALITY_LABELS[part.quality]}
                          </StatusBadge>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </article>
          </div>

          <div className="split-grid">
            <article className="surface-card" aria-labelledby="attention-heading">
              <h2 id="attention-heading" className="card-title">
                Приоритеты внимания ({dashboard.attention.length})
              </h2>
              {dashboard.attention.length === 0 ? (
                <EmptyState
                  title="Приоритетных отклонений нет"
                  description="В выбранной области и периоде объекты для срочного внимания не выявлены."
                />
              ) : (
                <div>
                  {dashboard.attention.map((item) => (
                    <div key={`${item.branch_id}-${item.reason ?? ""}`} className="summary-row">
                      <div>
                        {item.can_open ? (
                          <Link to={`/branches/${item.branch_id}`} className="table-link">
                            Отделение {item.postal_code}
                          </Link>
                        ) : (
                          <strong>Отделение {item.postal_code}</strong>
                        )}
                        <div className="meta-note" style={{ marginTop: 2 }}>
                          {formatReasonLabel(item.reason)}
                        </div>
                      </div>
                      <StatusBadge tone="warning">Проверить</StatusBadge>
                    </div>
                  ))}
                </div>
              )}
            </article>

            <article className="surface-card" aria-labelledby="top-recommendation-heading">
              <div className="feature-header" style={{ marginBottom: 8 }}>
                <h2 id="top-recommendation-heading" className="card-title" style={{ marginBottom: 0 }}>
                  Приоритетная рекомендация
                </h2>
                <Link to="/analytics?tab=recommendations" className="secondary-button">
                  Все рекомендации
                </Link>
              </div>
              {topRecommendationQuery.isPending ? (
                <p className="meta-note">Загрузка рекомендаций…</p>
              ) : topRecommendationQuery.isError ? (
                <ErrorState
                  error={topRecommendationQuery.error}
                  title="Не удалось загрузить рекомендацию"
                  onRetry={() => {
                    void topRecommendationQuery.refetch();
                  }}
                />
              ) : topRecommendation ? (
                <RecommendationCard
                  recommendation={topRecommendation}
                  branch={branchesById.get(topRecommendation.branch_id)}
                  resourceType={resourceTypesById.get(topRecommendation.resource_id)}
                />
              ) : (
                <EmptyState
                  title="Рекомендаций не сформировано"
                  description="Для выбранной области и периода превышений сверх группы аналогов не выявлено."
                />
              )}
            </article>
          </div>
        </>
      ) : null}

      <LeaderboardSection
        mode="compact"
        scope={scope}
        user={user}
        branches={branches}
        regions={regions}
        settlements={settlements}
        resourceTypes={resourceTypes}
        filters={effectiveLeaderboardFilters}
        onFiltersChange={handleLeaderboardFiltersChange}
      />
    </div>
  );
}
