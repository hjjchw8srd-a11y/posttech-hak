import { SelectField } from "../../shared/ui/SelectField";
import { useQuery } from "@tanstack/react-query";
import { Component, lazy, Suspense, useCallback, useMemo, useState, useRef, useEffect, type ReactNode } from "react";
import { ChevronDown, SlidersHorizontal } from "lucide-react";
import { Link, useSearchParams } from "react-router";

import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { formatUserScopeSummary } from "../../shared/lib/roles";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { SearchableSelect } from "../../shared/ui/SearchableSelect";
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
  formatMetricOrMissing,
  formatReasonLabel,
  isValidIsoMonth,
  QUALITY_LABELS,
  QUALITY_TONES,
  UNIT_LABELS,
} from "./analyticsApi";
import { RecommendationCard } from "./RecommendationCard";
import { MonthInput } from "./MonthInput";
import { DatasetPeriodNotice } from "./DatasetPeriodNotice";
import { useBranchDataset } from "./branchDataset";
import { DatasetForecast } from "./DatasetForecast";
import { ReceiptPanel, type ReceiptUploadRequest } from "./ReceiptPanel";
import { NetworkMapOverview } from "../networkMap/NetworkMapOverview";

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
  const { user } = useAuth();
  const [uploadRequest, setUploadRequest] = useState<ReceiptUploadRequest>();
  return <>
    {user?.role_code === "employee" && user.primary_branch_id ? (
      <div className="state-actions">
        <button type="button" className="action-button" aria-label="Загрузить квитанцию на обзоре"
          onClick={() => setUploadRequest({})}>
          Загрузить квитанцию
        </button>
      </div>
    ) : null}
    <NetworkMapOverview />
    {user?.role_code !== "engineer" ? <LegacyOverviewPage uploadRequest={uploadRequest} /> : null}
  </>;
}

export function LegacyOverviewPage({ uploadRequest }: { uploadRequest?: ReceiptUploadRequest } = {}) {
  const client = useApiClient();
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const requestedMonth = searchParams.get("month");
  const employeeBranchId = user?.role_code === "employee" ? user.primary_branch_id : null;
  const regionParam = searchParams.get("region_id") ?? "";
  const settlementParam = searchParams.get("settlement_id") ?? "";
  const branchParam = searchParams.get("branch_id") ?? "";
  const resourceParam = searchParams.get("resource_id") ?? "";
  const filtersRef = useRef<HTMLDetailsElement>(null);
  const [filterDraft, setFilterDraft] = useState({ region_id: regionParam, settlement_id: settlementParam, branch_id: branchParam });
  useEffect(() => {
    const close = (event: PointerEvent) => {
      if (filtersRef.current?.open && !filtersRef.current.contains(event.target as Node)) filtersRef.current.open = false;
    };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, []);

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
  const datasetBranch = branches.find((branch) => branch.dataset_code);
  const datasetCalendar = useBranchDataset(employeeBranchId ?? datasetBranch?.id);
  const latestDatasetMonth = datasetCalendar.data?.months.at(-1);
  const defaultMonth = latestDatasetMonth ?? DEFAULT_ANALYTICS_MONTH;
  const monthParam = requestedMonth ?? defaultMonth;
  const isMonthValid = isValidIsoMonth(monthParam);
  const resolvingDefaultMonth = requestedMonth === null &&
    (branchesQuery.isPending || (Boolean(employeeBranchId ?? datasetBranch) && datasetCalendar.isPending));
  const employeeDataset = useBranchDataset(
    employeeBranchId && isMonthValid && !resolvingDefaultMonth ? employeeBranchId : undefined,
    requestedMonth === null ? undefined : monthParam,
  );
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
    enabled: Boolean(user) && isMonthValid && !isStaleSettlementMismatch && !resolvingDefaultMonth,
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
    enabled: Boolean(user) && isMonthValid && !isStaleSettlementMismatch && !resolvingDefaultMonth,
  });

  const defaultLeaderboardResource = useMemo(
    () => resourceTypes.find((rt) => rt.code === "electricity") ?? resourceTypes.find(rt => rt.code !== "work_services"),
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
      resourceTypes.find((rt) => rt.code !== "work_services" && rt.id === (leaderboardState.resourceId || resourceParam)) ??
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

  const settlementLookup = new Map(settlements.map(item => [item.id, item]));
  const regionLookup = new Map(regions.map(item => [item.id, item]));
  const draftSettlements = settlements.filter(item => !filterDraft.region_id || item.region_id === filterDraft.region_id);
  const draftBranches = branches.filter(item => {
    const settlement = settlementLookup.get(item.settlement_id);
    return (!filterDraft.region_id || settlement?.region_id === filterDraft.region_id)
      && (!filterDraft.settlement_id || item.settlement_id === filterDraft.settlement_id);
  });
  const dashboard = dashboardQuery.data;
  const topRecommendation = topRecommendationQuery.data?.items[0] ?? null;
  const extraFilterCount = [regionParam, validSettlementParam, validBranchParam].filter(Boolean).length;
  const renderAttention = (items: NonNullable<typeof dashboard>["attention"]) => (
    <div className="table-scroll priority-table-wrap">
      <table className="data-table priority-table" aria-label="Объекты, требующие внимания">
        <thead><tr><th>Отделение</th><th>Что произошло</th><th>Действие</th></tr></thead>
        <tbody>{items.map((item) => (
          <tr key={`${item.branch_id}-${item.reason ?? ""}`}>
            <td>{item.can_open ? (
              <Link to={`/branches/${item.branch_id}`} className="table-link">Отделение {item.postal_code}</Link>
            ) : <span>Отделение {item.postal_code}</span>}</td>
            <td><span className={`priority-reason ${item.reason === "overdue_maintenance" ? "priority-reason-danger" : ""}`}>
              {formatReasonLabel(item.reason)}
            </span></td>
            <td>{item.can_open ? <Link to={`/branches/${item.branch_id}`} className="text-action" aria-label={`Открыть отделение ${item.postal_code}`}>Открыть <span aria-hidden="true">→</span></Link> : <span className="meta-note">Нет доступа</span>}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );

  return (
    <div className="overview-page">
      <div className="overview-heading">
        <div>
          <h2 className="page-title">Обзор сети</h2>
          <p className="page-subtitle">{formatUserScopeSummary(user)}{dashboard ? ` · Отделений в выборке: ${dashboard.branch_count}` : ""}</p>
        </div>
        <section className="overview-filters" aria-label="Фильтры обзора">
                    <div className="field-group">
            <label htmlFor="overview-month" className="field-label">
              Период
            </label>
            <MonthInput
              id="overview-month"
              value={resolvingDefaultMonth ? "" : monthParam}
              disabled={resolvingDefaultMonth}
              onChange={(month) => updateFilters({ month })}
            />
          </div>
                    <div className="field-group">
            <label htmlFor="overview-resource" className="field-label">
              Ресурс
            </label>
            <SelectField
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
            </SelectField>
          </div>
          <details className="filter-disclosure" ref={filtersRef}
            onToggle={event => { if (event.currentTarget.open) setFilterDraft({ region_id: regionParam, settlement_id: validSettlementParam, branch_id: validBranchParam }); }}
            onKeyDown={event => { if (event.key === "Escape") { event.currentTarget.open = false; event.currentTarget.querySelector("summary")?.focus(); } }}>
            <summary className="secondary-button"><SlidersHorizontal size={16} aria-hidden="true" /> Фильтры{extraFilterCount ? ` · ${extraFilterCount}` : ""}</summary>
            <div className="filter-grid filter-disclosure-panel">
              <div className="field-group">
                <label htmlFor="overview-region" className="field-label">Регион</label>
                <SearchableSelect id="overview-region" value={filterDraft.region_id}
                  options={[{ value: "", label: "Вся доступная область" }, ...regions.map(item => ({ value: item.id, label: item.name }))]}
                  onChange={value => setFilterDraft({ region_id: value, settlement_id: "", branch_id: "" })} />
              </div>
              <div className="field-group">
                <label htmlFor="overview-settlement" className="field-label">Населённый пункт</label>
                <SearchableSelect id="overview-settlement" value={filterDraft.settlement_id}
                  options={[{ value: "", label: "Все населённые пункты" }, ...draftSettlements.map(item => ({ value: item.id, label: item.name, searchText: regionLookup.get(item.region_id)?.name }))]}
                  onChange={value => setFilterDraft(previous => ({ ...previous, settlement_id: value, branch_id: "" }))} />
              </div>
              <div className="field-group">
                <label htmlFor="overview-branch" className="field-label">Отделение</label>
                <SearchableSelect id="overview-branch" value={filterDraft.branch_id}
                  options={[{ value: "", label: "Все доступные отделения" }, ...draftBranches.map(item => ({ value: item.id, label: `${item.postal_code} · ${item.address}`, searchText: settlementLookup.get(item.settlement_id)?.name }))]}
                  onChange={value => setFilterDraft(previous => ({ ...previous, branch_id: value }))} />
              </div>
              <div className="filter-panel-actions">
                <button type="button" className="secondary-button" onClick={() => {
                  setFilterDraft({ region_id: "", settlement_id: "", branch_id: "" });
                  updateFilters({ region_id: null, settlement_id: null, branch_id: null });
                  if (filtersRef.current) filtersRef.current.open = false;
                }}>Сбросить</button>
                <button type="button" className="action-button" onClick={() => {
                  updateFilters({ region_id: filterDraft.region_id || null, settlement_id: filterDraft.settlement_id || null, branch_id: filterDraft.branch_id || null });
                  if (filtersRef.current) filtersRef.current.open = false;
                }}>Применить</button>
              </div>
            </div>
          </details>
        </section>
      </div>
      {isMonthValid ? <DatasetPeriodNotice
        month={monthParam}
        months={datasetCalendar.data?.months}
        onSelect={(month) => updateFilters({ month })}
      /> : null}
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
          <div className="overview-summary" aria-label="Ключевые показатели периода">
            <article className="overview-metric">
              <div className="kpi-label">Расходы за месяц</div>
              <div className="kpi-value">{dashboard.total_cost_rub === null && dashboard.complete_count === 0
                ? "Нет подтверждённых расходов" : formatCurrencyValue(dashboard.total_cost_rub ?? dashboard.known_total_rub)}</div>
              <div className="kpi-note">
                {dashboard.total_cost_rub === null ? <span className="inline-quality">Неполный итог</span> : "Подтверждённые расходы"}
              </div>
            </article>
            <article className="overview-metric overview-metric-saving">
              <div className="kpi-label">Потенциал экономии</div>
              <div className="kpi-value">{formatCurrencyValue(dashboard.potential_saving_rub)}</div>
              <div className="kpi-note">{dashboard.potential_saving_rub === null && dashboard.saving_known_total_rub !== null
                ? `Известно по части рекомендаций: ${dashboard.saving_known_total_rub} ₽`
                : "Оценка при устранении отклонений"}</div>
            </article>
            <article className="overview-metric">
              <div className="kpi-label">Требуют внимания</div>
              <div className="kpi-value">{dashboard.attention.length}</div>
              <div className="kpi-note">Аномалий: {dashboard.anomalies_count} · Просроченных работ: {dashboard.overdue_count}</div>
            </article>
          </div>

          <article className="surface-card overview-priorities" aria-labelledby="attention-heading">
            <div className="feature-header">
              <h2 id="attention-heading" className="card-title">Приоритеты внимания</h2>
              <Link to="/analytics" className="text-action">Детальная аналитика <span aria-hidden="true">→</span></Link>
            </div>
            {dashboard.total_cost_rub === null ? <p className="overview-data-note">
              <span className="inline-quality">Неполный итог: нет подтверждённых расходов по {dashboard.total_count - dashboard.complete_count} из {dashboard.total_count} записей.</span>{" "}
              <Link to={`/analytics?tab=consumption&month=${monthParam}`} className="text-action">Проверить данные</Link>
            </p> : null}
            {dashboard.attention.length === 0 ? (
              <EmptyState title="Приоритетных отклонений нет" description="В выбранной области и периоде объекты для срочного внимания не выявлены." />
            ) : <>
              {renderAttention(dashboard.attention.slice(0, 4))}
              {dashboard.attention.length > 4 ? <details className="section-disclosure more-priorities">
                <summary>Все приоритеты · {dashboard.attention.length}</summary>
                {renderAttention(dashboard.attention.slice(4))}
              </details> : null}
            </>}
          </article>

          <div className="surface-card overview-charts">
            <article aria-labelledby="dynamics-heading">
              <h2 id="dynamics-heading" className="card-title">Динамика расходов</h2>
              <ChartErrorBoundary><Suspense fallback={<p className="meta-note">Загрузка графика динамики расходов…</p>}>
                <LazyOverviewCharts dynamics={dashboard.dynamics} />
              </Suspense></ChartErrorBoundary>

            </article>
            <article aria-labelledby="costs-breakdown-heading">
              <h2 id="costs-breakdown-heading" className="card-title">Расходы по категориям</h2>
              {dashboard.costs.length === 0 ? <p className="meta-note">Нет данных по расходам на ресурсы за выбранный период.</p> : <div className="overview-resource-list">
                {dashboard.costs.map((part) => <details key={part.resource_id} className="resource-cost-row">
                  <summary>
                    <span>{part.name}</span>
                    <span className="resource-cost-value">
                      <span>{part.cost_rub !== null && Number(part.cost_rub) === 0 && Number(part.quantity) > 0 ? `${formatMetricOrMissing(part.quantity, UNIT_LABELS[part.unit])} · ` : ""}{part.cost_rub !== null ? formatCurrencyValue(part.cost_rub) : part.quality === "partial" ? formatCurrencyValue(part.known_total_rub) : "Недостаточно данных"}</span>
                      {part.cost_rub === null && part.quality === "partial" ? <span className="resource-cost-quality inline-quality">Неполный итог</span> : null}
                    </span>
                    <ChevronDown size={15} className="resource-cost-chevron" aria-hidden="true" />
                  </summary>
                  <div className="resource-cost-detail">
                    <p className="meta-note">{resourceTypesById.get(part.resource_id)?.code === "work_services" ? "Расход подтверждён квитанциями за выполненные работы." : <>Потребление: {part.quantity !== null ? formatMetricOrMissing(part.quantity, UNIT_LABELS[part.unit]) : "Недостаточно данных"}{part.reason ? ` · ${formatReasonLabel(part.reason)}` : ""}</>}</p>
                    {part.cost_rub !== null && Number(part.cost_rub) === 0 && Number(part.quantity) > 0 && <p className="meta-note">Потребление учтено. Отдельное начисление за ресурс в выбранном периоде равно 0 ₽. Условия оплаты указаны в договоре.</p>}
                    {part.cost_rub === null ? <>
                      <p className="meta-note">Показана только подтверждённая сумма. Для полного итога проверьте показания и тарифы.</p>
                      <Link to={`/analytics?${new URLSearchParams({ month: monthParam, resource_id: part.resource_id, tab: "consumption" })}`} className="text-action" aria-label={`Проверить данные: ${part.name}`}>Проверить данные →</Link>
                    </> : null}
                    {part.cost_rub === null && part.quality === "partial" ? null : (
                      <StatusBadge tone={QUALITY_TONES[part.quality]}>{QUALITY_LABELS[part.quality]}</StatusBadge>
                    )}
                  </div>
                </details>)}
              </div>}
            </article>
              <details className="section-disclosure overview-dynamics-details">
                <summary>Данные графика и качество</summary>
                <div className="table-scroll"><table className="data-table overview-dynamics-table" aria-label="Табличное резюме динамики расходов">
                  <thead><tr><th>Месяц</th><th className="num-cell">Полная стоимость, ₽</th><th className="num-cell">Известно по данным, ₽</th><th>Качество</th></tr></thead>
                  <tbody>{dashboard.dynamics.map((period) => <tr key={period.month}>
                    <td>{period.month}</td><td className="num-cell">{formatCurrencyValue(period.cost_rub)}</td>
                    <td className="num-cell">{period.quality === "insufficient" && Number(period.known_total_rub) === 0
                      ? "—" : formatCurrencyValue(period.known_total_rub)}</td>
                    <td><StatusBadge tone={QUALITY_TONES[period.quality]}>{QUALITY_LABELS[period.quality]}</StatusBadge></td>
                  </tr>)}</tbody>
                </table></div>
                <p className="meta-note">Динамика затрат отражает начисления в рублях и не заменяет оценку физического потребления.</p>
              </details>
          </div>
          <details className="section-disclosure overview-supporting"
            open={user.role_code === "employee" && topRecommendation !== null}>
            <summary>Приоритетная рекомендация</summary>
            <div className="disclosure-content">
              <Link to={`/analytics?tab=recommendations&month=${monthParam}`} className="text-action">Все рекомендации →</Link>
              {topRecommendationQuery.isPending ? <p className="meta-note">Загрузка рекомендаций…</p>
                : topRecommendationQuery.isError ? <ErrorState error={topRecommendationQuery.error} title="Не удалось загрузить рекомендацию" onRetry={() => void topRecommendationQuery.refetch()} />
                : topRecommendation ? <RecommendationCard recommendation={topRecommendation} branch={branchesById.get(topRecommendation.branch_id)} resourceType={resourceTypesById.get(topRecommendation.resource_id)} />
                : <EmptyState title="Рекомендаций не сформировано" description={dashboard.quality === "complete"
                  ? "За этот период нет рекомендаций по рассчитанным отклонениям."
                  : "Проверьте полноту показаний за выбранный месяц."} />}
            </div>
          </details>
          <details className="section-disclosure overview-supporting">
            <summary>Качество данных и методика</summary>
            <p className="meta-note">Полные данные: {dashboard.complete_count} из {dashboard.total_count} отчётов · Методика расчёта: {dashboard.methodology_version} · Ревизия данных: {dashboard.source_revision}</p>
            <StatusBadge tone={QUALITY_TONES[dashboard.quality]}>{QUALITY_LABELS[dashboard.quality]}</StatusBadge>
          </details>
        </>
      ) : null}
      {employeeBranchId && isMonthValid && !resolvingDefaultMonth ? (
        employeeDataset.isError ? <ErrorState error={employeeDataset.error} onRetry={() => void employeeDataset.refetch()} />
          : employeeDataset.data ? <DatasetForecast dataset={employeeDataset.data} month={monthParam} />
          : null
      ) : null}
      {employeeBranchId && isMonthValid && !resolvingDefaultMonth ? (
        <div className="state-actions">
          <Link
            to={`/analytics?${new URLSearchParams({ tab: "consumption", month: monthParam, branch_id: employeeBranchId })}`}
            className="text-action"
          >
            Потребление и ориентир моего ОПС
          </Link>
        </div>
      ) : null}
      {employeeBranchId ? <ReceiptPanel key={employeeBranchId} branchId={employeeBranchId}
        scope={scope} resources={resourceTypes.filter(item => item.code !== "work_services")} initialMonth={monthParam}
        uploadRequest={uploadRequest} /> : null}
      {user.role_code === "network_owner" && !resolvingDefaultMonth ? <section id="overview-leaderboard" className="overview-supporting" aria-label="Общий рейтинг отделений">
        <div className="disclosure-content"><LeaderboardSection
          mode="compact" scope={scope} user={user} branches={branches} regions={regions}
          settlements={settlements} resourceTypes={resourceTypes.filter(item => item.code !== "work_services")} filters={effectiveLeaderboardFilters}
          onFiltersChange={handleLeaderboardFiltersChange}
        /></div>
      </section> : null}
    </div>
  );
}
