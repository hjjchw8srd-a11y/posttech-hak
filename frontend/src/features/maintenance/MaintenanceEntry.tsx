import { Navigate } from "react-router";
import { useAuth } from "../auth/authContext";
import { MaintenancePage } from "./MaintenancePage";

export function MaintenanceEntry() {
  const { user } = useAuth();
  return user?.role_code === "engineer" ? <Navigate to="/work-orders" replace /> : <MaintenancePage />;
}
