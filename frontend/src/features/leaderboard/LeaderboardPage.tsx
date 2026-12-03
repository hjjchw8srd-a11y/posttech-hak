import { useQuery } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { useAuth } from "../auth/authContext";
import { DatasetPeriodNotice } from "../analytics/DatasetPeriodNotice";
import { DEFAULT_ANALYTICS_MONTH, isValidIsoMonth } from "../analytics/analyticsApi";
import { useDatasetMonths } from "../analytics/branchDataset";
import "../analytics/analytics-layout.css";
import {
  fetchBranchOptions,
  fetchRegions,
  fetchSettlements,
} from "../branches/branchesApi";
import "../branches/feature-layout.css";
import type { MapNode } from "../networkMap/mapGeometry";
import { fetchResourceTypes } from "../resources/resourcesApi";
import {
  LeaderboardSection,
  type LeaderboardFilterState,
} from "./LeaderboardSection";
import {
  formatLeaderboardScore,
  type LeaderboardDirection,
  type LeaderboardLevel,
  type LeaderboardMetric,
} from "./leaderboardApi";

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

export function LeaderboardPage() {
  const client = useApiClient();
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const [heatRankingOpen, setHeatRankingOpen] = useState(false);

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
    queryKey: scopedQueryKey(scope, "branches", { options: true }),
    queryFn: ({ signal }) => fetchBranchOptions(client, signal),
    enabled: Boolean(user),
  });

  const resourceTypesQuery = useQuery({
    queryKey: scopedQueryKey(scope, "resource-types", { all: true }),
    queryFn: ({ signal }) => fetchResourceTypes(client, signal),
    enabled: Boolean(user),
  });

  const datasetCalendar = useDatasetMonths();
  const defaultMonth = datasetCalendar.data?.at(-1) ?? DEFAULT_ANALYTICS_MONTH;
  const resolvingMonth = !searchParams.has("month") && datasetCalendar.isPending;
  const rawMonth = searchParams.get("month") ?? defaultMonth;
  const rawPage = Number(searchParams.get("page") ?? "1");
  const isMonthValid = isValidIsoMonth(rawMonth);

  const filters: LeaderboardFilterState = useMemo(
    () => ({
      level: parseLevel(searchParams.get("level")),
      month: rawMonth,
      resourceId: searchParams.get("resource_id") ?? "",
      metric: parseMetric(searchParams.get("metric")),
      cohortBranchId: searchParams.get("cohort_branch_id") ?? "",
      regionId: searchParams.get("region_id") ?? "",
      settlementId: searchParams.get("settlement_id") ?? "",
      direction: parseDirection(searchParams.get("direction")),
      q: searchParams.get("q") ?? "",
      page: Number.isInteger(rawPage) && rawPage > 0 ? rawPage : 1,
    }),
    [rawMonth, rawPage, searchParams],
  );

  const heatFilters = {
    month: rawMonth,
    region_id: filters.level === "country" ? undefined : filters.regionId || undefined,
    settlement_id: filters.level === "city" ? filters.settlementId || undefined : undefined,
    direction: filters.direction,
  };
  const heatRanking = useQuery({
    queryKey: scopedQueryKey(scope, "network-map-top", heatFilters),
    queryFn: ({ signal }) => client.request<MapNode[]>({
      method: "GET", path: "/network-map/top", query: heatFilters, signal,
    }),
    enabled: user?.role_code === "network_owner" && heatRankingOpen && isMonthValid && !resolvingMonth,
  });

  const handleFiltersChange = useCallback(
    (patch: Partial<LeaderboardFilterState>) => {
      setSearchParams((prev) => {
        const next = new URLSearchParams(prev);
        const setOrDelete = (key: string, value: string | number | undefined) => {
          if (value === undefined || value === "") {
            next.delete(key);
          } else {
            next.set(key, String(value));
          }
        };

        if (patch.level !== undefined) {
          setOrDelete("level", patch.level);
        }
        if (patch.month !== undefined) {
          setOrDelete("month", patch.month || defaultMonth);
        }
        if (patch.resourceId !== undefined) {
          setOrDelete("resource_id", patch.resourceId);
        }
        if (patch.metric !== undefined) {
          setOrDelete("metric", patch.metric);
        }
        if (patch.cohortBranchId !== undefined) {
          setOrDelete("cohort_branch_id", patch.cohortBranchId);
        }
        if (patch.regionId !== undefined) {
          setOrDelete("region_id", patch.regionId);
        }
        if (patch.settlementId !== undefined) {
          setOrDelete("settlement_id", patch.settlementId);
        }
        if (patch.direction !== undefined) {
          setOrDelete("direction", patch.direction);
        }
        if (patch.q !== undefined) {
          setOrDelete("q", patch.q);
        }
        if (patch.page !== undefined) {
          setOrDelete("page", patch.page > 1 ? patch.page : "");
        }
        return next;
      });
    },
    [defaultMonth, setSearchParams],
  );

  if (!user) {
    return null;
  }

  return (
    <div>
      <div className="feature-header">
        <div>
          <h1 className="page-title">Рейтинг энергоэффективности</h1>
          <p className="page-subtitle">
            Сопоставимые группы отделений, позиции на уровне сети, региона и города и выгрузка отчётов.
          </p>
        </div>
      </div>

      {isMonthValid ? <DatasetPeriodNotice
        month={rawMonth}
        months={datasetCalendar.data}
        onSelect={(month) => handleFiltersChange({ month, page: 1 })}
      /> : null}
      {!isMonthValid ? (
        <div className="alert-box alert-danger" role="alert">
          <span>Некорректный формат месяца: «{rawMonth}». Ожидается ГГГГ-ММ.</span>
          <div className="state-actions">
            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                handleFiltersChange({ month: defaultMonth, page: 1 });
              }}
            >
              Сбросить месяц
            </button>
          </div>
        </div>
      ) : resolvingMonth ? <LoadingState title="Загрузка периода рейтинга" /> : <>
        <details className="surface-card heat-ranking" onToggle={event => setHeatRankingOpen(event.currentTarget.open)}>
          <summary>Топ-5 отделений по теплу</summary>
          {heatRankingOpen ? <div className="disclosure-content">
            <p className="meta-note">Расход тепла как доля ориентира для сопоставимых ОПС за выбранный период.</p>
            {heatRanking.isPending ? <LoadingState title="Загрузка рейтинга по теплу" />
              : heatRanking.isError ? <ErrorState error={heatRanking.error} onRetry={() => void heatRanking.refetch()} />
              : heatRanking.data?.length ? <ul className="heat-ranking-list">
                {heatRanking.data.map(node => <li key={node.id}>
                  <span>{node.rank}</span>
                  <Link className="table-link" to={`/branches/${node.id}?month=${rawMonth}`}>ОПС {node.name}</Link>
                  <strong>{node.score == null ? "—" : `${formatLeaderboardScore(node.score)}%`}</strong>
                </li>)}
              </ul> : <p className="meta-note">За выбранный период отделений с оценкой нет.</p>}
          </div> : null}
        </details>
        <LeaderboardSection
          mode="full"
          scope={scope}
          user={user}
          branches={branchesQuery.data ?? []}
          regions={regionsQuery.data?.items ?? []}
          settlements={settlementsQuery.data?.items ?? []}
          resourceTypes={resourceTypesQuery.data?.items.filter(item => item.code !== "work_services") ?? []}
          filters={filters}
          onFiltersChange={handleFiltersChange}
        />
      </>}
    </div>
  );
}
