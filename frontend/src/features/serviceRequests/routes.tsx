import type { RouteObject } from "react-router";
import { RequireSection } from "../auth/RequireAuth";
import { ServiceRequestsPage } from "./ServiceRequestsPage";
import { RequestDetailPage } from "./RequestDetailPage";
import { RequestCreatePage } from "./RequestCreatePage";

export const serviceRequestRoutes: RouteObject[] = [
  { path: "requests", element: <RequireSection section="requests"><ServiceRequestsPage key="requests" /></RequireSection> },
  { path: "requests/new", element: <RequireSection section="requests"><RequestCreatePage /></RequireSection> },
  { path: "requests/:id", element: <RequireSection section="requests"><RequestDetailPage /></RequireSection> },
  { path: "work-orders", element: <RequireSection section="maintenance"><RequireSection section="requests"><ServiceRequestsPage key="work-orders" work /></RequireSection></RequireSection> },
  { path: "work-orders/:id", element: <RequireSection section="maintenance"><RequireSection section="requests"><RequestDetailPage work /></RequireSection></RequireSection> },
];
