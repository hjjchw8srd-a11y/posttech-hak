import {
  API_BASE_PATH,
  ApiClientError,
  type ApiClient,
  type ErrorEnvelope,
} from "../../shared/api/client";
import type { components, paths } from "../../shared/api/schema";
import type { RoleCode } from "../../shared/lib/roles";

export type RegionSchema = components["schemas"]["Region"];
export type RegionListSchema = components["schemas"]["RegionList"];
export type SettlementSchema = components["schemas"]["Settlement"];
export type SettlementListSchema = components["schemas"]["SettlementList"];
export type BranchTypeSchema = components["schemas"]["BranchType"];
export type BranchTypeListSchema = components["schemas"]["BranchTypeList"];
export type EquipmentTypeSchema = components["schemas"]["EquipmentType"];
export type EquipmentTypeListSchema = components["schemas"]["EquipmentTypeList"];
export type BranchSchema = components["schemas"]["Branch"];
export type BranchCreateSchema = components["schemas"]["BranchCreate"];
export type BranchPatchSchema = components["schemas"]["BranchPatch"];
export type BranchListSchema = components["schemas"]["BranchList"];
export type EquipmentSchema = components["schemas"]["Equipment"];
export type EquipmentCreateSchema = components["schemas"]["EquipmentCreate"];
export type EquipmentPatchSchema = components["schemas"]["EquipmentPatch"];
export type EquipmentListSchema = components["schemas"]["EquipmentList"];
export type CustomFieldSchema = components["schemas"]["CustomField"];
export type CustomFieldListSchema = components["schemas"]["CustomFieldList"];
export type CustomValueSchema = components["schemas"]["CustomValue"];
export type CustomValuesSchema = components["schemas"]["CustomValues"];
export type MediaSchema = components["schemas"]["Media"];
export type HeatingKind = BranchSchema["heating_kind"];
export type CustomFieldEntityType = CustomFieldSchema["entity_type"];
export type ListBranchQuery = paths["/branches"]["get"]["parameters"]["query"];

export const HEATING_KIND_LABELS: Readonly<Record<HeatingKind, string>> = {
  central: "Центральное",
  gas: "Газовое",
  electric: "Электрическое",
  other: "Прочее",
};
export const PLACEMENT_LABELS = { embedded: "Встроенное помещение", detached: "Отдельное здание" } as const;

export function canWriteBranches(role: RoleCode): boolean {
  return role === "network_owner";
}

export function canDeleteBranch(role: RoleCode, userId: string, branch: BranchSchema): boolean {
  return role === "network_owner" && !branch.archived_at && !branch.dataset_code && branch.created_by_user_id === userId;
}

export function archiveBranch(client: ApiClient, id: string, etag: string | number): Promise<void> {
  return client.request<void>({ method: "DELETE", path: `/branches/${id}`, ifMatch: etag });
}

export function canWriteEquipment(role: RoleCode): boolean {
  return role === "network_owner";
}

export function canWriteCustomValues(role: RoleCode): boolean {
  return canWriteBranches(role);
}

export const MAX_API_LIMIT = 100;

export type BranchOptionSchema = components["schemas"]["BranchOptionDTO"];

export function fetchBranchOptions(client: ApiClient, signal?: AbortSignal) {
  return client.request<BranchOptionSchema[]>({ method: "GET", path: "/branches/options", signal });
}

export interface PaginatedResult<TItem> {
  items: TItem[];
  total: number;
  limit: number;
  offset: number;
  revision: number;
}

export async function fetchAllPages<TItem>(
  fetchPage: (
    offset: number,
    limit: number,
    signal?: AbortSignal,
  ) => Promise<PaginatedResult<TItem>>,
  signal?: AbortSignal,
): Promise<PaginatedResult<TItem>> {
  const first = await fetchPage(0, MAX_API_LIMIT, signal);
  const items = [...first.items];
  let offset = items.length;
  while (offset < first.total && first.items.length > 0) {
    const next = await fetchPage(offset, MAX_API_LIMIT, signal);
    if (next.items.length === 0) {
      break;
    }
    items.push(...next.items);
    offset += next.items.length;
  }
  return {
    ...first,
    items,
    limit: MAX_API_LIMIT,
    offset: 0,
  };
}

export function fetchRegions(
  client: ApiClient,
  query: { limit?: number; offset?: number } = {},
  signal?: AbortSignal,
): Promise<RegionListSchema> {
  if (query.limit !== undefined || query.offset !== undefined) {
    return client.request<RegionListSchema>({
      method: "GET",
      path: "/regions",
      query: {
        limit: Math.min(query.limit ?? MAX_API_LIMIT, MAX_API_LIMIT),
        offset: query.offset ?? 0,
      },
      signal,
    });
  }
  return fetchAllPages<RegionSchema>(
    (offset, limit, innerSignal) =>
      client.request<RegionListSchema>({
        method: "GET",
        path: "/regions",
        query: { limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function fetchSettlements(
  client: ApiClient,
  query: { limit?: number; offset?: number; region_id?: string } = {},
  signal?: AbortSignal,
): Promise<SettlementListSchema> {
  if (query.limit !== undefined || query.offset !== undefined) {
    return client.request<SettlementListSchema>({
      method: "GET",
      path: "/settlements",
      query: {
        limit: Math.min(query.limit ?? MAX_API_LIMIT, MAX_API_LIMIT),
        offset: query.offset ?? 0,
        region_id: query.region_id,
      },
      signal,
    });
  }
  return fetchAllPages<SettlementSchema>(
    (offset, limit, innerSignal) =>
      client.request<SettlementListSchema>({
        method: "GET",
        path: "/settlements",
        query: { limit, offset, region_id: query.region_id },
        signal: innerSignal,
      }),
    signal,
  );
}

export function fetchBranchTypes(
  client: ApiClient,
  signal?: AbortSignal,
): Promise<BranchTypeListSchema> {
  return fetchAllPages<BranchTypeSchema>(
    (offset, limit, innerSignal) =>
      client.request<BranchTypeListSchema>({
        method: "GET",
        path: "/catalogs/branch-types",
        query: { limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function fetchEquipmentTypes(
  client: ApiClient,
  signal?: AbortSignal,
): Promise<EquipmentTypeListSchema> {
  return fetchAllPages<EquipmentTypeSchema>(
    (offset, limit, innerSignal) =>
      client.request<EquipmentTypeListSchema>({
        method: "GET",
        path: "/catalogs/equipment-types",
        query: { limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function fetchBranches(
  client: ApiClient,
  query?: ListBranchQuery,
  signal?: AbortSignal,
): Promise<BranchListSchema> {
  return client.request<BranchListSchema>({
    method: "GET",
    path: "/branches",
    query: query
      ? {
          limit: query.limit !== undefined ? Math.min(query.limit, MAX_API_LIMIT) : undefined,
          offset: query.offset,
          q: query.q,
          sort: query.sort,
          branch_id: query.branch_id,
          region_id: query.region_id,
          settlement_id: query.settlement_id,
        }
      : undefined,
    signal,
  });
}

export function fetchAllBranches(
  client: ApiClient,
  signal?: AbortSignal,
): Promise<BranchListSchema> {
  return fetchAllPages<BranchSchema>(
    (offset, limit, innerSignal) =>
      client.request<BranchListSchema>({
        method: "GET",
        path: "/branches",
        query: { limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export async function fetchBranchDetail(
  client: ApiClient,
  branchId: string,
  signal?: AbortSignal,
): Promise<{ branch: BranchSchema; etag: string | null }> {
  const result = await client.requestRaw<BranchSchema>({
    method: "GET",
    path: `/branches/${branchId}`,
    signal,
  });
  return { branch: result.data, etag: result.headers.get("etag") };
}

export function createBranch(
  client: ApiClient,
  payload: BranchCreateSchema,
  idempotencyKey: string,
): Promise<BranchSchema> {
  return client.request<BranchSchema>({
    method: "POST",
    path: "/branches",
    body: payload,
    idempotencyKey,
  });
}

export function updateBranch(
  client: ApiClient,
  branchId: string,
  etag: string | number,
  payload: BranchPatchSchema,
): Promise<BranchSchema> {
  return client.request<BranchSchema>({
    method: "PATCH",
    path: `/branches/${branchId}`,
    body: payload,
    ifMatch: etag,
  });
}

export function fetchBranchEquipment(
  client: ApiClient,
  branchId: string,
  signal?: AbortSignal,
): Promise<EquipmentListSchema> {
  return fetchAllPages<EquipmentSchema>(
    (offset, limit, innerSignal) =>
      client.request<EquipmentListSchema>({
        method: "GET",
        path: "/equipment",
        query: { branch_id: branchId, limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function createEquipment(
  client: ApiClient,
  payload: EquipmentCreateSchema,
  idempotencyKey: string,
): Promise<EquipmentSchema> {
  return client.request<EquipmentSchema>({
    method: "POST",
    path: "/equipment",
    body: payload,
    idempotencyKey,
  });
}

export function updateEquipment(
  client: ApiClient,
  equipmentId: string,
  etag: string | number,
  payload: EquipmentPatchSchema,
): Promise<EquipmentSchema> {
  return client.request<EquipmentSchema>({
    method: "PATCH",
    path: `/equipment/${equipmentId}`,
    body: payload,
    ifMatch: etag,
  });
}

export function archiveEquipment(
  client: ApiClient,
  equipmentId: string,
  version: number,
): Promise<void> {
  return client.request<void>({
    method: "DELETE",
    path: `/equipment/${equipmentId}`,
    ifMatch: version,
  });
}

export function fetchCustomFieldDefinitions(
  client: ApiClient,
  entityType?: CustomFieldEntityType,
  signal?: AbortSignal,
): Promise<CustomFieldListSchema> {
  return fetchAllPages<CustomFieldSchema>(
    (offset, limit, innerSignal) =>
      client.request<CustomFieldListSchema>({
        method: "GET",
        path: "/custom-fields",
        query: { entity_type: entityType, limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function fetchBranchCustomValues(
  client: ApiClient,
  branchId: string,
  signal?: AbortSignal,
): Promise<CustomValuesSchema> {
  return client.request<CustomValuesSchema>({
    method: "GET",
    path: `/branches/${branchId}/custom-values`,
    signal,
  });
}

export function saveBranchCustomValues(
  client: ApiClient,
  branchId: string,
  etag: string | number,
  values: CustomValueSchema[],
): Promise<BranchSchema> {
  return client.request<BranchSchema>({
    method: "PUT",
    path: `/branches/${branchId}/custom-values`,
    body: { values },
    ifMatch: etag,
  });
}

export function fetchEquipmentCustomValues(
  client: ApiClient,
  equipmentId: string,
  signal?: AbortSignal,
): Promise<CustomValuesSchema> {
  return client.request<CustomValuesSchema>({
    method: "GET",
    path: `/equipment/${equipmentId}/custom-values`,
    signal,
  });
}

export function saveEquipmentCustomValues(
  client: ApiClient,
  equipmentId: string,
  etag: string | number,
  values: CustomValueSchema[],
): Promise<EquipmentSchema> {
  return client.request<EquipmentSchema>({
    method: "PUT",
    path: `/equipment/${equipmentId}/custom-values`,
    body: { values },
    ifMatch: etag,
  });
}

function isErrorEnvelope(candidate: unknown): candidate is ErrorEnvelope {
  if (typeof candidate !== "object" || candidate === null) {
    return false;
  }
  const envelope = candidate as { error?: unknown };
  if (typeof envelope.error !== "object" || envelope.error === null) {
    return false;
  }
  const body = envelope.error as { code?: unknown; message?: unknown };
  return typeof body.code === "string" && typeof body.message === "string";
}

export async function uploadBranchPhoto(params: {
  client: ApiClient;
  branchId: string;
  file: File;
  idempotencyKey: string;
  onUnauthorized: () => void;
  signal?: AbortSignal;
}): Promise<MediaSchema> {
  const requestEpoch = params.client.getAuthEpoch();
  const formData = new FormData();
  formData.append("file", params.file);

  let response: Response;
  try {
    response = await globalThis.fetch(
      `${API_BASE_PATH}/branches/${params.branchId}/photos`,
      {
        method: "POST",
        credentials: "include",
        headers: {
          Accept: "application/json",
          "Idempotency-Key": params.idempotencyKey,
        },
        body: formData,
        signal: params.signal,
      },
    );
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new ApiClientError({
        status: 0,
        kind: "aborted",
        code: "REQUEST_ABORTED",
        message: "Загрузка фотографии отменена.",
      });
    }
    throw new ApiClientError({
      status: 0,
      kind: "network",
      code: "NETWORK_ERROR",
      message: "Не удалось загрузить фотографию. Проверьте соединение.",
    });
  }

  if (response.ok) {
    return (await response.json()) as MediaSchema;
  }

  const headerRequestId = response.headers.get("x-request-id");
  let code = `HTTP_${response.status}`;
  let message =
    response.status === 413
      ? "Размер фотографии превышает допустимый лимит."
      : response.status === 415
        ? "Поддерживаются только изображения JPEG."
        : "Не удалось загрузить фотографию.";
  let details: ErrorEnvelope["error"]["details"] = [];
  let requestId: string | null = headerRequestId;

  try {
    const body: unknown = await response.json();
    if (isErrorEnvelope(body)) {
      code = body.error.code;
      message = body.error.message || message;
      details = body.error.details;
      requestId = body.error.request_id || headerRequestId;
    }
  } catch {
    code = `HTTP_${response.status}`;
  }

  if (response.status === 401 && requestEpoch === params.client.getAuthEpoch()) {
    params.onUnauthorized();
  }

  throw new ApiClientError({
    status: response.status,
    kind:
      response.status === 401
        ? "unauthorized"
        : response.status === 403
          ? "forbidden"
          : response.status === 404
            ? "not_found"
            : response.status === 412
              ? "precondition"
              : response.status === 429
                ? "rate_limited"
                : response.status >= 500
                  ? "server"
                  : "validation",
    code,
    message,
    details,
    requestId,
  });
}

export async function deleteBranchPhoto(
  client: ApiClient,
  photoId: string,
): Promise<void> {
  const photo = await client.request<MediaSchema>({
    method: "GET",
    path: `/photos/${photoId}/metadata`,
  });
  return client.request<void>({
    method: "DELETE",
    path: `/photos/${photoId}`,
    ifMatch: photo.version,
  });
}
