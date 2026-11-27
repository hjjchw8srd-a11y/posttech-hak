import { useQuery } from "@tanstack/react-query";

import { scopedQueryKey } from "../../shared/api/queries";
import type { components, paths } from "../../shared/api/schema";
import { useApiClient } from "../../shared/lib/apiContext";
import { useAuth } from "../auth/authContext";

type Schemas = components["schemas"];
type BranchFilters = NonNullable<paths["/ml-demo/branches"]["get"]["parameters"]["query"]>;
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
  };
  return useQuery({
    queryKey: scopedQueryKey(scope, "ml-branches", query),
    queryFn: ({ signal }) => client.request<Schemas["MlBranchListDTO"]>({
      method: "GET", path: "/ml-demo/branches", query, signal,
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
      method: "GET", path: `/ml-demo/branches/${encodeURIComponent(branchId)}`, signal,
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
