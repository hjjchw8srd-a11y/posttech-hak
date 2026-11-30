import type { RouteObject } from "react-router";

import { RequireSection } from "../auth/RequireAuth";
import { LeaderboardPage } from "./LeaderboardPage";

export const leaderboardRouteObjects: RouteObject[] = [
  {
    path: "/rating",
    element: <RequireSection section="rating"><LeaderboardPage /></RequireSection>,
  },
];
