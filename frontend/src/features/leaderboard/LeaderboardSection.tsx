import { SelectField } from "../../shared/ui/SelectField";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";

import { ApiClientError } from "../../shared/api/client";
import { scopedQueryKey, type QueryScopeContext } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import type { UserSchema } from "../../shared/lib/roles";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import type { BranchSchema, RegionSchema, SettlementSchema } from "../branches/branchesApi";
import { useAuth } from "../auth/authContext";
import { MonthInput } from "../analytics/MonthInput";
import { formatDeviation, formatReduction } from "../analytics/analyticsApi";
import {
  downloadExportDataset,
  type ExportFormat,
} from "../reports/reportsApi";
import type { ResourceTypeSchema } from "../resources/resourcesApi";
import {
  fetchLeaderboard,
  fetchLeaderboardMethodology,
  formatDeltaRank,
  formatLeaderboardReason,
  formatLeaderboardScore,
  getLeaderboardMetricUnit,
  getLeaderboardMetrics,
  LEADERBOARD_DIRECTION_LABELS,
  LEADERBOARD_LEVEL_LABELS,
  LEADERBOARD_METRIC_LABELS,
  LEADERBOARD_PAGE_LIMIT,
  pickDefaultMetricForResource,
  pickTerritoryCohort,
  type LeaderboardDirection,
  type LeaderboardLevel,
  type LeaderboardMetric,
} from "./leaderboardApi";

export interface LeaderboardFilterState {
  level: LeaderboardLevel;
  month: string;
  resourceId: string;
  metric: LeaderboardMetric;
  cohortBranchId: string;
  regionId: string;
  settlementId: string;
  direction: LeaderboardDirection;
  q: string;
  page: number;
}

interface LeaderboardSectionProps {
  mode: "compact" | "full";
  scope: QueryScopeContext;
  user: UserSchema;
  branches: readonly BranchSchema[];
  regions: readonly RegionSchema[];
  settlements: readonly SettlementSchema[];
  resourceTypes: readonly ResourceTypeSchema[];
  filters: LeaderboardFilterState;
  onFiltersChange: (patch: Partial<LeaderboardFilterState>) => void;
}

export function LeaderboardSection({
  mode,
  scope,
  user,
  branches,
  regions,
  settlements,
  resourceTypes,
  filters,
  onFiltersChange,
}: LeaderboardSectionProps) {
  const client = useApiClient();
  const { handleSessionExpired } = useAuth();
  const [exportMessage, setExportMessage] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const exportAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      exportAbortRef.current?.abort();
    };
  }, []);

  const selectedResourceType = useMemo(() => {
    if (filters.resourceId) {
      return resourceTypes.find((item) => item.id === filters.resourceId) ?? resourceTypes[0];
    }
    return resourceTypes.find((item) => item.code === "electricity") ?? resourceTypes[0];
  }, [filters.resourceId, resourceTypes]);

  const effectiveResourceId = selectedResourceType?.id ?? "";
  const availableMetrics = getLeaderboardMetrics(selectedResourceType);
  const effectiveMetric = availableMetrics.includes(filters.metric)
    ? filters.metric : pickDefaultMetricForResource(selectedResourceType);

  const effectiveRegionId = useMemo(() => {
    if (filters.level === "country") {
      return "";
    }
    if (filters.regionId && regions.some((r) => r.id === filters.regionId)) {
      return filters.regionId;
    }
    return regions[0]?.id ?? "";
  }, [filters.level, filters.regionId, regions]);

  const settlementsInRegion = useMemo(() => {
    if (!effectiveRegionId) {
      return [];
    }
    return settlements.filter((item) => item.region_id === effectiveRegionId);
  }, [effectiveRegionId, settlements]);

  const validSettlementId = useMemo(() => {
    if (filters.level !== "city" || !filters.settlementId) {
      return "";
    }
    return settlementsInRegion.some((item) => item.id === filters.settlementId)
      ? filters.settlementId
      : "";
  }, [filters.level, filters.settlementId, settlementsInRegion]);

  const hasStaleSettlement = Boolean(
    filters.level === "city" &&
      filters.settlementId &&
      settlementsInRegion.length > 0 &&
      !validSettlementId,
  );

  const territoryBranches = useMemo(() => {
    if (filters.level === "country") return branches;
    const settlementIds = new Set(settlementsInRegion
      .filter(item => filters.level !== "city" || item.id === validSettlementId).map(item => item.id));
    return branches.filter(branch => !branch.archived_at && settlementIds.has(branch.settlement_id));
  }, [branches, filters.level, settlementsInRegion, validSettlementId]);

  const effectiveCohortBranchId = useMemo(() => {
    if (filters.cohortBranchId && territoryBranches.some(branch => branch.id === filters.cohortBranchId)) {
      return filters.cohortBranchId;
    }
    if (filters.level !== "country") return pickTerritoryCohort(territoryBranches);
    const primaryId = user.branch_ids[0];
    return territoryBranches.find(branch => branch.id === primaryId)?.id ?? territoryBranches[0]?.id ?? "";
  }, [filters.cohortBranchId, filters.level, territoryBranches, user.branch_ids]);

  const pageLimit = mode === "compact" ? 10 : LEADERBOARD_PAGE_LIMIT;
  const currentPage = mode === "compact" ? 1 : Math.max(1, filters.page);

  const canQueryLeaderboard = Boolean(
    effectiveResourceId &&
      effectiveCohortBranchId &&
      filters.month &&
      (filters.level === "country" ||
        (filters.level === "region" && effectiveRegionId) ||
        (filters.level === "city" && effectiveRegionId && validSettlementId)),
  );

  const leaderboardParams = useMemo(
    () => ({
      level: filters.level,
      month: filters.month,
      resource_id: effectiveResourceId,
      metric: effectiveMetric,
      cohort_branch_id: effectiveCohortBranchId,
      region_id: filters.level === "country" ? undefined : effectiveRegionId || undefined,
      settlement_id: filters.level === "city" ? validSettlementId || undefined : undefined,
      direction: filters.direction,
      q: mode === "full" ? filters.q.trim() || undefined : undefined,
      limit: pageLimit,
      offset: (currentPage - 1) * pageLimit,
    }),
    [
      currentPage,
      effectiveCohortBranchId,
      effectiveMetric,
      effectiveRegionId,
      effectiveResourceId,
      filters.direction,
      filters.level,
      filters.month,
      filters.q,
      mode,
      pageLimit,
      validSettlementId,
    ],
  );

  const leaderboardQuery = useQuery({
    queryKey: scopedQueryKey(scope, "leaderboard", leaderboardParams),
    queryFn: ({ signal }) => fetchLeaderboard(client, leaderboardParams, signal),
    enabled: canQueryLeaderboard,
  });

  const methodologyQuery = useQuery({
    queryKey: scopedQueryKey(scope, "leaderboard-methodology"),
    queryFn: ({ signal }) => fetchLeaderboardMethodology(client, signal),
    enabled: mode === "full",
  });

  const exportMutation = useMutation({
    mutationFn: async (format: ExportFormat) => {
      exportAbortRef.current?.abort();
      const controller = new AbortController();
      exportAbortRef.current = controller;
      return downloadExportDataset({
        client,
        dataset: "leaderboard",
        query: {
          format,
          level: leaderboardParams.level,
          month: leaderboardParams.month,
          resource_id: leaderboardParams.resource_id,
          metric: leaderboardParams.metric,
          cohort_branch_id: leaderboardParams.cohort_branch_id,
          region_id: leaderboardParams.region_id,
          settlement_id: leaderboardParams.settlement_id,
          direction: leaderboardParams.direction,
          q: leaderboardParams.q,
        },
        onUnauthorized: handleSessionExpired,
        signal: controller.signal,
      });
    },
    onSuccess: (result) => {
      setExportError(null);
      setExportMessage(`Файл «${result.filename}» загружен.`);
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "aborted") {
        return;
      }
      setExportMessage(null);
      setExportError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось выгрузить рейтинг.",
      );
    },
  });

  const handleExport = useCallback(
    (format: ExportFormat) => {
      if (!canQueryLeaderboard || exportMutation.isPending) {
        return;
      }
      setExportMessage(null);
      setExportError(null);
      exportMutation.mutate(format);
    },
    [canQueryLeaderboard, exportMutation],
  );

  const metricUnit = getLeaderboardMetricUnit(effectiveMetric, selectedResourceType);
  const leaderboard = leaderboardQuery.data;
  const rows = leaderboard?.rows ?? [];
  const totalRows = leaderboard?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(totalRows / pageLimit));
  const ownBranchInVisibleRows = Boolean(
    leaderboard?.my_entry &&
      rows.some((row) => row.branch_id === leaderboard.my_entry?.branch_id),
  );

  return (
    <section
      className="surface-card"
      aria-labelledby={mode === "compact" ? "overview-leaderboard-heading" : "full-leaderboard-heading"}
    >
      <div className="feature-header">
        <div>
          <h2
            id={mode === "compact" ? "overview-leaderboard-heading" : "full-leaderboard-heading"}
            className="card-title"
            style={{ marginBottom: 4 }}
          >
            {mode === "compact" ? "Лидерборд энергоэффективности (ТОП-10)" : "Рейтинг отделений"}
          </h2>
          <p className="meta-note" style={{ marginTop: 0 }}>
            {selectedResourceType ? `${selectedResourceType.name} · ` : ""}
            {LEADERBOARD_METRIC_LABELS[effectiveMetric]} ({metricUnit}) · рейтинг рассчитывается только внутри сопоставимой группы
          </p>
        </div>
        <div className="badge-row">
          {leaderboard?.is_demo ? <StatusBadge tone="info">Демо-данные</StatusBadge> : null}
          {leaderboard ? (
            <StatusBadge tone={leaderboard.status === "complete" ? "success" : "warning"}>
              {leaderboard.status === "complete"
                ? `Сопоставимых: ${leaderboard.eligible_count}`
                : `Недостаточно данных (${leaderboard.eligible_count})`}
            </StatusBadge>
          ) : null}
          {mode === "compact" ? (
            <Link to="/rating" className="secondary-button">
              Полный рейтинг
            </Link>
          ) : null}
        </div>
      </div>

      <div className="tab-row" role="group" aria-label="Уровень рейтинга">
        {(["country", "region", "city"] as const).map((levelKey) => (
          <button
            key={levelKey}
            type="button"
            className={filters.level === levelKey ? "tab-button tab-button-active" : "tab-button"}
            aria-pressed={filters.level === levelKey}
            onClick={() => {
              if (levelKey === "country") {
                onFiltersChange({
                  level: "country",
                  cohortBranchId: "",
                  regionId: "",
                  settlementId: "",
                  page: 1,
                });
                return;
              }
              const nextRegionId = filters.regionId || regions[0]?.id || "";
              if (levelKey === "region") {
                onFiltersChange({
                  level: "region",
                  cohortBranchId: "",
                  regionId: nextRegionId,
                  settlementId: "",
                  page: 1,
                });
                return;
              }
              const nextCities = settlements.filter((s) => s.region_id === nextRegionId);
              const nextSettlement =
                filters.settlementId && nextCities.some((s) => s.id === filters.settlementId)
                  ? filters.settlementId
                  : nextCities[0]?.id || "";
              onFiltersChange({
                level: "city",
                cohortBranchId: "",
                regionId: nextRegionId,
                settlementId: nextSettlement,
                page: 1,
              });
            }}
          >
            {LEADERBOARD_LEVEL_LABELS[levelKey]}
          </button>
        ))}
      </div>

      <div className="filter-grid" style={{ marginBottom: 14 }}>
        {mode === "full" ? (
          <div className="field-group">
            <label htmlFor={`lb-month-${mode}`} className="field-label">
              Месяц (закрытый период)
            </label>
            <MonthInput
              id={`lb-month-${mode}`}
              value={filters.month}
              onChange={(month) => onFiltersChange({ month, page: 1 })}
            />
          </div>
        ) : null}

        <div className="field-group">
          <label htmlFor={`lb-resource-${mode}`} className="field-label">
            Ресурс
          </label>
          <SelectField
            id={`lb-resource-${mode}`}
            className="field-select"
            value={effectiveResourceId}
            onChange={(event) => {
              const resource = resourceTypes.find((item) => item.id === event.target.value);
              const metrics = getLeaderboardMetrics(resource);
              onFiltersChange({ resourceId: event.target.value, page: 1,
                metric: metrics.includes(effectiveMetric) ? effectiveMetric : pickDefaultMetricForResource(resource),
              });
            }}
          >
            {resourceTypes.map((rt) => (
              <option key={rt.id} value={rt.id}>
                {rt.name} ({rt.unit_label})
              </option>
            ))}
          </SelectField>
        </div>

        <div className="field-group">
          <label htmlFor={`lb-metric-${mode}`} className="field-label">
            Метрика сравнения
          </label>
          <SelectField
            id={`lb-metric-${mode}`}
            className="field-select"
            value={effectiveMetric}
            onChange={(event) => {
              onFiltersChange({
                metric: event.target.value as LeaderboardMetric,
                page: 1,
              });
            }}
          >
            {availableMetrics.map((metricKey) => (
              <option key={metricKey} value={metricKey}>
                {LEADERBOARD_METRIC_LABELS[metricKey]}
              </option>
            ))}
          </SelectField>
        </div>



        {filters.level !== "country" ? (
          <div className="field-group">
            <label htmlFor={`lb-region-${mode}`} className="field-label">
              Регион
            </label>
            <SelectField
              id={`lb-region-${mode}`}
              className="field-select"
              value={effectiveRegionId}
              onChange={(event) => {
                onFiltersChange({
                  regionId: event.target.value,
                  cohortBranchId: "",
                  settlementId: "",
                  page: 1,
                });
              }}
            >
              <option value="">Выберите регион</option>
              {regions.map((region) => (
                <option key={region.id} value={region.id}>
                  {region.name}
                </option>
              ))}
            </SelectField>
          </div>
        ) : null}

        {filters.level === "city" ? (
          <div className="field-group">
            <label htmlFor={`lb-settlement-${mode}`} className="field-label">
              Населённый пункт
            </label>
            <SelectField
              id={`lb-settlement-${mode}`}
              className="field-select"
              value={validSettlementId}
              disabled={!effectiveRegionId}
              onChange={(event) => {
                onFiltersChange({
                  settlementId: event.target.value,
                  cohortBranchId: "",
                  page: 1,
                });
              }}
            >
              <option value="">Выберите населённый пункт</option>
              {settlementsInRegion.map((settlement) => (
                <option key={settlement.id} value={settlement.id}>
                  {settlement.name}
                </option>
              ))}
            </SelectField>
          </div>
        ) : null}



        {mode === "full" ? (
          <div className="field-group">
            <label htmlFor="lb-search-full" className="field-label">
              Поиск (индекс или город)
            </label>
            <input
              id="lb-search-full"
              type="search"
              className="field-input"
              placeholder="Например, 170001"
              value={filters.q}
              onChange={(event) => {
                onFiltersChange({ q: event.target.value, page: 1 });
              }}
            />
          </div>
        ) : null}
      </div>

      {filters.level !== "country" && effectiveCohortBranchId && !territoryBranches.some(branch => branch.id === filters.cohortBranchId) ? (
        <p className="meta-note">Автоматически выбрана самая многочисленная группа по характеристикам отделений этой территории. Другую группу можно выбрать в настройках сравнения.</p>
      ) : null}
      <div className="leaderboard-actions">
        <details className="filter-disclosure comparison-settings">
          <summary className="secondary-button">Настройки сравнения</summary>
          <div className="filter-grid filter-disclosure-panel">        <div className="field-group">
          <label htmlFor={`lb-cohort-${mode}`} className="field-label">
            Эталон группы (отделение)
          </label>
          <SelectField
            id={`lb-cohort-${mode}`}
            className="field-select"
            value={effectiveCohortBranchId}
            onChange={(event) => {
              onFiltersChange({ cohortBranchId: event.target.value, page: 1 });
            }}
          >
            {territoryBranches.map((branch) => (
              <option key={branch.id} value={branch.id}>
                {branch.postal_code} · {branch.area_m2} м²
              </option>
            ))}
          </SelectField>
        </div>        <div className="field-group">
          <label htmlFor={`lb-direction-${mode}`} className="field-label">
            Направление
          </label>
          <SelectField
            id={`lb-direction-${mode}`}
            className="field-select"
            value={filters.direction}
            onChange={(event) => {
              onFiltersChange({
                direction: event.target.value as LeaderboardDirection,
                page: 1,
              });
            }}
          >
            {(Object.keys(LEADERBOARD_DIRECTION_LABELS) as LeaderboardDirection[]).map((dirKey) => (
              <option key={dirKey} value={dirKey}>
                {LEADERBOARD_DIRECTION_LABELS[dirKey]}
              </option>
            ))}
          </SelectField>
        </div>
          </div>
        </details>
      {mode === "full" ? (
        <details className="action-menu">
          <summary className="secondary-button">Скачать рейтинг</summary>
          <div className="action-menu-content">
          <button
            type="button"
            className="secondary-button"
            disabled={!canQueryLeaderboard || exportMutation.isPending}
            onClick={() => {
              handleExport("csv");
            }}
          >
            {exportMutation.isPending ? "Формирование…" : "Экспорт рейтинга (CSV)"}
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={!canQueryLeaderboard || exportMutation.isPending}
            onClick={() => {
              handleExport("xlsx");
            }}
          >
            {exportMutation.isPending ? "Формирование…" : "Экспорт рейтинга (XLSX)"}
          </button>
          <Link to="/reports?dataset=leaderboard" className="secondary-button">
            Расширенный экспорт
          </Link>
          </div>
        </details>
      ) : null}
      </div>

      {exportError ? (
        <div className="alert-box alert-danger" role="alert">
          {exportError}
        </div>
      ) : null}

      {exportMessage ? (
        <div className="alert-box alert-warning" role="status">
          {exportMessage}
        </div>
      ) : null}

      {branches.length === 0 ? (
        <EmptyState
          title="Нет отделений для выбора сопоставимой группы"
          description="В вашей области доступа отсутствуют отделения для расчёта рейтинга."
        />
      ) : hasStaleSettlement || (filters.level === "city" && !validSettlementId) ? (
        <div className="alert-box alert-warning" role="status">
          Выберите населённый пункт выбранного региона, чтобы загрузить городской рейтинг.
        </div>
      ) : filters.level === "region" && !effectiveRegionId ? (
        <div className="alert-box alert-warning" role="status">
          Выберите регион для построения регионального рейтинга.
        </div>
      ) : territoryBranches.length === 0 ? (
        <EmptyState title="В выбранной территории нет доступных отделений" description="Выберите другой регион или населённый пункт." />
      ) : !effectiveCohortBranchId ? (
        <EmptyState title="Не хватает характеристик для сравнения" description="Проверьте площадь и график работы отделений выбранной территории." />
      ) : leaderboardQuery.isPending ? (
        <LoadingState title="Расчёт рейтинга" description="Загружаем данные сопоставимой группы…" />
      ) : leaderboardQuery.isError ? (
        <ErrorState
          error={leaderboardQuery.error}
          title="Не удалось загрузить рейтинг"
          onRetry={() => {
            void leaderboardQuery.refetch();
          }}
        />
      ) : leaderboard ? (
        <>
          <div className="alert-box" style={{ background: "var(--color-bg)", borderColor: "var(--color-border)" }}>
            <div className="badge-row" style={{ justifyContent: "space-between" }}>
              <span>
                <strong>Область:</strong> {leaderboard.scope_label} · <strong>Группа:</strong>{" "}
                {leaderboard.cohort_label}
              </span>
              <span className="meta-note" style={{ marginTop: 0 }}>
                Методика {leaderboard.methodology_version} · Ревизия {leaderboard.source_revision} · Исключено:{" "}
                {leaderboard.excluded_count}
              </span>
            </div>
            {filters.direction === "attention" ? (
              <p className="meta-note" style={{ marginTop: 6 }}>
                Направление «Требуют внимания»: вверху показаны объекты с наибольшими значениями/отклонениями; колонка «Место» сохраняет ранг эффективности с сервера.
              </p>
            ) : null}
          </div>

          {leaderboard.my_entry ? (
            <div className="notification-item notification-item-unread" style={{ marginBottom: 14 }}>
              <div className="feature-header" style={{ marginBottom: 0 }}>
                <div>
                  <strong>
                    Моё отделение:{" "}
                    {leaderboard.my_entry.can_open ? (
                      <Link to={`/branches/${leaderboard.my_entry.branch_id}`} className="table-link">
                        {leaderboard.my_entry.postal_code}
                      </Link>
                    ) : (
                      leaderboard.my_entry.postal_code
                    )}{" "}
                    · {leaderboard.my_entry.settlement_name}
                  </strong>
                  <div className="meta-note" style={{ marginTop: 4 }}>
                    Место {leaderboard.my_entry.rank} из {leaderboard.eligible_count} · Значение:{" "}
                    <span title={leaderboard.my_entry.score}>
                      {effectiveMetric === "deviation_pct" ? formatDeviation(leaderboard.my_entry.score)
                        : effectiveMetric === "reduction_pct" ? formatReduction(leaderboard.my_entry.score)
                          : `${formatLeaderboardScore(leaderboard.my_entry.score)} ${metricUnit}`}
                    </span>{" "}
                    · Δ места: {formatDeltaRank(leaderboard.my_entry.delta_rank)}
                    {leaderboard.my_entry.history_reason
                      ? ` (${formatLeaderboardReason(leaderboard.my_entry.history_reason)})`
                      : ""}
                  </div>
                </div>
                {mode === "compact" && !ownBranchInVisibleRows ? (
                  <StatusBadge tone="info">Отдельно (вне ТОП-10)</StatusBadge>
                ) : (
                  <StatusBadge tone="info">В сопоставимой группе</StatusBadge>
                )}
              </div>
            </div>
          ) : user.branch_ids.length > 0 ? (
            <div className="notification-item" style={{ marginBottom: 14 }}>
              <strong>Моё отделение: не включено в текущий рейтинг</strong>
              <span className="meta-note" style={{ marginTop: 0 }}>
                Причина: {formatLeaderboardReason(leaderboard.my_entry_reason)}
              </span>
            </div>
          ) : null}

          {leaderboard.status === "insufficient" ? (
            <div className="alert-box alert-warning" role="status">
              <strong>Недостаточно сопоставимых отделений для назначения мест.</strong>{" "}
              В группе учтено {leaderboard.eligible_count} объект(ов), исключено {leaderboard.excluded_count}. Ранги и места не присваиваются.
            </div>
          ) : rows.length === 0 ? (
            <EmptyState
              title="Совпадений по фильтру не найдено"
              description="Измените поисковый запрос или параметры фильтрации."
              actionLabel={filters.q ? "Сбросить поиск" : undefined}
              onAction={
                filters.q
                  ? () => {
                      onFiltersChange({ q: "", page: 1 });
                    }
                  : undefined
              }
            />
          ) : (
            <>
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Место</th>
                      <th>Отделение / населённый пункт</th>
                      <th className="num-cell">
                        {filters.direction === "attention" ? "Требует внимания · " : ""}
                        {metricUnit}
                      </th>
                      <th className="num-cell">Δ места</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => {
                      const isOwn = leaderboard.my_entry?.branch_id === row.branch_id;
                      return (
                        <tr
                          key={row.branch_id}
                          className={isOwn ? "row-highlight-own" : undefined}
                        >
                          <td>
                            <span
                              className={
                                row.rank <= 3 ? "rank-pill rank-pill-top" : "rank-pill"
                              }
                            >
                              {row.rank}
                            </span>
                          </td>
                          <td>
                            {row.can_open ? (
                              <Link to={`/branches/${row.branch_id}`} className="table-link">
                                {row.postal_code}
                              </Link>
                            ) : (
                              <span>{row.postal_code}</span>
                            )}{" "}
                            · {row.settlement_name}
                            {isOwn ? " · Моё отделение" : ""}
                          </td>
                          <td className="num-cell" title={row.score}>
                            {effectiveMetric === "deviation_pct" ? formatDeviation(row.score)
                              : effectiveMetric === "reduction_pct" ? formatReduction(row.score) : formatLeaderboardScore(row.score)}
                          </td>
                          <td
                            className="num-cell"
                            title={
                              row.history_reason
                                ? formatLeaderboardReason(row.history_reason)
                                : undefined
                            }
                          >
                            {formatDeltaRank(row.delta_rank)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {mode === "full" ? (
                <div className="pagination-bar">
                  <span className="meta-note">
                    Страница {currentPage} из {totalPages} (всего в рейтинге: {totalRows})
                  </span>
                  <div className="button-row">
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={currentPage <= 1}
                      onClick={() => {
                        onFiltersChange({ page: Math.max(1, currentPage - 1) });
                      }}
                    >
                      Назад
                    </button>
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={currentPage >= totalPages}
                      onClick={() => {
                        onFiltersChange({ page: Math.min(totalPages, currentPage + 1) });
                      }}
                    >
                      Вперёд
                    </button>
                  </div>
                </div>
              ) : null}
            </>
          )}

          {leaderboard.excluded_reasons.length > 0 ? (
            <details className="details-block">
              <summary className="details-summary">
                Исключённые объекты и причины ({leaderboard.excluded_count})
              </summary>
              <p className="meta-note">Отделения, не участвующие в расчёте мест из-за неполных или несопоставимых данных. Это показатель качества выборки, а не признак прогнозной модели.</p>
              <ul style={{ margin: "8px 0 0", paddingLeft: 18 }}>
                {leaderboard.excluded_reasons.map((item) => (
                  <li key={item.code}>
                    {formatLeaderboardReason(item.code)} — {item.count}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </>
      ) : null}

      {mode === "full" && methodologyQuery.data ? (
        <details className="details-block">
          <summary className="details-summary">
            Методология рейтинга (v{methodologyQuery.data.version})
          </summary>
          <p style={{ margin: "8px 0" }}>{methodologyQuery.data.description}</p>
          <p className="meta-note" style={{ marginTop: 0 }}>
            Минимальный размер группы: {methodologyQuery.data.min_group_size} · Минимум аналогов для базового сравнения:{" "}
            {methodologyQuery.data.min_peers} · Доступные метрики:{" "}
            {availableMetrics.map((metric) => LEADERBOARD_METRIC_LABELS[metric]).join(", ")}
          </p>
        </details>
      ) : null}
    </section>
  );
}
