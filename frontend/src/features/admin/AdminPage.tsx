import { useAuth } from "../auth/authContext";
import { UsersTab } from "./UsersTab";
import "../branches/feature-layout.css";

export function AdminPage() {
  const { user } = useAuth();

  if (user?.role_code !== "network_owner") {
    return null;
  }

  return (
    <div>
      <h1 className="page-title">Управление сетью</h1>
      <UsersTab scope={{ userId: user.id, scopeRevision: user.version }} />
    </div>
  );
}
