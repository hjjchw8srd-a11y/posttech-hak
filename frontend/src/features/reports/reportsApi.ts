import {
  API_BASE_PATH,
  ApiClientError,
  type ApiClient,
  type ErrorEnvelope,
} from "../../shared/api/client";
import type { paths } from "../../shared/api/schema";

export type ExportDataset = paths["/exports/{dataset}"]["get"]["parameters"]["path"]["dataset"];
export type ExportQuery = paths["/exports/{dataset}"]["get"]["parameters"]["query"];
export type ExportFormat = ExportQuery["format"];

export interface ExportDownloadResult {
  filename: string;
  sizeBytes: number;
}

export const EXPORT_DATASET_LABELS: Readonly<Record<ExportDataset, string>> = {
  branches: "Отделения",
  readings: "Показания приборов",
  tasks: "Эксплуатационные работы",
  consumption: "Потребление и аналитика",
  leaderboard: "Рейтинг эффективности",
};

export const EXPORT_FORMAT_LABELS: Readonly<Record<ExportFormat, string>> = {
  csv: "CSV (UTF-8)",
  xlsx: "Excel (.xlsx)",
};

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

function parseRetryAfter(headers: Headers): number | null {
  const raw = headers.get("retry-after");
  if (!raw) {
    return null;
  }
  const parsed = Number(raw);
  if (Number.isFinite(parsed) && parsed > 0) {
    return Math.ceil(parsed);
  }
  return null;
}

function fallbackExportErrorMessage(status: number, retryAfterSeconds: number | null): string {
  if (status === 401) {
    return "Сессия истекла или недействительна. Выполните повторный вход.";
  }
  if (status === 403) {
    return "Недостаточно прав для выгрузки отчёта.";
  }
  if (status === 404) {
    return "Выбранный объект или территория не найдены в вашей области доступа.";
  }
  if (status === 422) {
    return "Невозможно сформировать отчёт с указанными параметрами фильтрации.";
  }
  if (status === 429) {
    return retryAfterSeconds !== null
      ? `Слишком много запросов на выгрузку. Повторите попытку через ${retryAfterSeconds} сек.`
      : "Слишком много запросов на выгрузку. Повторите попытку позже.";
  }
  if (status >= 500) {
    return "Сервер временно недоступен для формирования отчёта.";
  }
  return `Не удалось скачать отчёт (HTTP ${status}).`;
}

export function extractFilenameFromContentDisposition(
  headerValue: string | null,
  fallbackFilename: string,
): string {
  if (!headerValue) {
    return fallbackFilename;
  }
  const utf8Match = /filename\*\s*=\s*UTF-8''([^;\r\n]+)/i.exec(headerValue);
  if (utf8Match?.[1]) {
    try {
      const decoded = decodeURIComponent(utf8Match[1].trim().replace(/^"(.*)"$/, "$1"));
      const cleaned = decoded.replace(/[/\\]/g, "_").trim();
      if (cleaned) {
        return cleaned;
      }
    } catch {
      return fallbackFilename;
    }
  }
  const asciiQuoted = /filename\s*=\s*"([^"\r\n]+)"/i.exec(headerValue);
  if (asciiQuoted?.[1]) {
    const cleaned = asciiQuoted[1].replace(/[/\\]/g, "_").trim();
    if (cleaned) {
      return cleaned;
    }
  }
  const asciiBare = /filename\s*=\s*([^;\s\r\n]+)/i.exec(headerValue);
  if (asciiBare?.[1]) {
    const cleaned = asciiBare[1].replace(/[/\\]/g, "_").trim();
    if (cleaned) {
      return cleaned;
    }
  }
  return fallbackFilename;
}

export function buildExportUrl(dataset: ExportDataset, query: ExportQuery): string {
  const searchParams = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== "") {
      searchParams.set(key, String(value));
    }
  }
  return `${API_BASE_PATH}/exports/${dataset}?${searchParams.toString()}`;
}

export async function downloadExportDataset(params: {
  client: ApiClient;
  dataset: ExportDataset;
  query: ExportQuery;
  onUnauthorized: () => void | Promise<void>;
  signal?: AbortSignal;
}): Promise<ExportDownloadResult> {
  const requestEpoch = params.client.getAuthEpoch();
  const url = buildExportUrl(params.dataset, params.query);
  const acceptHeader =
    params.query.format === "csv"
      ? "text/csv, application/json"
      : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, application/json";

  let response: Response;
  try {
    response = await globalThis.fetch(url, {
      method: "GET",
      credentials: "include",
      headers: {
        Accept: acceptHeader,
      },
      signal: params.signal,
    });
  } catch (error) {
    if (
      params.signal?.aborted ||
      (error instanceof DOMException && error.name === "AbortError")
    ) {
      throw new ApiClientError({
        status: 0,
        kind: "aborted",
        code: "REQUEST_ABORTED",
        message: "Скачивание отчёта отменено.",
      });
    }
    throw new ApiClientError({
      status: 0,
      kind: "network",
      code: "NETWORK_ERROR",
      message: "Не удалось загрузить отчёт. Проверьте соединение с локальным сервером.",
    });
  }

  if (!response.ok) {
    const retryAfterSeconds = parseRetryAfter(response.headers);
    const headerRequestId = response.headers.get("x-request-id");
    let code = `HTTP_${response.status}`;
    let message = fallbackExportErrorMessage(response.status, retryAfterSeconds);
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
      await params.onUnauthorized();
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
              : response.status === 429
                ? "rate_limited"
                : response.status >= 500
                  ? "server"
                  : "validation",
      code,
      message,
      details,
      requestId,
      retryAfterSeconds,
    });
  }

  const blob = await response.blob();
  const fallbackFilename = `export_${params.dataset}.${params.query.format}`;
  const filename = extractFilenameFromContentDisposition(
    response.headers.get("content-disposition"),
    fallbackFilename,
  );

  const objectUrl = URL.createObjectURL(blob);
  try {
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    anchor.style.display = "none";
    document.body.appendChild(anchor);
    anchor.click();
    document.body.removeChild(anchor);
  } finally {
    URL.revokeObjectURL(objectUrl);
  }

  return {
    filename,
    sizeBytes: blob.size,
  };
}
