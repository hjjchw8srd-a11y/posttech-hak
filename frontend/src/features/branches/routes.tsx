import type { RouteObject } from "react-router";

import { BranchDetailPage } from "./BranchDetailPage";
import { BranchesRegistryPage } from "./BranchesRegistryPage";

export const branchesRouteObjects: RouteObject[] = [
  {
    path: "branches",
    element: <BranchesRegistryPage />,
  },
  {
    path: "branches/:branchId",
    element: <BranchDetailPage />,
  },
];
