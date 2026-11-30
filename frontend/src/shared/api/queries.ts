import { QueryClient, queryOptions } from "@tanstack/react-query";

import type { ApiClient, ListNotificationsQuery } from "./client";

export interface QueryScopeContext {
  userId: string;
  scopeRevision: number;
}

export const authKeys = {
  health: () => ["public", 0, "health", null] as const,
  demoUsers: () => ["public", 0, "auth", "demo-users"] as const,
  currentUser: () => ["auth", "me"] as const,
};

export function scopedQueryKey<TFilters = null>(
  scope: QueryScopeContext,
  resource: string,
  filters?: TFilters,
): readonly [string, number, string, TFilters | null] {
  return [scope.userId, scope.scopeRevision, resource, filters ?? null] as const;
}

export const notificationKeys = {
  list: (scope: QueryScopeContext, filters?: ListNotificationsQuery) =>
    scopedQueryKey(scope, "notifications", filters),
};

export function createAppQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        refetchOnWindowFocus: false,
        staleTime: 30_000,
      },
      mutations: {
        retry: false,
      },
    },
  });
}

export function invalidateAnalyticsQueries(client: QueryClient, scope: QueryScopeContext) {
  return client.invalidateQueries({
    predicate: ({ queryKey }) => queryKey[0] === scope.userId
      && queryKey[1] === scope.scopeRevision
      && typeof queryKey[2] === "string"
      && (queryKey[2].startsWith("analytics-") || queryKey[2] === "leaderboard"
        || queryKey[2] === "benefit" || queryKey[2] === "receipt-expectation"),
  });
}

export function healthQueryOptions(client: ApiClient) {
  return queryOptions({
    queryKey: authKeys.health(),
    queryFn: ({ signal }) => client.getHealth(signal),
  });
}

export function demoUsersQueryOptions(client: ApiClient) {
  return queryOptions({
    queryKey: authKeys.demoUsers(),
    queryFn: ({ signal }) => client.getDemoUsers(signal),
  });
}

export function currentUserQueryOptions(client: ApiClient) {
  return queryOptions({
    queryKey: authKeys.currentUser(),
    queryFn: ({ signal }) => client.getCurrentUser({ signal, skipUnauthorizedHandler: true }),
    staleTime: 0,
  });
}

export function notificationsQueryOptions(
  client: ApiClient,
  scope: QueryScopeContext,
  filters?: ListNotificationsQuery,
) {
  return queryOptions({
    queryKey: notificationKeys.list(scope, filters),
    queryFn: ({ signal }) => client.listNotifications(filters, signal),
  });
}
