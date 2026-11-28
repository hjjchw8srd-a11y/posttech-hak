import type { RouteObject } from "react-router";

import { ResourcesPage } from "./ResourcesPage";

export const resourcesRouteObjects: RouteObject[] = [
  {
    path: "readings",
    element: <ResourcesPage />,
  },
];
