import type { components } from "../api/schema";

export type RoleCode = components["schemas"]["User"]["role_code"];
export type UserSchema = components["schemas"]["User"];

export type AppSectionKey =
  | "overview"
  | "branches"
  | "readings"
  | "maintenance"
  | "analytics"
  | "rating"
  | "reports"
  | "admin";

export interface NavItemConfig {
  key: AppSectionKey;
  path: string;
  label: string;
  description: string;
}

export const ROLE_LABELS: Readonly<Record<RoleCode, string>> = {
  employee: "Сотрудник отделения",
  manager: "Руководитель сети",
  maintenance: "Служба эксплуатации",
  regional_manager: "Региональный менеджер",
  admin: "Администратор",
};

const STANDARD_USER_SECTIONS: ReadonlySet<AppSectionKey> = new Set([
  "overview",
  "branches",
  "readings",
  "maintenance",
  "analytics",
  "rating",
  "reports",
]);

const ADMIN_SECTIONS: ReadonlySet<AppSectionKey> = new Set([
  ...STANDARD_USER_SECTIONS,
  "admin",
]);

export const ROLE_SECTION_ACCESS: Readonly<Record<RoleCode, ReadonlySet<AppSectionKey>>> = {
  employee: STANDARD_USER_SECTIONS,
  manager: STANDARD_USER_SECTIONS,
  maintenance: STANDARD_USER_SECTIONS,
  regional_manager: STANDARD_USER_SECTIONS,
  admin: ADMIN_SECTIONS,
};

export const NAV_ITEMS: readonly NavItemConfig[] = [
  {
    key: "overview",
    path: "/",
    label: "Обзор",
    description: "Сводка по показателям сети и приоритетным отклонениям в доступной области.",
  },
  {
    key: "branches",
    path: "/branches",
    label: "Отделения",
    description: "Реестр отделений, паспорта, приборы учёта и параметры объектов.",
  },
  {
    key: "readings",
    path: "/readings",
    label: "Ресурсы и показания",
    description: "Приборы, ввод и импорт показаний, история тарифов.",
  },
  {
    key: "maintenance",
    path: "/maintenance",
    label: "Эксплуатация",
    description: "Календарь планового обслуживания, регламентные работы и журнал.",
  },
  {
    key: "analytics",
    path: "/analytics",
    label: "Аналитика",
    description: "Динамика потребления, аномалии и рекомендации по отделениям.",
  },
  {
    key: "rating",
    path: "/rating",
    label: "Рейтинг",
    description: "Сравнение эффективности отделений, городов и регионов.",
  },
  {
    key: "reports",
    path: "/reports",
    label: "Отчёты",
    description: "Формирование выгрузок за выбранный период в формате CSV/XLSX.",
  },
  {
    key: "admin",
    path: "/admin",
    label: "Управление",
    description: "Справочники, конструктор пользовательских полей, роли и аудит.",
  },
];

export function getRoleLabel(roleCode: RoleCode): string {
  return ROLE_LABELS[roleCode];
}

export function canAccessSection(roleCode: RoleCode, section: AppSectionKey): boolean {
  return ROLE_SECTION_ACCESS[roleCode].has(section);
}

export function getAccessibleNavItems(roleCode: RoleCode): readonly NavItemConfig[] {
  return NAV_ITEMS.filter((item) => canAccessSection(roleCode, item.key));
}

export function formatUserScopeSummary(user: UserSchema): string {
  if (user.role_code === "manager" || user.role_code === "admin") {
    return "Вся доступная сеть";
  }
  if (user.role_code === "regional_manager" || user.role_code === "maintenance") {
    return `Регионов в области доступа: ${user.region_ids.length}`;
  }
  return `Отделений в области доступа: ${user.branch_ids.length}`;
}
