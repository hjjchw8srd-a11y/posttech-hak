import { useQuery } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";

import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { useAuth } from "../auth/authContext";
import { DatasetPeriodNotice } from "../analytics/DatasetPeriodNotice";
import { DEFAULT_ANALYTICS_MONTH, isValidIsoMonth } from "../analytics/analyticsApi";
import { useBranchDataset } from "../analytics/branchDataset";
import "../analytics/analytics-layout.css";
import {
  fetchAllBranches,
  fetchRegions,
  fetchSettlements,
} from "../branches/branchesApi";
import "../branches/feature-layout.css";
import { fetchResourceTypes } from "../resources/resourcesApi";
import {
  LeaderboardSection,
  type LeaderboardFilterState,
} from "./LeaderboardSection";
import type {
  LeaderboardDirection,
  LeaderboardLevel,
  LeaderboardMetric,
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

  const datasetBranch = branchesQuery.data?.items.find((branch) => branch.dataset_code);
  const datasetCalendar = useBranchDataset(datasetBranch?.id);
  const defaultMonth = datasetCalendar.data?.months.at(-1) ?? DEFAULT_ANALYTICS_MONTH;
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
        months={datasetCalendar.data?.months}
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
      ) : datasetBranch && datasetCalendar.isPending && !searchParams.has("month") ? null : (
        <LeaderboardSection
          mode="full"
          scope={scope}
          user={user}
          branches={branchesQuery.data?.items ?? []}
          regions={regionsQuery.data?.items ?? []}
          settlements={settlementsQuery.data?.items ?? []}
          resourceTypes={resourceTypesQuery.data?.items.filter(item => item.code !== "work_services") ?? []}
          filters={filters}
          onFiltersChange={handleFiltersChange}
        />
      )}
    </div>
  );
}
