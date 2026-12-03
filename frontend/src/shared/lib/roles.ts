import type { components } from "../api/schema";

export type RoleCode = components["schemas"]["User"]["role_code"];
export type UserSchema = components["schemas"]["User"];

export type AppSectionKey =
  | "overview"
  | "branches"
  | "readings"
  | "receipts"
  | "requests"
  | "maintenance"
  | "engineering"
  | "monitoring"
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
  engineer: "Инженер",
  network_owner: "Владелец сети ОПС",
};

const STANDARD_USER_SECTIONS: ReadonlySet<AppSectionKey> = new Set([
  "overview",
  "branches",
  "readings",
  "maintenance",
  "analytics",
  "reports",
]);

const ADMIN_SECTIONS: ReadonlySet<AppSectionKey> = new Set([
  ...STANDARD_USER_SECTIONS,
  "rating",
  "requests",
  "admin",
]);

export const ROLE_SECTION_ACCESS: Readonly<Record<RoleCode, ReadonlySet<AppSectionKey>>> = {
  employee: new Set<AppSectionKey>([...STANDARD_USER_SECTIONS, "receipts"]),
  engineer: new Set<AppSectionKey>(["overview", "branches", "requests", "maintenance", "engineering", "monitoring"]),
  network_owner: ADMIN_SECTIONS,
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
    key: "receipts",
    path: "/receipts",
    label: "Квитанции",
    description: "Ввод расхода и начислений по квитанциям отделения.",
  },
  {
    key: "requests",
    path: "/requests",
    label: "Заявки",
    description: "Неисправности, рассмотрение и назначение работ.",
  },
  {
    key: "maintenance",
    path: "/maintenance",
    label: "Эксплуатация",
    description: "Календарь планового обслуживания, регламентные работы и журнал.",
  },
  {
    key: "engineering",
    path: "/engineering",
    label: "Техническое состояние",
    description: "Диагностика, мониторинг оборудования и планы улучшений ОПС.",
  },
  {
    key: "monitoring",
    path: "/monitoring",
    label: "ZONT · оборудование",
    description: "Телеметрия ZONT, аномалии и связанные рабочие заявки.",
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
    description: "Учётные записи сотрудников и назначение отделений своей сети.",
  },
];

export function getRoleLabel(roleCode: RoleCode): string {
  return ROLE_LABELS[roleCode];
}

export function canAccessSection(roleCode: RoleCode, section: AppSectionKey): boolean {
  return ROLE_SECTION_ACCESS[roleCode].has(section);
}

export function getAccessibleNavItems(roleCode: RoleCode): readonly NavItemConfig[] {
  const items = NAV_ITEMS.filter((item) =>
    canAccessSection(roleCode, item.key) && (roleCode !== "network_owner" || item.key !== "maintenance"),
  );
  if (roleCode !== "engineer") return items;
  return items.map(item => item.key === "branches" ? { ...item, label: "Мои ОПС" }
    : item.key === "maintenance" ? { ...item, label: "Работы", path: "/work-orders" } : item);
}

export function formatUserScopeSummary(user: UserSchema): string {
  if (user.role_code === "network_owner") {
    return "Своя сеть ОПС";
  }
  return user.role_code === "engineer" ? "Назначенные отделения" : "Назначенное отделение";
}
