import { SelectField } from "../../shared/ui/SelectField";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";

import { ApiClientError } from "../../shared/api/client";
import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { DEFAULT_ANALYTICS_MONTH, isValidIsoMonth } from "../analytics/analyticsApi";
import "../analytics/analytics-layout.css";
import { useAuth } from "../auth/authContext";
import {
  fetchAllBranches,
  fetchRegions,
  fetchSettlements,
} from "../branches/branchesApi";
import "../branches/feature-layout.css";
import {
  LEADERBOARD_DIRECTION_LABELS,
  LEADERBOARD_LEVEL_LABELS,
  LEADERBOARD_METRIC_LABELS,
  type LeaderboardDirection,
  type LeaderboardLevel,
  type LeaderboardMetric,
} from "../leaderboard/leaderboardApi";
import { fetchMeters, fetchResourceTypes } from "../resources/resourcesApi";
import {
  downloadExportDataset,
  EXPORT_DATASET_LABELS,
  EXPORT_FORMAT_LABELS,
  type ExportDataset,
  type ExportFormat,
  type ExportQuery,
} from "./reportsApi";

type TaskStatusFilter = NonNullable<ExportQuery["status"]> | "";

const TASK_STATUS_FILTER_LABELS: Readonly<Record<NonNullable<ExportQuery["status"]>, string>> = {
  planned: "Запланирована",
  in_progress: "В работе",
  completed: "Выполнена",
  cancelled: "Отменена",
};

function parseDataset(raw: string | null): ExportDataset {
  if (
    raw === "branches" ||
    raw === "readings" ||
    raw === "tasks" ||
    raw === "consumption" ||
    raw === "leaderboard"
  ) {
    return raw;
  }
  return "consumption";
}

function parseFormat(raw: string | null): ExportFormat {
  return raw === "xlsx" ? "xlsx" : "csv";
}

function parseLevel(raw: string | null): LeaderboardLevel {
  if (raw === "region" || raw === "city") {
    return raw;
  }
  return "country";
}

function parseMetric(raw: string | null): LeaderboardMetric {
  if (
    raw === "intensity_area" ||
    raw === "intensity_visitors" ||
    raw === "reduction_pct" ||
    raw === "deviation_pct"
  ) {
    return raw;
  }
  return "intensity_area";
}

function parseDirection(raw: string | null): LeaderboardDirection {
  return raw === "attention" ? "attention" : "leaders";
}

function parseTaskStatus(raw: string | null): TaskStatusFilter {
  if (raw === "planned" || raw === "in_progress" || raw === "completed" || raw === "cancelled") {
    return raw;
  }
  return "";
}

export function ReportsPage() {
  const client = useApiClient();
  const { user, handleSessionExpired } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const [downloadStatus, setDownloadStatus] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<ApiClientError | Error | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const canExportRating = user?.role_code === "network_owner";
  const requestedDataset = parseDataset(searchParams.get("dataset"));
  const dataset = requestedDataset === "leaderboard" && !canExportRating
    ? "consumption"
    : requestedDataset;
  const format = parseFormat(searchParams.get("format"));
  const monthParam = searchParams.get("month") ?? DEFAULT_ANALYTICS_MONTH;
  const regionParam = searchParams.get("region_id") ?? "";
  const settlementParam = searchParams.get("settlement_id") ?? "";
  const branchParam = searchParams.get("branch_id") ?? "";
  const resourceParam = searchParams.get("resource_id") ?? "";
  const meterParam = searchParams.get("meter_id") ?? "";
  const statusParam = parseTaskStatus(searchParams.get("status"));
  const levelParam = parseLevel(searchParams.get("level"));
  const metricParam = parseMetric(searchParams.get("metric"));
  const cohortBranchParam = searchParams.get("cohort_branch_id") ?? "";
  const directionParam = parseDirection(searchParams.get("direction"));
  const queryParam = searchParams.get("q") ?? "";
  const sortParam = searchParams.get("sort") ?? "";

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

  const metersQuery = useQuery({
    queryKey: scopedQueryKey(scope, "meters", { all: true }),
    queryFn: ({ signal }) => fetchMeters(client, {}, signal),
    enabled: Boolean(user) && dataset === "readings",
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
  const meters = useMemo(() => metersQuery.data?.items ?? [], [metersQuery.data?.items]);

  const effectiveRegionId = useMemo(() => {
    if (dataset === "leaderboard" && levelParam === "country") {
      return "";
    }
    return regionParam;
  }, [dataset, levelParam, regionParam]);

  const filteredSettlements = useMemo(() => {
    if (!effectiveRegionId) {
      return [];
    }
    return settlements.filter((item) => item.region_id === effectiveRegionId);
  }, [effectiveRegionId, settlements]);

  const validSettlementId = useMemo(() => {
    if (!effectiveRegionId || !settlementParam) {
      return "";
    }
    if (settlementsQuery.isPending) {
      return settlementParam;
    }
    return filteredSettlements.some((item) => item.id === settlementParam) ? settlementParam : "";
  }, [effectiveRegionId, filteredSettlements, settlementParam, settlementsQuery.isPending]);

  const filteredBranches = useMemo(() => {
    const settlementIds = new Set(filteredSettlements.map((s) => s.id));
    return branches.filter((branch) => {
      if (validSettlementId) {
        return branch.settlement_id === validSettlementId;
      }
      if (effectiveRegionId && settlements.length > 0) {
        return settlementIds.has(branch.settlement_id);
      }
      return true;
    });
  }, [branches, effectiveRegionId, filteredSettlements, settlements.length, validSettlementId]);

  const validBranchId = useMemo(() => {
    if (dataset === "leaderboard" || !branchParam) {
      return "";
    }
    if (branchesQuery.isPending || settlementsQuery.isPending) {
      return branchParam;
    }
    return filteredBranches.some((b) => b.id === branchParam) ? branchParam : "";
  }, [branchParam, branchesQuery.isPending, dataset, filteredBranches, settlementsQuery.isPending]);

  const effectiveResourceId = useMemo(() => {
    if (resourceParam) {
      return resourceParam;
    }
    if (dataset === "leaderboard") {
      return (resourceTypes.find((rt) => rt.code === "electricity") ?? resourceTypes[0])?.id ?? "";
    }
    return "";
  }, [dataset, resourceParam, resourceTypes]);

  const effectiveCohortBranchId = useMemo(() => {
    if (cohortBranchParam && branches.some((b) => b.id === cohortBranchParam)) {
      return cohortBranchParam;
    }
    const primaryId = user?.branch_ids[0];
    if (primaryId && branches.some((b) => b.id === primaryId)) {
      return primaryId;
    }
    return branches[0]?.id ?? "";
  }, [branches, cohortBranchParam, user?.branch_ids]);

  const filteredMeters = useMemo(() => {
    const branchIds = new Set(filteredBranches.map((b) => b.id));
    return meters.filter((meter) => {
      if (validBranchId && meter.branch_id !== validBranchId) {
        return false;
      }
      if (!validBranchId && effectiveRegionId && !branchIds.has(meter.branch_id)) {
        return false;
      }
      if (effectiveResourceId && meter.resource_type_id !== effectiveResourceId) {
        return false;
      }
      return true;
    });
  }, [effectiveRegionId, effectiveResourceId, filteredBranches, meters, validBranchId]);

  const validMeterId = useMemo(() => {
    if (!meterParam) {
      return "";
    }
    return filteredMeters.some((m) => m.id === meterParam) ? meterParam : "";
  }, [filteredMeters, meterParam]);

  const isStaleSettlementMismatch = Boolean(
    effectiveRegionId &&
      settlementParam &&
      !settlementsQuery.isPending &&
      !filteredSettlements.some((item) => item.id === settlementParam),
  );

  const validationError = useMemo(() => {
    if (isStaleSettlementMismatch) {
      return "Выбранный населённый пункт не принадлежит текущему региону.";
    }
    if (
      (dataset === "consumption" || dataset === "leaderboard") &&
      !isValidIsoMonth(monthParam)
    ) {
      return `Некорректный формат месяца: «${monthParam}». Ожидается ГГГГ-ММ.`;
    }
    if (dataset === "readings" && monthParam && !isValidIsoMonth(monthParam)) {
      return `Некорректный формат месяца: «${monthParam}». Ожидается ГГГГ-ММ.`;
    }
    if (dataset === "leaderboard") {
      if (!effectiveResourceId) {
        return "Для выгрузки рейтинга выберите ресурс.";
      }
      if (!effectiveCohortBranchId) {
        return "Для выгрузки рейтинга необходимо доступное эталонное отделение группы.";
      }
      if (levelParam === "region" && !effectiveRegionId) {
        return "Для регионального рейтинга выберите регион.";
      }
      if (levelParam === "city" && (!effectiveRegionId || !validSettlementId)) {
        return "Для городского рейтинга выберите регион и населённый пункт.";
      }
    }
    return null;
  }, [
    dataset,
    effectiveCohortBranchId,
    effectiveRegionId,
    effectiveResourceId,
    isStaleSettlementMismatch,
    levelParam,
    monthParam,
    validSettlementId,
  ]);

  const currentExportQuery: ExportQuery = useMemo(() => {
    if (dataset === "leaderboard") {
      return {
        format,
        level: levelParam,
        month: monthParam,
        resource_id: effectiveResourceId || undefined,
        metric: metricParam,
        cohort_branch_id: effectiveCohortBranchId || undefined,
        region_id: levelParam === "country" ? undefined : effectiveRegionId || undefined,
        settlement_id: levelParam === "city" ? validSettlementId || undefined : undefined,
        direction: directionParam,
        q: queryParam.trim() || undefined,
      };
    }

    return {
      format,
      month:
        dataset === "consumption" || dataset === "readings"
          ? monthParam || undefined
          : undefined,
      resource_id:
        dataset === "consumption" || dataset === "readings"
          ? effectiveResourceId || undefined
          : undefined,
      meter_id: dataset === "readings" ? validMeterId || undefined : undefined,
      status: dataset === "tasks" ? statusParam || undefined : undefined,
      region_id: effectiveRegionId || undefined,
      settlement_id: validSettlementId || undefined,
      branch_id: validBranchId || undefined,
      q: queryParam.trim() || undefined,
      sort: sortParam.trim() || undefined,
    };
  }, [
    dataset,
    directionParam,
    effectiveCohortBranchId,
    effectiveRegionId,
    effectiveResourceId,
    format,
    levelParam,
    metricParam,
    monthParam,
    queryParam,
    sortParam,
    statusParam,
    validBranchId,
    validMeterId,
    validSettlementId,
  ]);

  const exportMutation = useMutation({
    mutationFn: async (exportPayload: { dataset: ExportDataset; query: ExportQuery }) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      return downloadExportDataset({
        client,
        dataset: exportPayload.dataset,
        query: exportPayload.query,
        onUnauthorized: handleSessionExpired,
        signal: controller.signal,
      });
    },
    onSuccess: (result) => {
      setDownloadError(null);
      setDownloadStatus(`Файл «${result.filename}» успешно сформирован и скачан.`);
    },
    onError: (error) => {
      if (error instanceof ApiClientError && error.kind === "aborted") {
        setDownloadStatus("Выгрузка отменена пользователем.");
        setDownloadError(null);
        return;
      }
      setDownloadStatus(null);
      setDownloadError(
        error instanceof Error ? error : new Error("Не удалось выполнить выгрузку отчёта."),
      );
    },
  });

  const updateParams = useCallback(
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

  const handleDownloadClick = useCallback(() => {
    if (validationError || exportMutation.isPending) {
      return;
    }
    setDownloadStatus(null);
    setDownloadError(null);
    exportMutation.mutate({ dataset, query: currentExportQuery });
  }, [currentExportQuery, dataset, exportMutation, validationError]);

  if (!user) {
    return null;
  }

  return (
    <div>
      <div className="feature-header">
        <div>
          <h1 className="page-title">Отчёты и выгрузка данных</h1>
          <p className="page-subtitle">
            Формирование файлов CSV и XLSX на сервере по текущим фильтрам и вашей области доступа (лимит 10 000 строк).
          </p>
        </div>
        <StatusBadge tone="info">Без клиентских mocks</StatusBadge>
      </div>

      {branchesQuery.isPending || regionsQuery.isPending || resourceTypesQuery.isPending ? (
        <LoadingState title="Подготовка параметров выгрузки" description="Загружаем справочники и отделения…" />
      ) : (
        <section className="surface-card" aria-label="Параметры экспорта">
          <div className="form-grid">
            <div className="field-group">
              <label htmlFor="export-dataset" className="field-label">
                Набор данных *
              </label>
              <SelectField
                id="export-dataset"
                className="field-select"
                value={dataset}
                onChange={(event) => {
                  setDownloadStatus(null);
                  setDownloadError(null);
                  updateParams({
                    dataset: event.target.value,
                    sort: null,
                    meter_id: null,
                    status: null,
                  });
                }}
              >
                {(Object.keys(EXPORT_DATASET_LABELS) as ExportDataset[])
                  .filter((key) => key !== "leaderboard" || canExportRating)
                  .map((key) => (
                  <option key={key} value={key}>
                    {EXPORT_DATASET_LABELS[key]}
                  </option>
                ))}
              </SelectField>
            </div>

            <div className="field-group">
              <label htmlFor="export-format" className="field-label">
                Формат файла *
              </label>
              <SelectField
                id="export-format"
                className="field-select"
                value={format}
                onChange={(event) => {
                  updateParams({ format: event.target.value });
                }}
              >
                {(Object.keys(EXPORT_FORMAT_LABELS) as ExportFormat[]).map((key) => (
                  <option key={key} value={key}>
                    {EXPORT_FORMAT_LABELS[key]}
                  </option>
                ))}
              </SelectField>
            </div>

            {dataset === "consumption" || dataset === "readings" || dataset === "leaderboard" ? (
              <div className="field-group">
                <label htmlFor="export-month" className="field-label">
                  Период (месяц)
                </label>
                <input
                  id="export-month"
                  type="month"
                  className="field-input"
                  value={monthParam}
                  onChange={(event) => {
                    updateParams({ month: event.target.value || null });
                  }}
                />
              </div>
            ) : null}

            {dataset === "leaderboard" ? (
              <>
                <div className="field-group">
                  <label htmlFor="export-level" className="field-label">
                    Уровень рейтинга *
                  </label>
                  <SelectField
                    id="export-level"
                    className="field-select"
                    value={levelParam}
                    onChange={(event) => {
                      const nextLevel = event.target.value as LeaderboardLevel;
                      if (nextLevel === "country") {
                        updateParams({
                          level: nextLevel,
                          region_id: null,
                          settlement_id: null,
                          branch_id: null,
                        });
                        return;
                      }
                      const nextRegionId = regionParam || regions[0]?.id || "";
                      if (nextLevel === "region") {
                        updateParams({
                          level: nextLevel,
                          region_id: nextRegionId || null,
                          settlement_id: null,
                        });
                        return;
                      }
                      const cities = settlements.filter((s) => s.region_id === nextRegionId);
                      updateParams({
                        level: nextLevel,
                        region_id: nextRegionId || null,
                        settlement_id: cities[0]?.id || null,
                      });
                    }}
                  >
                    {(Object.keys(LEADERBOARD_LEVEL_LABELS) as LeaderboardLevel[]).map((key) => (
                      <option key={key} value={key}>
                        {LEADERBOARD_LEVEL_LABELS[key]}
                      </option>
                    ))}
                  </SelectField>
                </div>

                <div className="field-group">
                  <label htmlFor="export-metric" className="field-label">
                    Метрика рейтинга *
                  </label>
                  <SelectField
                    id="export-metric"
                    className="field-select"
                    value={metricParam}
                    onChange={(event) => {
                      updateParams({ metric: event.target.value });
                    }}
                  >
                    {(Object.keys(LEADERBOARD_METRIC_LABELS) as LeaderboardMetric[]).map((key) => (
                      <option key={key} value={key}>
                        {LEADERBOARD_METRIC_LABELS[key]}
                      </option>
                    ))}
                  </SelectField>
                </div>

                <div className="field-group">
                  <label htmlFor="export-cohort-branch" className="field-label">
                    Эталон группы *
                  </label>
                  <SelectField
                    id="export-cohort-branch"
                    className="field-select"
                    value={effectiveCohortBranchId}
                    onChange={(event) => {
                      updateParams({ cohort_branch_id: event.target.value || null });
                    }}
                  >
                    {branches.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.postal_code} · {b.area_m2} м²
                      </option>
                    ))}
                  </SelectField>
                </div>

                <div className="field-group">
                  <label htmlFor="export-direction" className="field-label">
                    Направление *
                  </label>
                  <SelectField
                    id="export-direction"
                    className="field-select"
                    value={directionParam}
                    onChange={(event) => {
                      updateParams({ direction: event.target.value });
                    }}
                  >
                    {(Object.keys(LEADERBOARD_DIRECTION_LABELS) as LeaderboardDirection[]).map(
                      (key) => (
                        <option key={key} value={key}>
                          {LEADERBOARD_DIRECTION_LABELS[key]}
                        </option>
                      ),
                    )}
                  </SelectField>
                </div>
              </>
            ) : null}

            {dataset !== "leaderboard" || levelParam !== "country" ? (
              <>
                <div className="field-group">
                  <label htmlFor="export-region" className="field-label">
                    Регион
                  </label>
                  <SelectField
                    id="export-region"
                    className="field-select"
                    value={effectiveRegionId}
                    onChange={(event) => {
                      updateParams({
                        region_id: event.target.value || null,
                        settlement_id: null,
                        branch_id: null,
                        meter_id: null,
                      });
                    }}
                  >
                    <option value="">Все регионы</option>
                    {regions.map((region) => (
                      <option key={region.id} value={region.id}>
                        {region.name}
                      </option>
                    ))}
                  </SelectField>
                </div>

                {dataset !== "leaderboard" || levelParam === "city" ? (
                  <div className="field-group">
                    <label htmlFor="export-settlement" className="field-label">
                      Населённый пункт
                    </label>
                    <SelectField
                      id="export-settlement"
                      className="field-select"
                      value={validSettlementId}
                      disabled={!effectiveRegionId}
                      onChange={(event) => {
                        updateParams({
                          settlement_id: event.target.value || null,
                          branch_id: null,
                          meter_id: null,
                        });
                      }}
                    >
                      <option value="">Все населённые пункты</option>
                      {filteredSettlements.map((settlement) => (
                        <option key={settlement.id} value={settlement.id}>
                          {settlement.name}
                        </option>
                      ))}
                    </SelectField>
                  </div>
                ) : null}
              </>
            ) : null}

            {dataset !== "leaderboard" ? (
              <div className="field-group">
                <label htmlFor="export-branch" className="field-label">
                  Отделение
                </label>
                <SelectField
                  id="export-branch"
                  className="field-select"
                  value={validBranchId}
                  onChange={(event) => {
                    updateParams({
                      branch_id: event.target.value || null,
                      meter_id: null,
                    });
                  }}
                >
                  <option value="">Все отделения</option>
                  {filteredBranches.map((branch) => (
                    <option key={branch.id} value={branch.id}>
                      {branch.postal_code} · {branch.address}
                    </option>
                  ))}
                </SelectField>
              </div>
            ) : null}

            {dataset === "consumption" || dataset === "readings" || dataset === "leaderboard" ? (
              <div className="field-group">
                <label htmlFor="export-resource" className="field-label">
                  Ресурс{dataset === "leaderboard" ? " *" : ""}
                </label>
                <SelectField
                  id="export-resource"
                  className="field-select"
                  value={effectiveResourceId}
                  onChange={(event) => {
                    updateParams({
                      resource_id: event.target.value || null,
                      meter_id: null,
                    });
                  }}
                >
                  {dataset !== "leaderboard" ? <option value="">Все ресурсы</option> : null}
                  {resourceTypes.map((rt) => (
                    <option key={rt.id} value={rt.id}>
                      {rt.name} ({rt.unit_label})
                    </option>
                  ))}
                </SelectField>
              </div>
            ) : null}

            {dataset === "readings" ? (
              <div className="field-group">
                <label htmlFor="export-meter" className="field-label">
                  Прибор учёта
                </label>
                <SelectField
                  id="export-meter"
                  className="field-select"
                  value={validMeterId}
                  onChange={(event) => {
                    updateParams({ meter_id: event.target.value || null });
                  }}
                >
                  <option value="">Все приборы</option>
                  {filteredMeters.map((meter) => (
                    <option key={meter.id} value={meter.id}>
                      {meter.serial_number ?? "Б/Н"} ({meter.id.slice(0, 8)})
                    </option>
                  ))}
                </SelectField>
              </div>
            ) : null}

            {dataset === "tasks" ? (
              <div className="field-group">
                <label htmlFor="export-task-status" className="field-label">
                  Статус работ
                </label>
                <SelectField
                  id="export-task-status"
                  className="field-select"
                  value={statusParam}
                  onChange={(event) => {
                    updateParams({ status: event.target.value || null });
                  }}
                >
                  <option value="">Все статусы</option>
                  {(Object.keys(TASK_STATUS_FILTER_LABELS) as NonNullable<ExportQuery["status"]>[]).map(
                    (statusKey) => (
                      <option key={statusKey} value={statusKey}>
                        {TASK_STATUS_FILTER_LABELS[statusKey]}
                      </option>
                    ),
                  )}
                </SelectField>
              </div>
            ) : null}

            <div className="field-group">
              <label htmlFor="export-q" className="field-label">
                Поисковый фильтр
              </label>
              <input
                id="export-q"
                type="search"
                className="field-input"
                placeholder="Индекс, адрес или текст…"
                value={queryParam}
                onChange={(event) => {
                  updateParams({ q: event.target.value || null });
                }}
              />
            </div>
          </div>

          {validationError ? (
            <div className="alert-box alert-warning" role="alert">
              {validationError}
            </div>
          ) : null}

          {downloadError ? (
            <ErrorState
              error={downloadError}
              title="Не удалось скачать отчёт"
              onRetry={handleDownloadClick}
            />
          ) : null}

          {downloadStatus ? (
            <div className="alert-box" style={{ background: "var(--color-info-bg)", borderColor: "#c5d9f4" }} role="status">
              {downloadStatus}
            </div>
          ) : null}

          <div className="button-row">
            <button
              type="button"
              className="action-button"
              disabled={Boolean(validationError) || exportMutation.isPending}
              onClick={handleDownloadClick}
            >
              {exportMutation.isPending
                ? "Формирование файла…"
                : `Скачать ${EXPORT_FORMAT_LABELS[format]}`}
            </button>

            {exportMutation.isPending ? (
              <button
                type="button"
                className="secondary-button"
                onClick={() => {
                  abortRef.current?.abort();
                }}
              >
                Отменить выгрузку
              </button>
            ) : null}

            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                setDownloadStatus(null);
                setDownloadError(null);
                setSearchParams(new URLSearchParams());
              }}
            >
              Сбросить параметры
            </button>
          </div>
        </section>
      )}
    </div>
  );
}
