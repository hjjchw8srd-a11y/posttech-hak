import { useQuery } from "@tanstack/react-query";

import { scopedQueryKey } from "../../shared/api/queries";
import type { components, paths } from "../../shared/api/schema";
import { useApiClient } from "../../shared/lib/apiContext";
import { useAuth } from "../auth/authContext";

type Schemas = components["schemas"];
type BranchFilters = NonNullable<paths["/branches"]["get"]["parameters"]["query"]>;
type RankFilters = paths["/leaderboard/ml"]["get"]["parameters"]["query"];
type ForecastFilters = paths["/branches/{branch_id}/resource-forecasts"]["get"]["parameters"]["query"];
export type Resource = ForecastFilters["resource"];
export type Status = Schemas["ResourceForecastListDTO"]["status"];
export const PAGE_SIZE = 25;

function useScopedMlClient() {
  const client = useApiClient();
  const { user } = useAuth();
  const scope = { userId: user?.id ?? "", scopeRevision: user?.version ?? 0 };
  return { client, scope };
}

export function useMlBranches(filters: BranchFilters = {}) {
  const { client, scope } = useScopedMlClient();
  const query = {
    limit: filters.limit ?? PAGE_SIZE,
    offset: filters.offset,
    region_id: filters.region_id ?? undefined,
    settlement_id: filters.settlement_id ?? undefined,
    q: filters.q ?? undefined,
  };
  return useQuery({
    queryKey: scopedQueryKey(scope, "ml-branches", query),
    queryFn: ({ signal }) => client.request<Schemas["MlBranchListDTO"]>({
      method: "GET", path: "/branches", query, signal,
    }),
    placeholderData: (previous, lastQuery) =>
      lastQuery?.queryKey[0] === scope.userId && lastQuery.queryKey[1] === scope.scopeRevision
        ? previous : undefined,
  });
}

export function useMlBranch(branchId: string) {
  const { client, scope } = useScopedMlClient();
  return useQuery({
    queryKey: scopedQueryKey(scope, "ml-branch", branchId),
    queryFn: ({ signal }) => client.request<Schemas["MlBranchDTO"]>({
      method: "GET", path: `/branches/${encodeURIComponent(branchId)}`, signal,
    }),
  });
}

export function useSourceData(branchId: string, enabled: boolean) {
  const { client, scope } = useScopedMlClient();
  return useQuery({
    queryKey: scopedQueryKey(scope, "source-data", branchId),
    queryFn: ({ signal }) => client.request<Schemas["SourceDataDTO"]>({
      method: "GET", path: `/branches/${encodeURIComponent(branchId)}/source-data`, signal,
    }),
    enabled,
  });
}

export function useSourcePeers(month: string, resource: Resource, offset: number, enabled: boolean) {
  const { client, scope } = useScopedMlClient();
  const query = { month, resource, offset, limit: PAGE_SIZE };
  return useQuery({
    queryKey: scopedQueryKey(scope, "source-peers", query),
    queryFn: ({ signal }) => client.request<Schemas["PeerLeaderboardDTO"]>({
      method: "GET", path: "/leaderboard/peers", query, signal,
    }),
    enabled,
  });
}

export function usePrimaryHeat(month: string, resource: Resource, enabled: boolean) {
  const { client, scope } = useScopedMlClient();
  const query = { month, resource };
  return useQuery({
    queryKey: scopedQueryKey(scope, "source-heat-summary", query),
    queryFn: ({ signal }) => client.request<Schemas["SourceHeatSummaryDTO"]>({
      method: "GET", path: "/analytics/source-heat", query, signal,
    }),
    enabled,
  });
}

export function usePrimaryUsers() {
  const { client, scope } = useScopedMlClient();
  return useQuery({
    queryKey: scopedQueryKey(scope, "source-users"),
    queryFn: ({ signal }) => client.request<Schemas["UserList"]>({
      method: "GET", path: "/users", signal,
    }),
  });
}

export function useMlForecasts(branchId: string, filters: ForecastFilters, enabled: boolean) {
  const { client, scope } = useScopedMlClient();
  const query = { ...filters, from: filters.from ?? undefined, to: filters.to ?? undefined };
  return useQuery({
    queryKey: scopedQueryKey(scope, "ml-forecasts", { branchId, query }),
    queryFn: ({ signal }) => client.request<Schemas["ResourceForecastListDTO"]>({
      method: "GET",
      path: `/branches/${encodeURIComponent(branchId)}/resource-forecasts`,
      query, signal,
    }),
    enabled,
    staleTime: 0,
  });
}

export function useMlRank(filters: RankFilters, enabled: boolean) {
  const { client, scope } = useScopedMlClient();
  const query = {
    ...filters,
    region_id: filters.region_id ?? undefined,
    settlement_id: filters.settlement_id ?? undefined,
  };
  return useQuery({
    queryKey: scopedQueryKey(scope, "ml-leaderboard", query),
    queryFn: ({ signal }) => client.request<Schemas["MlLeaderboardDTO"]>({
      method: "GET", path: "/leaderboard/ml", query, signal,
    }),
    enabled,
    staleTime: 0,
  });
}
