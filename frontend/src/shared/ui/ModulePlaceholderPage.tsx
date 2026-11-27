import { useParams } from "react-router";

import { useAuth } from "../../features/auth/authContext";
import { formatUserScopeSummary, getRoleLabel, NAV_ITEMS, type AppSectionKey } from "../lib/roles";
import { EmptyState } from "./StateViews";
import { StatusBadge } from "./StatusBadge";

interface ModulePlaceholderPageProps {
  sectionKey: AppSectionKey;
}

export function ModulePlaceholderPage({ sectionKey }: ModulePlaceholderPageProps) {
  const { user } = useAuth();
  const { branchId } = useParams<{ branchId?: string }>();
  const config = NAV_ITEMS.find((item) => item.key === sectionKey) ?? NAV_ITEMS[0];
  const heading =
    sectionKey === "branches" && branchId
      ? `Карточка отделения ${branchId}`
      : (config?.label ?? "Рабочий раздел");

  return (
    <div>
      <h1 className="page-title">{heading}</h1>
      <p className="page-subtitle">{config?.description ?? ""}</p>

      {user ? (
        <section className="surface-card" aria-labelledby="active-scope-heading">
          <h2 id="active-scope-heading" className="card-title">
            Контекст доступа
          </h2>
          <div className="demo-user-meta">
            <StatusBadge tone="info">{getRoleLabel(user.role_code)}</StatusBadge>
            <span>{formatUserScopeSummary(user)}</span>
            <span>Ревизия области: {user.version}</span>
          </div>
        </section>
      ) : null}

      <EmptyState
        title={`Модуль «${config?.label ?? "Раздел"}» будет подключён на следующем этапе`}
        description="Оболочка, маршрутизация и контроль области доступа уже активны. Функциональные таблицы и графики появятся после подключения модулей этапа 3."
      />
    </div>
  );
}
