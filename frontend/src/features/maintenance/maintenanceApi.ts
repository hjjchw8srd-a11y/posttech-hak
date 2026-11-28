import type { ApiClient } from "../../shared/api/client";
import type { components, paths } from "../../shared/api/schema";
import type { RoleCode } from "../../shared/lib/roles";
import { fetchAllPages, MAX_API_LIMIT } from "../branches/branchesApi";

export type MaintenanceTypeSchema = components["schemas"]["MaintenanceType"];
export type MaintenanceTypeListSchema = components["schemas"]["MaintenanceTypeList"];
export type ContractorSchema = components["schemas"]["Contractor"];
export type ContractorListSchema = components["schemas"]["ContractorList"];
export type TaskSchema = components["schemas"]["Task"];
export type TaskCreateSchema = components["schemas"]["TaskCreate"];
export type TaskPatchSchema = components["schemas"]["TaskPatch"];
export type TaskListSchema = components["schemas"]["TaskList"];
export type MaintenanceLogSchema = components["schemas"]["MaintenanceLog"];
export type MaintenanceLogListSchema = components["schemas"]["MaintenanceLogList"];
export type CompleteTaskSchema = components["schemas"]["CompleteTask"];
export type CustomValuesSchema = components["schemas"]["CustomValues"];
export type CustomValueSchema = components["schemas"]["CustomValue"];
export type UserSchema = components["schemas"]["User"];
export type UserListSchema = components["schemas"]["UserList"];
export type ListTaskQuery = paths["/tasks"]["get"]["parameters"]["query"];

export const TASK_STATUS_LABELS: Readonly<Record<TaskSchema["status"], string>> = {
  planned: "Запланирована",
  in_progress: "В работе",
  completed: "Выполнена",
  cancelled: "Отменена",
};

export function canWriteTasks(role: RoleCode): boolean {
  return (
    role === "maintenance" ||
    role === "manager" ||
    role === "regional_manager" ||
    role === "admin"
  );
}

export function canWriteTaskCustomValues(role: RoleCode): boolean {
  return role !== "employee";
}

export function canCompleteTask(
  role: RoleCode,
  task: TaskSchema,
  currentUserId: string,
): boolean {
  if (task.status === "completed" || task.status === "cancelled") {
    return false;
  }
  if (role === "employee") {
    return task.assigned_user_id === currentUserId;
  }
  return true;
}

export function fetchMaintenanceTypes(
  client: ApiClient,
  signal?: AbortSignal,
): Promise<MaintenanceTypeListSchema> {
  return fetchAllPages<MaintenanceTypeSchema>(
    (offset, limit, innerSignal) =>
      client.request<MaintenanceTypeListSchema>({
        method: "GET",
        path: "/catalogs/maintenance-types",
        query: { limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function fetchContractors(
  client: ApiClient,
  signal?: AbortSignal,
): Promise<ContractorListSchema> {
  return fetchAllPages<ContractorSchema>(
    (offset, limit, innerSignal) =>
      client.request<ContractorListSchema>({
        method: "GET",
        path: "/catalogs/contractors",
        query: { limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function fetchTasks(
  client: ApiClient,
  query: ListTaskQuery = {},
  signal?: AbortSignal,
): Promise<TaskListSchema> {
  return client.request<TaskListSchema>({
    method: "GET",
    path: "/tasks",
    query: {
      ...query,
      limit: Math.min(query.limit ?? 50, MAX_API_LIMIT),
      offset: query.offset ?? 0,
    },
    signal,
  });
}

export function createTask(
  client: ApiClient,
  payload: TaskCreateSchema,
  idempotencyKey: string,
): Promise<TaskSchema> {
  return client.request<TaskSchema>({
    method: "POST",
    path: "/tasks",
    body: payload,
    idempotencyKey,
  });
}

export function updateTask(
  client: ApiClient,
  id: string,
  etag: string | number,
  payload: TaskPatchSchema,
): Promise<TaskSchema> {
  return client.request<TaskSchema>({
    method: "PATCH",
    path: `/tasks/${id}`,
    body: payload,
    ifMatch: etag,
  });
}

export function completeTask(
  client: ApiClient,
  id: string,
  etag: string | number,
  payload: CompleteTaskSchema,
  idempotencyKey: string,
): Promise<TaskSchema> {
  return client.request<TaskSchema>({
    method: "POST",
    path: `/tasks/${id}/complete`,
    body: payload,
    ifMatch: etag,
    idempotencyKey,
  });
}

export function fetchTaskLogs(
  client: ApiClient,
  taskId: string,
  signal?: AbortSignal,
): Promise<MaintenanceLogListSchema> {
  return fetchAllPages<MaintenanceLogSchema>(
    (offset, limit, innerSignal) =>
      client.request<MaintenanceLogListSchema>({
        method: "GET",
        path: `/tasks/${taskId}/logs`,
        query: { limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function fetchTaskCustomValues(
  client: ApiClient,
  taskId: string,
  signal?: AbortSignal,
): Promise<CustomValuesSchema> {
  return client.request<CustomValuesSchema>({
    method: "GET",
    path: `/tasks/${taskId}/custom-values`,
    signal,
  });
}

export function saveTaskCustomValues(
  client: ApiClient,
  taskId: string,
  etag: string | number,
  values: CustomValueSchema[],
): Promise<TaskSchema> {
  return client.request<TaskSchema>({
    method: "PUT",
    path: `/tasks/${taskId}/custom-values`,
    body: { values },
    ifMatch: etag,
  });
}

export async function fetchAssignableUsers(
  client: ApiClient,
  roleCode: RoleCode,
  signal?: AbortSignal,
): Promise<UserSchema[]> {
  if (roleCode !== "admin") {
    return [];
  }
  const result = await fetchAllPages<UserSchema>(
    (offset, limit, innerSignal) =>
      client.request<UserListSchema>({
        method: "GET",
        path: "/users",
        query: { limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
  return result.items;
}

export const MAINTENANCE_CALENDAR_TIMEZONE = "UTC" as const;

export function parseIsoMonth(monthIso: string): { year: number; month: number } {
  const match = /^(\d{4})-(\d{2})$/.exec(monthIso.trim());
  if (!match) {
    throw new Error(`Некорректный формат месяца: "${monthIso}". Ожидается ГГГГ-ММ.`);
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  if (
    !Number.isInteger(year) ||
    year < 1970 ||
    year > 9999 ||
    !Number.isInteger(month) ||
    month < 1 ||
    month > 12
  ) {
    throw new Error(`Некорректный месяц календаря: "${monthIso}".`);
  }
  return { year, month };
}

function parseIsoCalendarDate(dateIso: string): { year: number; month: number; day: number } {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateIso.trim());
  if (!match) {
    throw new Error(`Некорректный формат даты: "${dateIso}". Ожидается ГГГГ-ММ-ДД.`);
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const check = new Date(Date.UTC(year, month - 1, day));
  if (
    check.getUTCFullYear() !== year ||
    check.getUTCMonth() + 1 !== month ||
    check.getUTCDate() !== day
  ) {
    throw new Error(`Несуществующая дата: "${dateIso}".`);
  }
  return { year, month, day };
}

export function getDayStartIso(dateIso: string): string {
  const { year, month, day } = parseIsoCalendarDate(dateIso);
  return `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}T00:00:00Z`;
}

export function getDayExclusiveEndIso(dateIso: string): string {
  const { year, month, day } = parseIsoCalendarDate(dateIso);
  const nextDay = new Date(Date.UTC(year, month - 1, day + 1));
  return `${String(nextDay.getUTCFullYear()).padStart(4, "0")}-${String(nextDay.getUTCMonth() + 1).padStart(2, "0")}-${String(nextDay.getUTCDate()).padStart(2, "0")}T00:00:00Z`;
}

export function getMonthIsoRange(monthIso: string): {
  from: string;
  to: string;
  timeZone: typeof MAINTENANCE_CALENDAR_TIMEZONE;
} {
  const { year, month } = parseIsoMonth(monthIso);
  const nextMonthDate = new Date(Date.UTC(year, month, 1));
  return {
    from: `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-01T00:00:00Z`,
    to: `${String(nextMonthDate.getUTCFullYear()).padStart(4, "0")}-${String(nextMonthDate.getUTCMonth() + 1).padStart(2, "0")}-01T00:00:00Z`,
    timeZone: MAINTENANCE_CALENDAR_TIMEZONE,
  };
}

export function shiftMonth(monthIso: string, delta: number): string {
  const { year, month } = parseIsoMonth(monthIso);
  const dt = new Date(Date.UTC(year, month - 1 + delta, 1));
  return `${String(dt.getUTCFullYear()).padStart(4, "0")}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}`;
}
