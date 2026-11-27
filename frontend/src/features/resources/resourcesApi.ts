import {
  API_BASE_PATH,
  ApiClientError,
  type ApiClient,
  type ErrorEnvelope,
} from "../../shared/api/client";
import type { components, paths } from "../../shared/api/schema";
import type { RoleCode } from "../../shared/lib/roles";
import { fetchAllPages, MAX_API_LIMIT } from "../branches/branchesApi";

export type ResourceTypeSchema = components["schemas"]["ResourceType"];
export type ResourceTypeListSchema = components["schemas"]["ResourceTypeList"];
export type MeterSchema = components["schemas"]["Meter"];
export type MeterCreateSchema = components["schemas"]["MeterCreate"];
export type MeterPatchSchema = components["schemas"]["MeterPatch"];
export type MeterListSchema = components["schemas"]["MeterList"];
export type ReadingSchema = components["schemas"]["Reading"];
export type ReadingCreateSchema = components["schemas"]["ReadingCreate"];
export type ReadingPatchSchema = components["schemas"]["ReadingPatch"];
export type ReadingListSchema = components["schemas"]["ReadingList"];
export type TariffSchema = components["schemas"]["Tariff"];
export type TariffCreateSchema = components["schemas"]["TariffCreate"];
export type TariffPatchSchema = components["schemas"]["TariffPatch"];
export type TariffListSchema = components["schemas"]["TariffList"];
export type VisitorSchema = components["schemas"]["Visitor"];
export type VisitorCreateSchema = components["schemas"]["VisitorCreate"];
export type VisitorPatchSchema = components["schemas"]["VisitorPatch"];
export type VisitorListSchema = components["schemas"]["VisitorList"];
export type ImportPreviewSchema = components["schemas"]["ImportPreview"];
export type ImportResultSchema = components["schemas"]["ImportResult"];
export type ListMeterQuery = paths["/meters"]["get"]["parameters"]["query"];
export type ListReadingQuery = paths["/readings"]["get"]["parameters"]["query"];
export type ListTariffQuery = paths["/tariffs"]["get"]["parameters"]["query"];
export type ListVisitorQuery = paths["/visitors"]["get"]["parameters"]["query"];

export const READING_SOURCE_LABELS: Readonly<Record<ReadingSchema["source"], string>> = {
  manual: "Вручную",
  import: "Импорт",
  seed: "Демо",
};

export const READING_QUALITY_LABELS: Readonly<Record<ReadingSchema["quality"], string>> = {
  actual: "Фактическое",
  estimated: "Расчётное",
};

export function canWriteMeters(role: RoleCode): boolean {
  return (
    role === "maintenance" ||
    role === "manager" ||
    role === "regional_manager" ||
    role === "admin"
  );
}

export function canWriteTariffs(role: RoleCode): boolean {
  return (
    role === "maintenance" ||
    role === "manager" ||
    role === "regional_manager" ||
    role === "admin"
  );
}

export function canWriteReadings(role: RoleCode): boolean {
  return Boolean(role);
}

export function normalizeDecimalInput(
  raw: string,
  options: { allowZero: boolean },
): string | null {
  const normalized = raw.trim().replace(",", ".");
  if (!/^\d+(?:\.\d{1,6})?$/.test(normalized)) {
    return null;
  }
  if (!options.allowZero && !/[1-9]/.test(normalized)) {
    return null;
  }
  return normalized;
}

export function fetchResourceTypes(
  client: ApiClient,
  signal?: AbortSignal,
): Promise<ResourceTypeListSchema> {
  return fetchAllPages<ResourceTypeSchema>(
    (offset, limit, innerSignal) =>
      client.request<ResourceTypeListSchema>({
        method: "GET",
        path: "/catalogs/resource-types",
        query: { limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function fetchMeters(
  client: ApiClient,
  query: ListMeterQuery = {},
  signal?: AbortSignal,
): Promise<MeterListSchema> {
  if (query.limit !== undefined || query.offset !== undefined) {
    return client.request<MeterListSchema>({
      method: "GET",
      path: "/meters",
      query: {
        ...query,
        limit: Math.min(query.limit ?? MAX_API_LIMIT, MAX_API_LIMIT),
        offset: query.offset ?? 0,
      },
      signal,
    });
  }
  return fetchAllPages<MeterSchema>(
    (offset, limit, innerSignal) =>
      client.request<MeterListSchema>({
        method: "GET",
        path: "/meters",
        query: { ...query, limit, offset },
        signal: innerSignal,
      }),
    signal,
  );
}

export function createMeter(
  client: ApiClient,
  payload: MeterCreateSchema,
  idempotencyKey: string,
): Promise<MeterSchema> {
  return client.request<MeterSchema>({
    method: "POST",
    path: "/meters",
    body: payload,
    idempotencyKey,
  });
}

export function updateMeter(
  client: ApiClient,
  id: string,
  etag: string | number,
  payload: MeterPatchSchema,
): Promise<MeterSchema> {
  return client.request<MeterSchema>({
    method: "PATCH",
    path: `/meters/${id}`,
    body: payload,
    ifMatch: etag,
  });
}

export function fetchReadings(
  client: ApiClient,
  query: ListReadingQuery = {},
  signal?: AbortSignal,
): Promise<ReadingListSchema> {
  return client.request<ReadingListSchema>({
    method: "GET",
    path: "/readings",
    query: {
      ...query,
      limit: Math.min(query.limit ?? 25, MAX_API_LIMIT),
      offset: query.offset ?? 0,
    },
    signal,
  });
}

export function createReading(
  client: ApiClient,
  payload: ReadingCreateSchema,
  idempotencyKey: string,
): Promise<ReadingSchema> {
  return client.request<ReadingSchema>({
    method: "POST",
    path: "/readings",
    body: payload,
    idempotencyKey,
  });
}

export function updateReading(
  client: ApiClient,
  id: string,
  etag: string | number,
  payload: ReadingPatchSchema,
): Promise<ReadingSchema> {
  return client.request<ReadingSchema>({
    method: "PATCH",
    path: `/readings/${id}`,
    body: payload,
    ifMatch: etag,
  });
}

export function fetchTariffs(
  client: ApiClient,
  query: ListTariffQuery = {},
  signal?: AbortSignal,
): Promise<TariffListSchema> {
  return client.request<TariffListSchema>({
    method: "GET",
    path: "/tariffs",
    query: {
      ...query,
      limit: Math.min(query.limit ?? 50, MAX_API_LIMIT),
      offset: query.offset ?? 0,
    },
    signal,
  });
}

export function createTariff(
  client: ApiClient,
  payload: TariffCreateSchema,
  idempotencyKey: string,
): Promise<TariffSchema> {
  return client.request<TariffSchema>({
    method: "POST",
    path: "/tariffs",
    body: payload,
    idempotencyKey,
  });
}

export function updateTariff(
  client: ApiClient,
  id: string,
  etag: string | number,
  payload: TariffPatchSchema,
): Promise<TariffSchema> {
  return client.request<TariffSchema>({
    method: "PATCH",
    path: `/tariffs/${id}`,
    body: payload,
    ifMatch: etag,
  });
}

export function fetchVisitors(
  client: ApiClient,
  query: ListVisitorQuery = {},
  signal?: AbortSignal,
): Promise<VisitorListSchema> {
  return client.request<VisitorListSchema>({
    method: "GET",
    path: "/visitors",
    query: {
      ...query,
      limit: Math.min(query.limit ?? 50, MAX_API_LIMIT),
      offset: query.offset ?? 0,
    },
    signal,
  });
}

export function createVisitor(
  client: ApiClient,
  payload: VisitorCreateSchema,
  idempotencyKey: string,
): Promise<VisitorSchema> {
  return client.request<VisitorSchema>({
    method: "POST",
    path: "/visitors",
    body: payload,
    idempotencyKey,
  });
}

export function updateVisitor(
  client: ApiClient,
  id: string,
  etag: string | number,
  payload: VisitorPatchSchema,
): Promise<VisitorSchema> {
  return client.request<VisitorSchema>({
    method: "PATCH",
    path: `/visitors/${id}`,
    body: payload,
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

export async function previewReadingsImport(params: {
  client: ApiClient;
  file: File;
  idempotencyKey: string;
  onUnauthorized: () => void;
  signal?: AbortSignal;
}): Promise<{ preview: ImportPreviewSchema; etag: string | null }> {
  const requestEpoch = params.client.getAuthEpoch();
  const formData = new FormData();
  formData.append("file", params.file);

  let response: Response;
  try {
    response = await globalThis.fetch(`${API_BASE_PATH}/imports/readings/preview`, {
      method: "POST",
      credentials: "include",
      headers: {
        Accept: "application/json",
        "Idempotency-Key": params.idempotencyKey,
      },
      body: formData,
      signal: params.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new ApiClientError({
        status: 0,
        kind: "aborted",
        code: "REQUEST_ABORTED",
        message: "Загрузка файла импорта отменена.",
      });
    }
    throw new ApiClientError({
      status: 0,
      kind: "network",
      code: "NETWORK_ERROR",
      message: "Не удалось отправить файл на проверку. Проверьте соединение.",
    });
  }

  if (response.ok) {
    const preview = (await response.json()) as ImportPreviewSchema;
    return {
      preview,
      etag: response.headers.get("etag"),
    };
  }

  const headerRequestId = response.headers.get("x-request-id");
  let code = `HTTP_${response.status}`;
  let message =
    response.status === 413
      ? "Размер файла импорта превышает допустимый лимит."
      : response.status === 415
        ? "Поддерживаются только файлы CSV или XLSX."
        : "Не удалось проверить файл импорта.";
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
            : response.status === 409
              ? "conflict"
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

export function commitReadingsImport(
  client: ApiClient,
  previewId: string,
  etag: string | number,
  idempotencyKey: string,
): Promise<ImportResultSchema> {
  return client.request<ImportResultSchema>({
    method: "POST",
    path: `/imports/${previewId}/commit`,
    body: {},
    ifMatch: etag,
    idempotencyKey,
  });
}
