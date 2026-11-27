import type { ReactNode } from "react";
import { createBrowserRouter, createMemoryRouter, type RouteObject } from "react-router";

import { adminRouteObjects } from "../features/admin/routes";
import { analyticsRouteObjects, overviewRouteObjects } from "../features/analytics/routes";
import { DemoLoginPage } from "../features/auth/DemoLoginPage";
import { RequireAuth, RequireSection } from "../features/auth/RequireAuth";
import { branchesRouteObjects } from "../features/branches/routes";
import { leaderboardRouteObjects } from "../features/leaderboard/routes";
import { maintenanceRouteObjects } from "../features/maintenance/routes";
import { MlBranchPage } from "../features/mlDemo/MlBranchPage";
import { MlBranchesPage } from "../features/mlDemo/MlBranchesPage";
import { MlLeaderboardPage } from "../features/mlDemo/MlLeaderboardPage";
import {
  PrimaryAdmin, PrimaryMaintenance, PrimaryOverview, PrimaryReports,
} from "../features/mlDemo/PrimaryPages";
import { legacyFixtureEnabled } from "../features/mlDemo/mode";
import { reportsRouteObjects } from "../features/reports/routes";
import { resourcesRouteObjects } from "../features/resources/routes";
import type { AppSectionKey } from "../shared/lib/roles";
import { ModulePlaceholderPage } from "../shared/ui/ModulePlaceholderPage";
import { NotFoundState } from "../shared/ui/StateViews";
import { AppShell } from "./shell";

export type AppPageSlots = Partial<Record<AppSectionKey | "branchDetail", ReactNode>>;

export interface CreateAppRouterOptions {
  pages?: AppPageSlots;
  memoryInitialEntries?: string[];
  useFeatureRoutes?: boolean;
}

const LEGACY_TEST_ROUTES: RouteObject[] = [
  ...overviewRouteObjects,
  ...branchesRouteObjects,
  ...resourcesRouteObjects,
  ...maintenanceRouteObjects,
  ...analyticsRouteObjects,
  ...leaderboardRouteObjects,
  ...reportsRouteObjects,
  ...adminRouteObjects,
];

const PRIMARY_ROUTES: RouteObject[] = [
  { index: true, element: <PrimaryOverview /> },
  { path: "branches", element: <MlBranchesPage /> },
  { path: "branches/:branchId", element: <MlBranchPage /> },
  { path: "readings", element: <MlBranchesPage readings /> },
  { path: "maintenance", element: <PrimaryMaintenance /> },
  { path: "analytics", element: <PrimaryOverview analytics /> },
  { path: "rating", element: <MlLeaderboardPage /> },
  { path: "reports", element: <PrimaryReports /> },
  { path: "admin", element: <RequireSection section="admin"><PrimaryAdmin /></RequireSection> },
];

function buildPlaceholderChildren(pages: AppPageSlots): RouteObject[] {
  return [
    {
      index: true,
      element: pages.overview ?? <ModulePlaceholderPage sectionKey="overview" />,
    },
    {
      path: "branches",
      element: pages.branches ?? <ModulePlaceholderPage sectionKey="branches" />,
    },
    {
      path: "branches/:branchId",
      element: pages.branchDetail ?? <ModulePlaceholderPage sectionKey="branches" />,
    },
    {
      path: "readings",
      element: pages.readings ?? <ModulePlaceholderPage sectionKey="readings" />,
    },
    {
      path: "maintenance",
      element: pages.maintenance ?? <ModulePlaceholderPage sectionKey="maintenance" />,
    },
    {
      path: "analytics",
      element: pages.analytics ?? <ModulePlaceholderPage sectionKey="analytics" />,
    },
    {
      path: "rating",
      element: pages.rating ?? <ModulePlaceholderPage sectionKey="rating" />,
    },
    {
      path: "reports",
      element: pages.reports ?? <ModulePlaceholderPage sectionKey="reports" />,
    },
    {
      path: "admin",
      element: (
        <RequireSection section="admin">
          {pages.admin ?? <ModulePlaceholderPage sectionKey="admin" />}
        </RequireSection>
      ),
    },
  ];
}

export function createAppRoutes(
  pages: AppPageSlots = {},
  useFeatureRoutes = false,
): RouteObject[] {
  const sectionChildren = useFeatureRoutes
    ? (legacyFixtureEnabled ? LEGACY_TEST_ROUTES : PRIMARY_ROUTES)
    : buildPlaceholderChildren(pages);

  return [
    {
      path: "/login",
      element: <DemoLoginPage />,
    },
    {
      element: <RequireAuth />,
      children: [
        {
          element: <AppShell />,
          children: [
            ...sectionChildren,
            {
              path: "*",
              element: <NotFoundState />,
            },
          ],
        },
      ],
    },
  ];
}

export function createAppRouter(options: CreateAppRouterOptions = {}) {
  const useFeatureRoutes = options.useFeatureRoutes ?? !options.memoryInitialEntries;
  const routes = createAppRoutes(options.pages, useFeatureRoutes);
  if (options.memoryInitialEntries) {
    return createMemoryRouter(routes, {
      initialEntries: options.memoryInitialEntries,
    });
  }
  return createBrowserRouter(routes);
}
