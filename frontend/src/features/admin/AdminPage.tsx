import { useMemo, useState } from "react";

import { useAuth } from "../auth/authContext";
import { ForbiddenState } from "../../shared/ui/StateViews";
import { CatalogsTab } from "./CatalogsTab";
import { CustomFieldsTab } from "./CustomFieldsTab";
import { UsersTab } from "./UsersTab";
import "../branches/feature-layout.css";

type AdminTab = "catalogs" | "custom-fields" | "users";

export function AdminPage() {
  const { user } = useAuth();
  const [activeTab, setActiveTab] = useState<AdminTab>("catalogs");

  const scope = useMemo(
    () => ({
      userId: user?.id ?? "anonymous",
      scopeRevision: user?.version ?? 0,
    }),
    [user?.id, user?.version],
  );

  if (!user) {
    return null;
  }

  if (user.role_code !== "admin") {
    return (
      <ForbiddenState
        title="Недостаточно прав для раздела «Управление»"
        message="Справочники, конструктор полей и управление пользователями доступны только администратору."
      />
    );
  }

  return (
    <div>
      <h1 className="page-title">Управление</h1>
      <p className="page-subtitle">
        Настройка системных справочников, динамических пользовательских полей и областей доступа.
      </p>

      <div className="tab-row" role="tablist" aria-label="Подразделы администрирования">
        {(
          [
            ["catalogs", "Справочники"],
            ["custom-fields", "Конструктор полей"],
            ["users", "Пользователи и роли"],
          ] as const
        ).map(([tabKey, label]) => (
          <button
            key={tabKey}
            type="button"
            role="tab"
            aria-selected={activeTab === tabKey}
            className={activeTab === tabKey ? "tab-button tab-button-active" : "tab-button"}
            onClick={() => {
              setActiveTab(tabKey);
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {activeTab === "catalogs" ? <CatalogsTab scope={scope} /> : null}
      {activeTab === "custom-fields" ? <CustomFieldsTab scope={scope} /> : null}
      {activeTab === "users" ? <UsersTab scope={scope} /> : null}
    </div>
  );
}
