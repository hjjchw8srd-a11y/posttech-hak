import type { RouteObject } from "react-router";

import { ReportsPage } from "./ReportsPage";

export const reportsRouteObjects: RouteObject[] = [
  {
    path: "/reports",
    element: <ReportsPage />,
  },
];
