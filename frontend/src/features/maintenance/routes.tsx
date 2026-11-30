import type { RouteObject } from "react-router";

import { MaintenanceEntry } from "./MaintenanceEntry";

export const maintenanceRouteObjects: RouteObject[] = [
  {
    path: "maintenance",
    element: <MaintenanceEntry />,
  },
];
