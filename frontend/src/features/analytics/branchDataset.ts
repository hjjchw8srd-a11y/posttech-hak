import { useQuery } from "@tanstack/react-query";

import { scopedQueryKey } from "../../shared/api/queries";
import type { components } from "../../shared/api/schema";
import { useApiClient } from "../../shared/lib/apiContext";
import { useAuth } from "../auth/authContext";

export type BranchDataset = components["schemas"]["DatasetBranchDTO"];

export function useDatasetMonths(enabled = true) {
  const client = useApiClient();
  const { user } = useAuth();
  const scope = { userId: user?.id ?? "anonymous", scopeRevision: user?.version ?? 0 };
  return useQuery({
    queryKey: scopedQueryKey(scope, "analytics-dataset-months"),
    queryFn: ({ signal }) => client.request<string[]>({
      method: "GET",
      path: "/analytics/dataset-months",
      signal,
    }),
    enabled: Boolean(user) && enabled,
  });
}

export function useBranchDataset(branchId: string | undefined, month?: string) {
  const client = useApiClient();
  const { user } = useAuth();
  const scope = { userId: user?.id ?? "anonymous", scopeRevision: user?.version ?? 0 };
  return useQuery({
    queryKey: scopedQueryKey(scope, "analytics-branch-dataset", { branchId, month }),
    queryFn: ({ signal }) => client.request<BranchDataset | null>({
      method: "GET",
      path: `/branches/${branchId}/dataset`,
      query: { month },
      signal,
    }),
    enabled: Boolean(user && branchId),
  });
}
