import type { RouteObject } from "react-router";

import { LeaderboardPage } from "./LeaderboardPage";

export const leaderboardRouteObjects: RouteObject[] = [
  {
    path: "/rating",
    element: <LeaderboardPage />,
  },
];
