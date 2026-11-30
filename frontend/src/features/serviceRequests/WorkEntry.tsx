import { Navigate, useParams } from "react-router";
import { useAuth } from "../auth/authContext";
import { RequestDetailPage } from "./RequestDetailPage";
import { ServiceRequestsPage } from "./ServiceRequestsPage";

export function WorkEntry({ detail = false, ownerPath = false }: { detail?: boolean; ownerPath?: boolean }) {
  const { user } = useAuth();
  const { id } = useParams();
  const owner = user?.role_code === "network_owner";
  if (owner && !ownerPath) return <Navigate replace to={detail ? `/maintenance/work/${id}` : "/maintenance?view=list"} />;
  if (!owner && ownerPath) return <Navigate replace to={`/work-orders/${id}`} />;
  return detail ? <RequestDetailPage work /> : <ServiceRequestsPage key="work-orders" work />;
}

