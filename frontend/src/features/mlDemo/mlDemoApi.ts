import { useQuery } from "@tanstack/react-query";

import { scopedQueryKey } from "../../shared/api/queries";
import type { components, paths } from "../../shared/api/schema";
import { useApiClient } from "../../shared/lib/apiContext";
import { useAuth } from "../auth/authContext";

type Schemas = components["schemas"];
type BranchFilters = NonNullable<paths["/branches"]["get"]["parameters"]["query"]>;
type RankFilters = paths["/leaderboard/ml"]["get"]["parameters"]["query"];
type ForecastFilters = paths["/branches/{branch_id}/resource-forecasts"]["get"]["parameters"]["query"];
export type SourceAnalyticsFilters = NonNullable<paths["/analytics/source-resource"]["get"]["parameters"]["query"]>;
type TerritoryFilters = paths["/leaderboard/peers/territories"]["get"]["parameters"]["query"];
export type Resource = ForecastFilters["resource"];
export type Status = Schemas["ResourceForecastListDTO"]["status"];
export const PAGE_SIZE = 25;

function useScopedMlClient() {
  const client = useApiClient();
  const { user } = useAuth();
  const scope = { userId: user?.id ?? "", scopeRevision: user?.version ?? 0 };
  return { client, scope };
}

export function useMlBranches(filters: BranchFilters = {}, enabled = true) {
  const { client, scope } = useScopedMlClient();
  const query = {
    limit: filters.limit ?? PAGE_SIZE,
    offset: filters.offset,
    region_id: filters.region_id ?? undefined,
    settlement_id: filters.settlement_id ?? undefined,
    q: filters.q ?? undefined,
    branch_id: filters.branch_id ?? undefined,
  };
  return useQuery({
    queryKey: scopedQueryKey(scope, "ml-branches", query),
    queryFn: ({ signal }) => client.request<Schemas["MlBranchListDTO"]>({
      method: "GET", path: "/branches", query, signal,
    }),
    enabled,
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

export function useBranchPeers(branchId: string, month: string, enabled: boolean) {
  const { client, scope } = useScopedMlClient();
  return useQuery({
    queryKey: scopedQueryKey(scope, "branch-peers", { branchId, month }),
    queryFn: ({ signal }) => client.request<Schemas["SourcePeerDTO"] | null>({
      method: "GET", path: `/branches/${encodeURIComponent(branchId)}/source-peers`, query: { month }, signal,
    }),
    enabled: enabled && Boolean(month),
  });
}

export function useHeatOperations(branchId: string, month: string, enabled: boolean) {
  const { client, scope } = useScopedMlClient();
  return useQuery({
    queryKey: scopedQueryKey(scope, "heat-operations", { branchId, month }),
    queryFn: ({ signal }) => client.request<Schemas["HeatBranchOperationsDTO"] | null>({
      method: "GET", path: `/branches/${encodeURIComponent(branchId)}/heat-operations/${month}`, signal,
    }),
    enabled: enabled && Boolean(month),
  });
}

export function useHeatWork() {
  const { client, scope } = useScopedMlClient();
  return useQuery({
    queryKey: scopedQueryKey(scope, "heat-work"),
    queryFn: ({ signal }) => client.request<Schemas["HeatWorkDTO"][] | null>({
      method: "GET", path: "/maintenance/source-heat", signal,
    }),
  });
}

export function useHeatFinance(month: string, filters: SourceAnalyticsFilters, enabled: boolean) {
  const { client, scope } = useScopedMlClient();
  const query = {
    month, region_id: filters.region_id ?? undefined, settlement_id: filters.settlement_id ?? undefined,
    branch_id: filters.branch_id ?? undefined,
  };
  return useQuery({
    queryKey: scopedQueryKey(scope, "heat-finance", query),
    queryFn: ({ signal }) => client.request<Schemas["HeatNetworkMoneyDTO"]>({
      method: "GET", path: "/analytics/source-heat-finance", query, signal,
    }),
    enabled: enabled && Boolean(month),
  });
}

export function useSourcePeers(month: string, resource: Resource, offset: number, enabled: boolean,
  region?: string, settlement?: string) {
  const { client, scope } = useScopedMlClient();
  const query = { month, resource, offset, limit: PAGE_SIZE, region_id: region, settlement_id: settlement };
  return useQuery({
    queryKey: scopedQueryKey(scope, "source-peers", query),
    queryFn: ({ signal }) => client.request<Schemas["PeerLeaderboardDTO"]>({
      method: "GET", path: "/leaderboard/peers", query, signal,
    }),
    enabled,
  });
}

export function useSourceAnalytics(filters: SourceAnalyticsFilters, enabled = true) {
  const { client, scope } = useScopedMlClient();
  const { month, resource, region_id, settlement_id, branch_id, q, view, sort, limit, offset } = filters;
  const query = {
    month: month ?? undefined, resource, region_id: region_id ?? undefined,
    settlement_id: settlement_id ?? undefined, branch_id: branch_id ?? undefined,
    q: q ?? undefined, view, sort, limit, offset,
  };
  return useQuery({
    queryKey: scopedQueryKey(scope, "source-analytics", query),
    queryFn: ({ signal }) => client.request<Schemas["SourceAnalyticsDTO"]>({
      method: "GET", path: "/analytics/source-resource", query, signal,
    }),
    enabled,
    staleTime: 0,
    placeholderData: (previous, lastQuery) =>
      lastQuery?.queryKey[0] === scope.userId && lastQuery.queryKey[1] === scope.scopeRevision
        ? previous : undefined,
  });
}

export function useSourceTerritoryPeers(filters: TerritoryFilters, enabled: boolean) {
  const { client, scope } = useScopedMlClient();
  const query = {
    ...filters, region_id: filters.region_id ?? undefined,
    settlement_id: filters.settlement_id ?? undefined,
  };
  return useQuery({
    queryKey: scopedQueryKey(scope, "territory-peers", query),
    queryFn: ({ signal }) => client.request<Schemas["TerritoryPeersDTO"]>({
      method: "GET", path: "/leaderboard/peers/territories", query, signal,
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

export function usePrimaryCatalog(tab: "users" | "catalog" | "audit") {
  const { client, scope } = useScopedMlClient();
  return useQuery({
    queryKey: scopedQueryKey(scope, "primary-catalog", tab),
    queryFn: async ({ signal }) => {
      if (tab === "audit") {
        const audit = await client.request<Schemas["AuditList"]>({
          method: "GET", path: "/audit", signal,
        });
        return { kind: "audit" as const, audit };
      }
      const [resources, regions, roles] = await Promise.all([
        client.request<Schemas["ResourceTypeList"]>({
          method: "GET", path: "/catalogs/resource-types", query: { limit: 100 }, signal,
        }),
        client.request<Schemas["RegionList"]>({
          method: "GET", path: "/regions", query: { limit: 100 }, signal,
        }),
        client.request<Schemas["RoleList"]>({ method: "GET", path: "/roles", signal }),
      ]);
      return { kind: "catalog" as const, resources, regions, roles };
    },
    enabled: tab !== "users",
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
