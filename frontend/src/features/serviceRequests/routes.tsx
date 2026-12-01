import type { RouteObject } from "react-router";
import { WorkEntry } from "./WorkEntry";
import { RequireSection } from "../auth/RequireAuth";
import { ServiceRequestsPage } from "./ServiceRequestsPage";
import { RequestDetailPage } from "./RequestDetailPage";
import { RequestCreatePage } from "./RequestCreatePage";

export const serviceRequestRoutes: RouteObject[] = [
  { path: "requests", element: <RequireSection section="requests"><ServiceRequestsPage key="requests" /></RequireSection> },
  { path: "requests/new", element: <RequireSection section="requests"><RequestCreatePage /></RequireSection> },
  { path: "requests/:id", element: <RequireSection section="requests"><RequestDetailPage /></RequireSection> },
  { path: "work-orders", element: <RequireSection section="requests"><WorkEntry /></RequireSection> },
  { path: "work-orders/:id", element: <RequireSection section="requests"><WorkEntry detail /></RequireSection> },
  { path: "maintenance/work/:id", element: <RequireSection section="requests"><WorkEntry detail ownerPath /></RequireSection> },
];
