import type { RouteObject } from "react-router";

import { RequireSection } from "../auth/RequireAuth";
import { AdminPage } from "./AdminPage";

export const adminRouteObjects: RouteObject[] = [
  {
    path: "admin",
    element: (
      <RequireSection section="admin">
        <AdminPage />
      </RequireSection>
    ),
  },
];
