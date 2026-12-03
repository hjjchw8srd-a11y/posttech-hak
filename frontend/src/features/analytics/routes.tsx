import { lazy, Suspense } from "react";
import type { RouteObject } from "react-router";

import { LoadingState } from "../../shared/ui/StateViews";
import { RequireSection } from "../auth/RequireAuth";
import { NetworkMapOverview } from "../networkMap/NetworkMapOverview";
import { BenefitCalculator } from "./BenefitCalculator";

const AnalyticsPage = lazy(async () => ({ default: (await import("./AnalyticsPage")).AnalyticsPage }));
const ReceiptsPage = lazy(async () => ({ default: (await import("./ReceiptsPage")).ReceiptsPage }));

export const overviewRouteObjects: RouteObject[] = [
  {
    index: true,
    element: <NetworkMapOverview />,
  },
];

export const analyticsRouteObjects: RouteObject[] = [
  {
    path: "/analytics/benefit-demo",
    element: <RequireSection section="analytics"><BenefitCalculator /></RequireSection>,
  },
  {
    path: "/analytics",
    element: <RequireSection section="analytics">
      <Suspense fallback={<LoadingState title="Открываем аналитику" />}><AnalyticsPage /></Suspense>
    </RequireSection>,
  },
  {
    path: "/receipts",
    element: <RequireSection section="receipts">
      <Suspense fallback={<LoadingState title="Открываем квитанции" />}><ReceiptsPage /></Suspense>
    </RequireSection>,
  },
];
