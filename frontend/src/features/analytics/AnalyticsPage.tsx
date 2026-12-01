import { SelectField } from "../../shared/ui/SelectField";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { ApiClientError } from "../../shared/api/client";
import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { currentMonth } from "../../shared/lib/format";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { MonthInput } from "./MonthInput";
import { DatasetPeriodNotice } from "./DatasetPeriodNotice";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { useAuth } from "../auth/authContext";
import {
  fetchAllBranches,
  fetchRegions,
  fetchSettlements,
} from "../branches/branchesApi";
import "../branches/feature-layout.css";
import { downloadExportDataset, type ExportFormat } from "../reports/reportsApi";
import { fetchResourceTypes } from "../resources/resourcesApi";
import "./analytics-layout.css";
import {
  ANALYTICS_PAGE_LIMIT,
  DEFAULT_ANALYTICS_MONTH,
  fetchAnomalies,
  fetchConsumption,
  fetchRecommendations,
  formatCurrencyValue,
  formatDeviation,
  formatMetricOrMissing,
  formatReasonLabel,
  isValidIsoMonth,
  QUALITY_LABELS,
  QUALITY_TONES,
  UNIT_LABELS,
} from "./analyticsApi";
import { useBranchDataset } from "./branchDataset";
import { RecommendationCard } from "./RecommendationCard";
import { ReceiptPanel, type ReceiptUploadRequest } from "./ReceiptPanel";

type AnalyticsTabKey = "consumption" | "anomalies" | "recommendations";

function parseAnalyticsTab(raw: string | null): AnalyticsTabKey {
  if (raw === "anomalies" || raw === "recommendations") {
    return raw;
  }
  return "consumption";
}

function defaultSortForTab(tab: AnalyticsTabKey): string {
  if (tab === "anomalies") {
    return "-deviation_pct";
  }
  if (tab === "recommendations") {
    return "-potential_saving_rub";
  }
  return "branch_id";
}

export function AnalyticsPage() {
  const client = useApiClient();
  const { user, handleSessionExpired } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const [exportMessage, setExportMessage] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [uploadRequest, setUploadRequest] = useState<ReceiptUploadRequest>();
  const exportAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      exportAbortRef.current?.abort();
    };
  }, []);

  const activeTab = parseAnalyticsTab(searchParams.get("tab"));
  const requestedMonth = searchParams.get("month")?.trim() ?? null;
  const regionParam = searchParams.get("region_id") ?? "";
  const settlementParam = searchParams.get("settlement_id") ?? "";
  const branchParam = searchParams.get("branch_id") ?? "";
  const resourceParam = searchParams.get("resource_id") ?? "";
  const queryParam = searchParams.get("q") ?? "";
  const sortParam = searchParams.get("sort") ?? defaultSortForTab(activeTab);
  const rawPage = Number(searchParams.get("page") ?? "1");
  const page = Number.isInteger(rawPage) && rawPage > 0 ? rawPage : 1;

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
  const datasetBranchId = branches.find((branch) => branch.dataset_code)?.id;
  const datasetCalendar = useBranchDataset(datasetBranchId);
  const latestDatasetMonth = datasetCalendar.data?.months.at(-1);
  const resolvingDefaultMonth = requestedMonth === null &&
    (branchesQuery.isPending || (Boolean(datasetBranchId) && datasetCalendar.isPending));
  const monthParam = requestedMonth ?? latestDatasetMonth ?? DEFAULT_ANALYTICS_MONTH;
  const isMonthValid = isValidIsoMonth(monthParam);
  const receiptMonth = isMonthValid && !resolvingDefaultMonth && monthParam <= currentMonth()
    ? monthParam
    : undefined;
  const employeeBranchId = user?.role_code === "employee" ? user.primary_branch_id : null;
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
    const settlementIds = new Set(filteredSettlements.map((s) => s.id));
    return branches.filter((branch) => {
      if (validSettlementParam) {
        return branch.settlement_id === validSettlementParam;
      }
      if (regionParam && settlements.length > 0) {
        return settlementIds.has(branch.settlement_id);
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

  const listQueryFilters = useMemo(
    () => ({
      month: monthParam,
      region_id: regionParam || undefined,
      settlement_id: validSettlementParam || undefined,
      branch_id: validBranchParam || undefined,
      resource_id: resourceParam || undefined,
      q: queryParam.trim() || undefined,
      sort: sortParam,
      limit: ANALYTICS_PAGE_LIMIT,
      offset: (page - 1) * ANALYTICS_PAGE_LIMIT,
    }),
    [
      monthParam,
      page,
      queryParam,
      regionParam,
      resourceParam,
      sortParam,
      validBranchParam,
      validSettlementParam,
    ],
  );

  const canRunQuery = Boolean(user) && isMonthValid && !isStaleSettlementMismatch && !resolvingDefaultMonth;

  const consumptionQuery = useQuery({
    queryKey: scopedQueryKey(scope, "analytics-consumption", listQueryFilters),
    queryFn: ({ signal }) => fetchConsumption(client, listQueryFilters, signal),
    enabled: canRunQuery && activeTab === "consumption",
  });

  const anomaliesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "analytics-anomalies", listQueryFilters),
    queryFn: ({ signal }) => fetchAnomalies(client, listQueryFilters, signal),
    enabled: canRunQuery && activeTab === "anomalies",
  });

  const recommendationsQuery = useQuery({
    queryKey: scopedQueryKey(scope, "analytics-recommendations", listQueryFilters),
    queryFn: ({ signal }) => fetchRecommendations(client, listQueryFilters, signal),
    enabled: canRunQuery && activeTab === "recommendations",
  });

  const exportConsumptionMutation = useMutation({
    mutationFn: async (format: ExportFormat) => {
      exportAbortRef.current?.abort();
      const controller = new AbortController();
      exportAbortRef.current = controller;
      return downloadExportDataset({
        client,
        dataset: "consumption",
        query: {
          format,
          month: monthParam,
          resource_id: resourceParam || undefined,
          region_id: regionParam || undefined,
          settlement_id: validSettlementParam || undefined,
          branch_id: validBranchParam || undefined,
          q: queryParam.trim() || undefined,
          sort: activeTab === "consumption" ? sortParam : "branch_id",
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
          : "Не удалось выгрузить данные потребления.",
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

  if (!user) {
    return null;
  }

  const activeQuery =
    activeTab === "consumption"
      ? consumptionQuery
      : activeTab === "anomalies"
        ? anomaliesQuery
        : recommendationsQuery;

  const totalCount =
    activeTab === "consumption"
      ? consumptionQuery.data?.total ?? 0
      : activeTab === "anomalies"
        ? anomaliesQuery.data?.total ?? 0
        : recommendationsQuery.data?.total ?? 0;

  const totalPages = Math.max(1, Math.ceil(totalCount / ANALYTICS_PAGE_LIMIT));

  return (
    <div>
      <div className="feature-header">
        <div>
          <h1 className="page-title">Аналитика потребления и отклонений</h1>
          <p className="page-subtitle">
            Показатели по отделениям, выявленные аномалии и объяснимые рекомендации с формулами и допущениями.
          </p>
        </div>
        <div className="button-row">
          {employeeBranchId ? (
            <button type="button" className="action-button" disabled={!receiptMonth}
              onClick={() => setUploadRequest({ month: receiptMonth })}>
              Загрузить квитанцию
            </button>
          ) : null}
          <Link to="/analytics/benefit-demo"
            className={employeeBranchId ? "secondary-button benefit-calculator-link" : "action-button benefit-calculator-link"}>
            Демо калькулятора выгоды
          </Link>
          <details className="action-menu">
            <summary className="secondary-button">Скачать</summary>
            <div className="action-menu-content">
          <button
            type="button"
            className="secondary-button"
            disabled={!canRunQuery || exportConsumptionMutation.isPending}
            onClick={() => {
              setExportMessage(null);
              setExportError(null);
              exportConsumptionMutation.mutate("csv");
            }}
          >
            {exportConsumptionMutation.isPending ? "Выгрузка…" : "Экспорт потребления (CSV)"}
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={!canRunQuery || exportConsumptionMutation.isPending}
            onClick={() => {
              setExportMessage(null);
              setExportError(null);
              exportConsumptionMutation.mutate("xlsx");
            }}
          >
            {exportConsumptionMutation.isPending ? "Выгрузка…" : "Экспорт потребления (XLSX)"}
          </button>
            </div>
          </details>
        </div>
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

      {employeeBranchId ? (
        <ReceiptPanel key={employeeBranchId} branchId={employeeBranchId} scope={scope}
          resources={resourceTypes} initialMonth={receiptMonth} uploadRequest={uploadRequest} />
      ) : null}

      <section className="surface-card" aria-label="Фильтры аналитики">
        <div className="tab-row" role="tablist" aria-label="Разделы аналитики">
          {(
            [
              ["consumption", "Потребление и удельные"],
              ["anomalies", "Аномалии"],
              ["recommendations", "Рекомендации"],
            ] as const
          ).map(([tabKey, label]) => (
            <button
              key={tabKey}
              type="button"
              role="tab"
              aria-selected={activeTab === tabKey}
              className={activeTab === tabKey ? "tab-button tab-button-active" : "tab-button"}
              onClick={() => {
                updateParams({
                  tab: tabKey,
                  sort: defaultSortForTab(tabKey),
                  page: "1",
                });
              }}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="filter-grid">
          <div className="field-group">
            <label htmlFor="analytics-month" className="field-label">
              Месяц
            </label>
            <MonthInput
              id="analytics-month"
              value={resolvingDefaultMonth ? "" : monthParam}
              disabled={resolvingDefaultMonth}
              onChange={(month) => updateParams({ month, page: "1" })}
            />
          </div>

          <div className="field-group">
            <label htmlFor="analytics-region" className="field-label">
              Регион
            </label>
            <SelectField
              id="analytics-region"
              className="field-select"
              value={regionParam}
              onChange={(event) => {
                updateParams({
                  region_id: event.target.value || null,
                  settlement_id: null,
                  branch_id: null,
                  page: "1",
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

          <div className="field-group">
            <label htmlFor="analytics-settlement" className="field-label">
              Населённый пункт
            </label>
            <SelectField
              id="analytics-settlement"
              className="field-select"
              value={validSettlementParam}
              disabled={!regionParam}
              onChange={(event) => {
                updateParams({
                  settlement_id: event.target.value || null,
                  branch_id: null,
                  page: "1",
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

          <div className="field-group">
            <label htmlFor="analytics-branch" className="field-label">
              Отделение
            </label>
            <SelectField
              id="analytics-branch"
              className="field-select"
              value={validBranchParam}
              onChange={(event) => {
                updateParams({ branch_id: event.target.value || null, page: "1" });
              }}
            >
              <option value="">Все доступные отделения</option>
              {filteredBranches.map((branch) => (
                <option key={branch.id} value={branch.id}>
                  {branch.postal_code} · {branch.address}
                </option>
              ))}
            </SelectField>
          </div>

          <div className="field-group">
            <label htmlFor="analytics-resource" className="field-label">
              Ресурс
            </label>
            <SelectField
              id="analytics-resource"
              className="field-select"
              value={resourceParam}
              onChange={(event) => {
                updateParams({ resource_id: event.target.value || null, page: "1" });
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

          <div className="field-group">
            <label htmlFor="analytics-search" className="field-label">
              Поиск
            </label>
            <input
              id="analytics-search"
              type="search"
              className="field-input"
              placeholder="Индекс, ресурс, причина…"
              value={queryParam}
              onChange={(event) => {
                updateParams({ q: event.target.value || null, page: "1" });
              }}
            />
          </div>

          <div className="field-group">
            <label htmlFor="analytics-sort" className="field-label">
              Сортировка
            </label>
            <SelectField
              id="analytics-sort"
              className="field-select"
              value={sortParam}
              onChange={(event) => {
                updateParams({ sort: event.target.value, page: "1" });
              }}
            >
              {activeTab === "consumption" ? (
                <>
                  <option value="branch_id">Отделение (по возрастанию)</option>
                  <option value="-branch_id">Отделение (по убыванию)</option>
                </>
              ) : activeTab === "anomalies" ? (
                <>
                  <option value="-deviation_pct">Отклонение (сначала наибольшие)</option>
                  <option value="deviation_pct">Отклонение (по возрастанию)</option>
                </>
              ) : (
                <>
                  <option value="-potential_saving_rub">Потенциал экономии (сначала наибольшие)</option>
                  <option value="potential_saving_rub">Потенциал экономии (по возрастанию)</option>
                </>
              )}
            </SelectField>
          </div>
        </div>
      </section>

      {isMonthValid ? <DatasetPeriodNotice
        month={monthParam}
        months={datasetCalendar.data?.months}
        onSelect={(month) => updateParams({ month, page: "1" })}
      /> : null}

      {!isMonthValid ? (
        <div className="alert-box alert-danger" role="alert">
          <span>Некорректный период: «{monthParam}». Ожидается формат ГГГГ-ММ.</span>
          <div className="state-actions">
            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                updateParams({ month: null, page: "1" });
              }}
            >
              Сбросить период
            </button>
          </div>
        </div>
      ) : isStaleSettlementMismatch ? (
        <div className="alert-box alert-warning" role="alert">
          <span>Выбранный населённый пункт не принадлежит текущему региону.</span>
          <div className="state-actions">
            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                updateParams({ settlement_id: null, branch_id: null, page: "1" });
              }}
            >
              Сбросить населённый пункт
            </button>
          </div>
        </div>
      ) : activeQuery.isPending ? (
        <LoadingState title="Загрузка аналитики" description="Обрабатываем показатели с сервера…" />
      ) : activeQuery.isError ? (
        <ErrorState
          error={activeQuery.error}
          title="Не удалось загрузить данные аналитики"
          onRetry={() => {
            void activeQuery.refetch();
          }}
        />
      ) : totalCount === 0 ? (
        <EmptyState
          title="Записи не найдены"
          description="По выбранному периоду и фильтрам данные отсутствуют."
          actionLabel="Сбросить фильтры"
          onAction={() => {
            updateParams({
              region_id: null,
              settlement_id: null,
              branch_id: null,
              resource_id: null,
              q: null,
              page: "1",
            });
          }}
        />
      ) : (
        <section className="surface-card">
          {activeTab === "consumption" && consumptionQuery.data ? (
            <>
              <div className="feature-header">
                <h2 className="card-title" style={{ marginBottom: 0 }}>
                  Потребление и удельные показатели ({consumptionQuery.data.total})
                </h2>
                <span className="meta-note" style={{ marginTop: 0 }}>
                  Ревизия: {consumptionQuery.data.revision}
                </span>
              </div>
              <p id="consumption-benchmark-method" className="meta-note">
                {user.role_code === "employee"
                  ? "В колонке «Ожидаемое» показан обезличенный ориентир отделений вашей сети. "
                  : ""}
                Для каждого ресурса и месяца берётся медиана удельного расхода минимум пяти
                других сопоставимых ОПС.
              </p>
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Отделение</th>
                      <th>Ресурс</th>
                      <th>Месяц</th>
                      <th className="num-cell">Объём</th>
                      <th className="num-cell">Стоимость</th>
                      <th className="num-cell">На м²</th>
                      <th className="num-cell">На посетителя</th>
                      <th className="num-cell" aria-describedby="consumption-benchmark-method">Ожидаемое</th>
                      <th className="num-cell">Отклонение</th>
                      <th>Статус и причина</th>
                    </tr>
                  </thead>
                  <tbody>
                    {consumptionQuery.data.items.map((row) => {
                      const branch = branchesById.get(row.branch_id);
                      const rt = resourceTypesById.get(row.resource_id);
                      const unit = rt ? rt.unit_label : UNIT_LABELS.custom;
                      return (
                        <tr key={`${row.branch_id}-${row.resource_id}-${row.month}`}>
                          <td>
                            {branch ? (
                              <Link to={`/branches/${branch.id}`} className="table-link">
                                {branch.postal_code}
                              </Link>
                            ) : (
                              row.branch_id
                            )}
                          </td>
                          <td>{rt ? rt.name : row.resource_id}</td>
                          <td>{row.month}</td>
                          <td className="num-cell">
                            {formatMetricOrMissing(row.quantity, unit)}
                          </td>
                          <td className="num-cell">{formatCurrencyValue(row.cost_rub)}</td>
                          <td className="num-cell">
                            {formatMetricOrMissing(row.intensity_area, `${unit}/м²`)}
                          </td>
                          <td className="num-cell">
                            {formatMetricOrMissing(row.intensity_visitors, `${unit}/посет.`)}
                          </td>
                          <td className="num-cell">
                            {rt?.code === "work_services" ? "Неприменимо" : (
                              row.comparison_reason
                                ? <span className="comparison-reason">{formatReasonLabel(row.comparison_reason)}</span>
                                : formatMetricOrMissing(row.expected, unit)
                            )}
                          </td>
                          <td className="num-cell">
                            {formatDeviation(row.deviation_pct)}
                          </td>
                          <td>
                            <StatusBadge tone={QUALITY_TONES[row.quality]}>
                              {QUALITY_LABELS[row.quality]}
                            </StatusBadge>
                            {row.reason && row.reason !== row.comparison_reason ? (
                              <div className="meta-note" style={{ marginTop: 4 }}>
                                {formatReasonLabel(row.reason)}
                              </div>
                            ) : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          ) : null}

          {activeTab === "anomalies" && anomaliesQuery.data ? (
            <>
              <div className="feature-header">
                <h2 className="card-title" style={{ marginBottom: 0 }}>
                  Выявленные аномалии ({anomaliesQuery.data.total})
                </h2>
                <span className="meta-note" style={{ marginTop: 0 }}>
                  Ревизия: {anomaliesQuery.data.revision}
                </span>
              </div>
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Отделение</th>
                      <th>Ресурс</th>
                      <th>Месяц</th>
                      <th className="num-cell">Факт</th>
                      <th className="num-cell">Ожидаемое</th>
                      <th className="num-cell">Отклонение</th>
                      <th>Метод</th>
                      <th>Качество</th>
                    </tr>
                  </thead>
                  <tbody>
                    {anomaliesQuery.data.items.map((item) => {
                      const branch = branchesById.get(item.branch_id);
                      const rt = resourceTypesById.get(item.resource_id);
                      const unit = rt ? rt.unit_label : "";
                      return (
                        <tr key={item.id}>
                          <td>
                            {branch ? (
                              <Link to={`/branches/${branch.id}`} className="table-link">
                                {branch.postal_code}
                              </Link>
                            ) : (
                              item.branch_id
                            )}
                          </td>
                          <td>{rt ? rt.name : item.resource_id}</td>
                          <td>{item.month}</td>
                          <td className="num-cell">
                            {formatMetricOrMissing(item.observed, unit)}
                          </td>
                          <td className="num-cell">
                            {formatMetricOrMissing(item.expected, unit)}
                          </td>
                          <td className="num-cell">{formatDeviation(item.deviation_pct)}</td>
                          <td>{item.method}</td>
                          <td>
                            <StatusBadge tone={QUALITY_TONES[item.quality]}>
                              {QUALITY_LABELS[item.quality]}
                            </StatusBadge>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          ) : null}

          {activeTab === "recommendations" && recommendationsQuery.data ? (
            <>
              <div className="feature-header">
                <h2 className="card-title" style={{ marginBottom: 0 }}>
                  Рекомендации по экономии ({recommendationsQuery.data.total})
                </h2>
                <span className="meta-note" style={{ marginTop: 0 }}>
                  Ревизия: {recommendationsQuery.data.revision}
                </span>
              </div>
              <div className="demo-user-list">
                {recommendationsQuery.data.items.map((rec) => (
                  <RecommendationCard
                    key={rec.id}
                    recommendation={rec}
                    branch={branchesById.get(rec.branch_id)}
                    resourceType={resourceTypesById.get(rec.resource_id)}
                  />
                ))}
              </div>
            </>
          ) : null}

          <div className="pagination-bar">
            <span className="meta-note">
              Страница {page} из {totalPages} (всего: {totalCount})
            </span>
            <div className="button-row">
              <button
                type="button"
                className="secondary-button"
                disabled={page <= 1}
                onClick={() => {
                  updateParams({ page: String(Math.max(1, page - 1)) });
                }}
              >
                Назад
              </button>
              <button
                type="button"
                className="secondary-button"
                disabled={page >= totalPages}
                onClick={() => {
                  updateParams({ page: String(Math.min(totalPages, page + 1)) });
                }}
              >
                Вперёд
              </button>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
