import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";

import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { currentMonth, previousMonth } from "../../shared/lib/format";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { useAuth } from "../auth/authContext";
import { fetchResourceTypes } from "../resources/resourcesApi";
import { isValidIsoMonth } from "./analyticsApi";
import { useDatasetMonths } from "./branchDataset";
import { ReceiptPanel } from "./ReceiptPanel";
import "./analytics-layout.css";

export function ReceiptsPage() {
  const { user } = useAuth();
  const client = useApiClient();
  const [params, setParams] = useSearchParams();
  const branchId = user?.primary_branch_id;
  const scope = { userId: user?.id ?? "anonymous", scopeRevision: user?.version ?? 0 };
  const resources = useQuery({
    queryKey: scopedQueryKey(scope, "resource-types", { all: true }),
    queryFn: ({ signal }) => fetchResourceTypes(client, signal),
    enabled: Boolean(branchId),
  });
  const month = params.get("month") ?? "";
  const latestMonth = currentMonth();
  const requestedMonth = isValidIsoMonth(month) && month <= latestMonth ? month : undefined;
  const calendar = useDatasetMonths(Boolean(branchId && !requestedMonth));
  const selectedMonth = requestedMonth ?? calendar.data?.filter(value => value <= latestMonth).at(-1) ?? previousMonth();

  return <div>
    <header className="feature-header">
      <h1 className="page-title">Квитанции</h1>
    </header>
    {!branchId ? <EmptyState title="Нет назначенного отделения" description="Проверьте назначение ОПС." />
      : resources.isError ? <ErrorState error={resources.error} onRetry={() => void resources.refetch()} />
      : resources.isPending || (!requestedMonth && calendar.isPending) ? <LoadingState title="Загрузка квитанций" />
      : <ReceiptPanel key={branchId} branchId={branchId} scope={scope} resources={resources.data.items}
        selectedMonth={selectedMonth} onMonthChange={value => {
          if (value !== requestedMonth) setParams({ month: value }, { replace: true });
        }} />}
  </div>;
}
