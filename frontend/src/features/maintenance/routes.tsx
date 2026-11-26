import type { RouteObject } from "react-router";

import { MaintenancePage } from "./MaintenancePage";

export const maintenanceRouteObjects: RouteObject[] = [
  {
    path: "maintenance",
    element: <MaintenancePage />,
  },
];
