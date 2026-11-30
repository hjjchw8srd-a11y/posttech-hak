import type { components } from "../../shared/api/schema";
import type { ApiClient } from "../../shared/api/client";

export type ServiceRequest = components["schemas"]["ServiceRequestDTO"];
export type RequestList = components["schemas"]["ServiceRequestListDTO"];
export type RequestCreate = components["schemas"]["RequestCreateDTO"];
export type RequestCommand = Omit<components["schemas"]["RequestCommandDTO"], "note" | "custom_values"> & { note?: string; custom_values?: components["schemas"]["RequestCommandDTO"]["custom_values"] };
export type RequestAssignee = components["schemas"]["RequestAssigneeDTO"];
export const REQUEST_LABELS = { submitted: "На рассмотрении", clarification: "Нужно уточнение", accepted: "Принята", rejected: "Отклонена" };
export const WORK_LABELS = { assigned: "Назначена", in_progress: "В работе", waiting: "Ожидание", review: "На проверке", completed: "Завершена" };
export const PRIORITY_LABELS = { normal: "Обычная", urgent: "Срочная", emergency: "Аварийная" };

export function requestList(client: ApiClient, query: { branch_id?: string; equipment_id?: string; q?: string; work_only?: boolean; unread_only?: boolean; view?: string; month?: string; limit?: number; offset?: number }, signal?: AbortSignal) {
  return client.request<RequestList>({ method: "GET", path: "/service-requests", query, signal });
}

export function requestDetail(client: ApiClient, id: string, signal?: AbortSignal) {
  return client.request<ServiceRequest>({ method: "GET", path: `/service-requests/${id}`, signal });
}

export function requestAction(client: ApiClient, item: ServiceRequest, body: RequestCommand, key: string) {
  return client.request<ServiceRequest>({ method: "POST", path: `/service-requests/${item.id}/actions`, body,
    ifMatch: item.version, idempotencyKey: key, allowExplicitRetryWithSameKey: true });
}

export function requestPhoto(client: ApiClient, item: ServiceRequest, file: File, stage: "before" | "after", key: string) {
  const body = new FormData();
  body.append("file", file);
  return client.request<ServiceRequest>({ method: "POST", path: `/service-requests/${item.id}/photos`,
    query: { stage }, body, ifMatch: item.version, idempotencyKey: key, allowExplicitRetryWithSameKey: true });
}

export function formatWorkDate(value?: string | null) {
  return value ? new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : "Срок не назначен";
}
