import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { useSearchParams } from "react-router";

import { useAuth } from "../auth/authContext";
import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { SearchableSelect } from "../../shared/ui/SearchableSelect";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { fetchAllBranches } from "../branches/branchesApi";
import "../branches/feature-layout.css";
import { MetersReadingsTab } from "./MetersReadingsTab";
import { ReadingsImportTab } from "./ReadingsImportTab";
import { fetchMeters, fetchResourceTypes } from "./resourcesApi";
import { TariffsVisitorsTab } from "./TariffsVisitorsTab";

type ResourcesTabKey = "readings" | "import" | "tariffs" | "visitors";

export function ResourcesPage() {
  const client = useApiClient();
  const { user } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const branchIdFilter = searchParams.get("branch_id") ?? "";
  const requestedTab = searchParams.get("tab");
  const activeTab: ResourcesTabKey = requestedTab === "tariffs" || requestedTab === "visitors"
    || (requestedTab === "import" && user?.role_code === "employee") ? requestedTab : "readings";
  const setActiveTab = (tab: ResourcesTabKey) => {
    setSearchParams(current => {
      const next = new URLSearchParams(current);
      next.set("tab", tab);
      return next;
    });
  };
  const monthParam = searchParams.get("month") ?? "";

  const scope = useMemo(
    () => ({
      userId: user?.id ?? "anonymous",
      scopeRevision: user?.version ?? 0,
    }),
    [user?.id, user?.version],
  );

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
    queryKey: scopedQueryKey(scope, "meters", { branch_id: branchIdFilter || "all" }),
    queryFn: ({ signal }) =>
      fetchMeters(client, { branch_id: branchIdFilter || undefined }, signal),
    enabled: Boolean(user),
  });

  const branches = useMemo(() => branchesQuery.data?.items ?? [], [branchesQuery.data?.items]);
  const branchesById = useMemo(() => new Map(branches.map((b) => [b.id, b])), [branches]);
  const resourceTypes = useMemo(
    () => resourceTypesQuery.data?.items.filter(item => item.code !== "work_services") ?? [],
    [resourceTypesQuery.data?.items],
  );
  const resourceTypesById = useMemo(
    () => new Map(resourceTypes.map((r) => [r.id, r])),
    [resourceTypes],
  );
  const meters = useMemo(() => metersQuery.data?.items ?? [], [metersQuery.data?.items]);
  const metersById = useMemo(() => new Map(meters.map((m) => [m.id, m])), [meters]);

  if (!user) {
    return null;
  }

  return (
    <div>
      <div className="feature-header">
        <div>
          <h1 className="page-title">Ресурсы и показания</h1>
          <p className="page-subtitle">
            Приборы учёта, ввод и импорт показаний, тарифы и посещаемость в вашей области доступа.
          </p>
        </div>

        <div className="field-group" style={{ minWidth: 260 }}>
          <label htmlFor="resources-branch-filter" className="field-label">
            Отделение
          </label>
          <SearchableSelect id="resources-branch-filter" value={branchIdFilter}
 options={[{ value: "", label: "Все доступные отделения" }, ...branches.map(branch => ({ value: branch.id, label: `${branch.postal_code} · ${branch.address}` }))]}
 onChange={value => { const next = new URLSearchParams(searchParams); if (value) next.set("branch_id", value); else next.delete("branch_id"); setSearchParams(next); }} />
        </div>
      </div>

      <div className="tab-row" role="tablist" aria-label="Разделы учёта ресурсов">
        {(
          [
            ["readings", "Показания и приборы"],
            ["import", "Импорт показаний"],
            ["tariffs", "Тарифы"],
            ["visitors", "Посещаемость"],
          ] as const
        )
          .filter(([tabKey]) => tabKey !== "import" || user.role_code === "employee")
          .map(([tabKey, label]) => (
            <button
              key={tabKey}
              type="button"
              role="tab"
              aria-selected={activeTab === tabKey}
              className={activeTab === tabKey ? "tab-button tab-button-active" : "tab-button"}
              onClick={() => {
                setActiveTab(tabKey);
              }}
            >
              {label}
            </button>
          ))}
      </div>

      {branchesQuery.isPending || resourceTypesQuery.isPending || metersQuery.isPending ? (
        <LoadingState title="Загрузка раздела ресурсов" description="Получаем приборы и справочники…" />
      ) : branchesQuery.isError ? (
        <ErrorState
          error={branchesQuery.error}
          title="Не удалось загрузить отделения"
          onRetry={() => {
            void branchesQuery.refetch();
          }}
        />
      ) : metersQuery.isError ? (
        <ErrorState
          error={metersQuery.error}
          title="Не удалось загрузить приборы учёта"
          onRetry={() => {
            void metersQuery.refetch();
          }}
        />
      ) : (
        <>
          {activeTab === "readings" ? (
            <MetersReadingsTab
              key={branchIdFilter}
              scope={scope}
              roleCode={user.role_code}
              branchIdFilter={branchIdFilter}
              branches={branches}
              branchesById={branchesById}
              meters={meters}
              metersById={metersById}
              resourceTypes={resourceTypes}
              resourceTypesById={resourceTypesById}
            />
          ) : null}

          {activeTab === "import" && user.role_code === "employee" ? (
            <ReadingsImportTab
              scope={scope}
              metersById={metersById}
              resourceTypesById={resourceTypesById}
            />
          ) : null}

          {activeTab === "tariffs" || activeTab === "visitors" ? (
            <TariffsVisitorsTab
              mode={activeTab}
              scope={scope}
              roleCode={user.role_code}
              branchIdFilter={branchIdFilter}
              initialVisitorMonth={/^\d{4}-(0[1-9]|1[0-2])$/.test(monthParam) ? monthParam : undefined}
              branches={branches}
              branchesById={branchesById}
              resourceTypes={resourceTypes}
              resourceTypesById={resourceTypesById}
            />
          ) : null}
        </>
      )}
    </div>
  );
}
