import { describe, expect, it } from "vitest";
import { createAppQueryClient, invalidateAnalyticsQueries, scopedQueryKey } from "../../shared/api/queries";

describe("Обновление производных данных после записи", () => {
  it("сбрасывает все периоды своего пользователя и сохраняет чужие кэши", async () => {
    const client = createAppQueryClient();
    const scope = { userId: "manager", scopeRevision: 3 };
    const resources = ["analytics-dashboard", "analytics-consumption", "analytics-anomalies",
      "analytics-recommendations", "analytics-top-recommendation", "leaderboard", "benefit"];
    const affected = resources.flatMap(resource => ["2026-10", "2026-11"].map(month =>
      scopedQueryKey(scope, resource, { month })));
    const protectedKeys = [scopedQueryKey({ userId: "other", scopeRevision: 3 }, "analytics-dashboard"),
      scopedQueryKey({ ...scope, scopeRevision: 2 }, "analytics-dashboard"),
      scopedQueryKey(scope, "resource-types"), ["auth", "me"]];
    for (const key of [...affected, ...protectedKeys]) client.setQueryData(key, { value: 1 });
    await invalidateAnalyticsQueries(client, scope);
    for (const key of affected) expect(client.getQueryState(key)?.isInvalidated).toBe(true);
    for (const key of protectedKeys) expect(client.getQueryState(key)?.isInvalidated).toBe(false);
    client.clear();
  });
});
