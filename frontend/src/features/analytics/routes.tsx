import type { RouteObject } from "react-router";

import { AnalyticsPage } from "./AnalyticsPage";
import { OverviewPage } from "./OverviewPage";

export const overviewRouteObjects: RouteObject[] = [
  {
    index: true,
    element: <OverviewPage />,
  },
];

export const analyticsRouteObjects: RouteObject[] = [
  {
    path: "/analytics",
    element: <AnalyticsPage />,
  },
];
