import type { ReactNode } from "react";
import { Navigate, Outlet, useLocation } from "react-router";

import { canAccessSection, type AppSectionKey } from "../../shared/lib/roles";
import { ForbiddenState, LoadingState } from "../../shared/ui/StateViews";
import { useAuth } from "./authContext";

export function RequireAuth() {
  const { status } = useAuth();
  const location = useLocation();

  if (status === "loading") {
    return (
      <div className="login-main">
        <LoadingState
          title="Проверка текущей сессии"
          description="Проверяем активную учётную запись…"
        />
      </div>
    );
  }

  if (status === "unauthenticated" || status === "password-change") {
    const requestedPath = `${location.pathname}${location.search}`;
    return <Navigate to="/login" replace state={{ from: requestedPath }} />;
  }

  return <Outlet />;
}

interface RequireSectionProps {
  section: AppSectionKey;
  children: ReactNode;
}

export function RequireSection({ section, children }: RequireSectionProps) {
  const { user } = useAuth();

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  if (!canAccessSection(user.role_code, section)) {
    return (
      <ForbiddenState
        title="Недостаточно прав для раздела"
        message="Этот раздел доступен владельцу сети ОПС."
      />
    );
  }

  return <>{children}</>;
}
