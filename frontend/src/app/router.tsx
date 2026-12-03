import { lazy, Suspense, type ReactNode } from "react";
import { createBrowserRouter, createMemoryRouter, type RouteObject } from "react-router";

import { adminRouteObjects } from "../features/admin/routes";
import { analyticsRouteObjects, overviewRouteObjects } from "../features/analytics/routes";
import { LoginPage } from "../features/auth/LoginPage";
import { PasswordForm } from "../features/auth/PasswordForm";
import { RequireAuth, RequireSection } from "../features/auth/RequireAuth";
import { branchesRouteObjects } from "../features/branches/routes";
import { leaderboardRouteObjects } from "../features/leaderboard/routes";
import { maintenanceRouteObjects } from "../features/maintenance/routes";
import { serviceRequestRoutes } from "../features/serviceRequests/routes";
import { reportsRouteObjects } from "../features/reports/routes";
import { resourcesRouteObjects } from "../features/resources/routes";
import type { AppSectionKey } from "../shared/lib/roles";
import { ModulePlaceholderPage } from "../shared/ui/ModulePlaceholderPage";
import { LoadingState, NotFoundState } from "../shared/ui/StateViews";
import { AppShell } from "./shell";

const EngineeringPage = lazy(async () => ({
  default: (await import("../features/engineering/EngineeringPage")).EngineeringPage,
}));
const ZontMonitoringPage = lazy(async () => ({
  default: (await import("../features/engineering/ZontMonitoringPage")).ZontMonitoringPage,
}));

export type AppPageSlots = Partial<Record<AppSectionKey | "branchDetail", ReactNode>>;

export interface CreateAppRouterOptions {
  pages?: AppPageSlots;
  memoryInitialEntries?: string[];
  useFeatureRoutes?: boolean;
}

const FEATURE_CHILD_ROUTES: RouteObject[] = [
  ...overviewRouteObjects,
  ...branchesRouteObjects,
  ...resourcesRouteObjects,
  ...maintenanceRouteObjects,
  ...serviceRequestRoutes,
  { path: "monitoring", element: <RequireSection section="monitoring">
    <Suspense fallback={<LoadingState title="Открываем мониторинг оборудования" />}>
      <ZontMonitoringPage />
    </Suspense>
  </RequireSection> },
  ...["engineering", "engineering/:branchId"].map(path => ({
    path, element: <RequireSection section="engineering">
      <Suspense fallback={<LoadingState title="Открываем техническое состояние" />}>
        <EngineeringPage />
      </Suspense>
    </RequireSection>,
  })),
  ...analyticsRouteObjects,
  ...leaderboardRouteObjects,
  ...reportsRouteObjects,
  ...adminRouteObjects,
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
      path: "receipts",
      element: <RequireSection section="receipts">
        {pages.receipts ?? <ModulePlaceholderPage sectionKey="receipts" />}
      </RequireSection>,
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
      path: "engineering",
      element: <RequireSection section="engineering">
        {pages.engineering ?? <ModulePlaceholderPage sectionKey="engineering" />}
      </RequireSection>,
    },
    {
      path: "monitoring",
      element: <RequireSection section="monitoring">
        {pages.monitoring ?? <ModulePlaceholderPage sectionKey="monitoring" />}
      </RequireSection>,
    },
    {
      path: "rating",
      element: (
        <RequireSection section="rating">
          {pages.rating ?? <ModulePlaceholderPage sectionKey="rating" />}
        </RequireSection>
      ),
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
    ? FEATURE_CHILD_ROUTES
    : buildPlaceholderChildren(pages);

  return [
    {
      path: "/login",
      element: <LoginPage />,
    },
    {
      element: <RequireAuth />,
      children: [
        {
          element: <AppShell />,
          children: [
            ...sectionChildren,
            {
              path: "/password",
              element: <><h1 className="page-title">Смена пароля</h1><PasswordForm /></>,
            },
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
