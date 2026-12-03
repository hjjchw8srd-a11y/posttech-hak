import type { components, paths } from "./schema";

export const API_BASE_PATH = "/api/v1";
export const MAX_GET_RETRIES = 2;
const DEFAULT_RETRY_DELAYS_MS: readonly [number, number] = [200, 600];

export type ErrorEnvelope = components["schemas"]["Error"];
export type ErrorDetail = components["schemas"]["ErrorDetail"];
export type HealthPayload = components["schemas"]["Health"];
export type LoginPayload = components["schemas"]["Login"];
export type SessionPayload = components["schemas"]["Session"];
export type UserPayload = components["schemas"]["User"];
export type NotificationPayload = components["schemas"]["Notification"];
export type NotificationListPayload = components["schemas"]["NotificationList"];
export type ListNotificationsQuery = paths["/notifications"]["get"]["parameters"]["query"];

export type HttpMethod = "GET" | "HEAD" | "POST" | "PUT" | "PATCH" | "DELETE";

export type ApiErrorKind =
  | "unauthorized"
  | "forbidden"
  | "not_found"
  | "conflict"
  | "precondition"
  | "rate_limited"
  | "validation"
  | "server"
  | "network"
  | "aborted";

export class ApiClientError extends Error {
  readonly status: number;
  readonly kind: ApiErrorKind;
  readonly code: string;
  readonly details: readonly ErrorDetail[];
  readonly requestId: string | null;
  readonly retryAfterSeconds: number | null;

  constructor(params: {
    status: number;
    kind: ApiErrorKind;
    code: string;
    message: string;
    details?: readonly ErrorDetail[];
    requestId?: string | null;
    retryAfterSeconds?: number | null;
  }) {
    super(params.message);
    this.name = "ApiClientError";
    this.status = params.status;
    this.kind = params.kind;
    this.code = params.code;
    this.details = params.details ?? [];
    this.requestId = params.requestId ?? null;
    this.retryAfterSeconds = params.retryAfterSeconds ?? null;
  }
}

export interface ApiRequestOptions {
  method: HttpMethod;
  path: string;
  query?: Record<string, string | number | boolean | undefined>;
  body?: unknown;
  ifMatch?: string | number;
  idempotencyKey?: string;
  signal?: AbortSignal;
  skipUnauthorizedHandler?: boolean;
  allowExplicitRetryWithSameKey?: boolean;
}

export interface ApiClientConfig {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  onUnauthorized?: () => void | Promise<void>;
  retryDelaysMs?: readonly [number, number];
  sleep?: (ms: number, signal?: AbortSignal) => Promise<void>;
}

export function createIdempotencyKey(): string {
  if (typeof globalThis.crypto !== "undefined" && typeof globalThis.crypto.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  const randomPart = Math.random().toString(16).slice(2, 10);
  return `00000000-0000-4000-8000-${Date.now().toString(16).slice(-4).padStart(4, "0")}${randomPart}`;
}

export function normalizeEtag(versionOrEtag: string | number): string {
  if (typeof versionOrEtag === "number") {
    return `"${versionOrEtag}"`;
  }
  const trimmed = versionOrEtag.trim();
  if (trimmed.startsWith('"') && trimmed.endsWith('"')) {
    return trimmed;
  }
  if (trimmed.startsWith('W/"') && trimmed.endsWith('"')) {
    return trimmed;
  }
  return `"${trimmed}"`;
}

export function createMutationAttempt() {
  let currentKey = createIdempotencyKey();
  return {
    get key(): string {
      return currentKey;
    },
    reset(): string {
      currentKey = createIdempotencyKey();
      return currentKey;
    },
  };
}

function classifyStatus(status: number): ApiErrorKind {
  if (status === 401) {
    return "unauthorized";
  }
  if (status === 403) {
    return "forbidden";
  }
  if (status === 404) {
    return "not_found";
  }
  if (status === 409) {
    return "conflict";
  }
  if (status === 412 || status === 428) {
    return "precondition";
  }
  if (status === 422 || status === 400 || status === 413 || status === 415) {
    return "validation";
  }
  if (status === 429) {
    return "rate_limited";
  }
  return "server";
}

function fallbackStatusMessage(status: number): string {
  if (status === 401) {
    return "Сессия истекла или недействительна. Выполните повторный вход.";
  }
  if (status === 403) {
    return "Недостаточно прав для выполнения этого действия.";
  }
  if (status === 404) {
    return "Запрошенная запись не найдена или недоступна в вашей области доступа.";
  }
  if (status === 409) {
    return "Операция конфликтует с текущим состоянием данных.";
  }
  if (status === 412) {
    return "Данные были изменены другим пользователем. Обновите страницу и повторите попытку.";
  }
  if (status === 428) {
    return "Для изменения требуется актуальная версия записи (ETag).";
  }
  if (status === 429) {
    return "Слишком много запросов. Повторите попытку чуть позже.";
  }
  if (status >= 500) {
    return "Сервер временно недоступен. Повторите попытку позже.";
  }
  return `Ошибка выполнения запроса (${status}).`;
}

function isRetryableGetStatus(status: number): boolean {
  return status === 502 || status === 503 || status === 504;
}

function isAbortError(error: unknown, signal?: AbortSignal): boolean {
  if (signal?.aborted) {
    return true;
  }
  if (error instanceof DOMException && error.name === "AbortError") {
    return true;
  }
  return error instanceof Error && error.name === "AbortError";
}

function defaultSleep(ms: number, signal?: AbortSignal): Promise<void> {
  if (ms <= 0) {
    return Promise.resolve();
  }
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    };
    signal?.addEventListener("abort", onAbort, { once: true });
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

function buildUrl(
  baseUrl: string,
  path: string,
  query?: Record<string, string | number | boolean | undefined>,
): string {
  const normalizedBase = baseUrl.endsWith("/") ? baseUrl.slice(0, -1) : baseUrl;
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const fullPath = `${normalizedBase}${normalizedPath}`;
  if (!query) {
    return fullPath;
  }
  const searchParams = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined) {
      searchParams.set(key, String(value));
    }
  }
  const queryString = searchParams.toString();
  return queryString ? `${fullPath}?${queryString}` : fullPath;
}

function parseRetryAfterSeconds(headers: Headers): number | null {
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

async function parseErrorResponse(response: Response): Promise<ApiClientError> {
  const retryAfterSeconds = parseRetryAfterSeconds(response.headers);
  const headerRequestId = response.headers.get("x-request-id");
  const kind = classifyStatus(response.status);
  try {
    const json: unknown = await response.json();
    if (isErrorEnvelope(json)) {
      return new ApiClientError({
        status: response.status,
        kind,
        code: json.error.code,
        message: json.error.message || fallbackStatusMessage(response.status),
        details: json.error.details,
        requestId: json.error.request_id || headerRequestId,
        retryAfterSeconds,
      });
    }
  } catch {
    return new ApiClientError({
      status: response.status,
      kind,
      code: `HTTP_${response.status}`,
      message: fallbackStatusMessage(response.status),
      requestId: headerRequestId,
      retryAfterSeconds,
    });
  }
  return new ApiClientError({
    status: response.status,
    kind,
    code: `HTTP_${response.status}`,
    message: fallbackStatusMessage(response.status),
    requestId: headerRequestId,
    retryAfterSeconds,
  });
}

export class ApiClient {
  private readonly baseUrl: string;
  private readonly fetchImpl: typeof fetch;
  private onUnauthorized?: () => void | Promise<void>;
  private readonly retryDelaysMs: readonly [number, number];
  private readonly sleepImpl: (ms: number, signal?: AbortSignal) => Promise<void>;
  private authEpoch = 0;

  constructor(config: ApiClientConfig = {}) {
    this.baseUrl = config.baseUrl ?? API_BASE_PATH;
    this.fetchImpl = config.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.onUnauthorized = config.onUnauthorized;
    this.retryDelaysMs = config.retryDelaysMs ?? DEFAULT_RETRY_DELAYS_MS;
    this.sleepImpl = config.sleep ?? defaultSleep;
  }

  getAuthEpoch(): number {
    return this.authEpoch;
  }

  advanceAuthEpoch(): number {
    this.authEpoch += 1;
    return this.authEpoch;
  }

  setUnauthorizedHandler(handler: (() => void | Promise<void>) | undefined): void {
    this.onUnauthorized = handler;
  }

  async requestRaw<T>(options: ApiRequestOptions): Promise<{
    data: T;
    headers: Headers;
    status: number;
  }> {
    const requestEpoch = this.authEpoch;
    const isReadMethod = options.method === "GET" || options.method === "HEAD";
    const maxRetries = isReadMethod
      ? MAX_GET_RETRIES
      : options.allowExplicitRetryWithSameKey && options.idempotencyKey
        ? 1
        : 0;

    const url = buildUrl(this.baseUrl, options.path, options.query);
    const headers = new Headers({ Accept: "application/json" });
    let serializedBody: BodyInit | undefined;
    if (options.body instanceof FormData) {
      serializedBody = options.body;
    } else if (options.body !== undefined) {
      headers.set("Content-Type", "application/json");
      serializedBody = JSON.stringify(options.body);
    }
    if (options.ifMatch !== undefined) {
      headers.set("If-Match", normalizeEtag(options.ifMatch));
    }
    if (options.idempotencyKey !== undefined) {
      headers.set("Idempotency-Key", options.idempotencyKey);
    }

    let attempt = 0;
    while (true) {
      try {
        const response = await this.fetchImpl(url, {
          method: options.method,
          credentials: "include",
          headers,
          body: serializedBody,
          signal: options.signal,
        });

        if (response.ok) {
          if (response.status === 204) {
            return { data: undefined as T, headers: response.headers, status: response.status };
          }
          const data = (await response.json()) as T;
          return { data, headers: response.headers, status: response.status };
        }

        const canRetryResponse =
          attempt < maxRetries &&
          (isReadMethod
            ? isRetryableGetStatus(response.status)
            : Boolean(options.allowExplicitRetryWithSameKey) &&
              isRetryableGetStatus(response.status));

        if (canRetryResponse) {
          const delayMs = this.retryDelaysMs[attempt] ?? this.retryDelaysMs[1];
          attempt += 1;
          await this.sleepImpl(delayMs, options.signal);
          continue;
        }

        const apiError = await parseErrorResponse(response);
        if (
          response.status === 401 &&
          !options.skipUnauthorizedHandler &&
          requestEpoch === this.authEpoch &&
          this.onUnauthorized
        ) {
          await this.onUnauthorized();
        }
        throw apiError;
      } catch (error) {
        if (error instanceof ApiClientError) {
          throw error;
        }
        if (isAbortError(error, options.signal)) {
          throw new ApiClientError({
            status: 0,
            kind: "aborted",
            code: "REQUEST_ABORTED",
            message: "Запрос был отменён.",
          });
        }
        if (attempt < maxRetries) {
          const delayMs = this.retryDelaysMs[attempt] ?? this.retryDelaysMs[1];
          attempt += 1;
          await this.sleepImpl(delayMs, options.signal);
          continue;
        }
        throw new ApiClientError({
          status: 0,
          kind: "network",
          code: "NETWORK_ERROR",
          message: "Нет соединения с локальным сервером. Проверьте его запуск и повторите попытку.",
        });
      }
    }
  }

  async request<T>(options: ApiRequestOptions): Promise<T> {
    const result = await this.requestRaw<T>(options);
    return result.data;
  }

  getHealth(signal?: AbortSignal): Promise<HealthPayload> {
    return this.request<HealthPayload>({
      method: "GET",
      path: "/health",
      signal,
      skipUnauthorizedHandler: true,
    });
  }

  login(login: string, password: string): Promise<SessionPayload> {
    const payload: LoginPayload = { login, password };
    return this.request<SessionPayload>({
      method: "POST",
      path: "/auth/session",
      body: payload,
      skipUnauthorizedHandler: true,
    });
  }

  loginAsRole(roleCode: UserPayload["role_code"]): Promise<SessionPayload> {
    const body: components["schemas"]["DemoLogin"] = { role_code: roleCode };
    return this.request<SessionPayload>({
      method: "POST",
      path: "/auth/demo-session",
      body,
      skipUnauthorizedHandler: true,
    });
  }

  changePassword(currentPassword: string, newPassword: string): Promise<SessionPayload> {
    return this.request<SessionPayload>({
      method: "PUT",
      path: "/auth/password",
      body: { current_password: currentPassword, new_password: newPassword },
    });
  }

  async getCurrentUser(
    options: { signal?: AbortSignal; skipUnauthorizedHandler?: boolean } = {},
  ): Promise<{ user: UserPayload; etag: string | null }> {
    const result = await this.requestRaw<UserPayload>({
      method: "GET",
      path: "/auth/me",
      signal: options.signal,
      skipUnauthorizedHandler: options.skipUnauthorizedHandler,
    });
    return {
      user: result.data,
      etag: result.headers.get("etag"),
    };
  }

  async logout(signal?: AbortSignal): Promise<void> {
    await this.requestRaw<undefined>({
      method: "DELETE",
      path: "/auth/session",
      signal,
      skipUnauthorizedHandler: true,
    });
  }

  listNotifications(
    query?: ListNotificationsQuery,
    signal?: AbortSignal,
  ): Promise<NotificationListPayload> {
    return this.request<NotificationListPayload>({
      method: "GET",
      path: "/notifications",
      query: query
        ? {
            limit: query.limit,
            offset: query.offset,
            q: query.q,
            sort: query.sort,
          }
        : undefined,
      signal,
    });
  }

  async markNotificationRead(params: {
    id: string;
    etag: string | number;
    idempotencyKey?: string;
    signal?: AbortSignal;
  }): Promise<{ notification: NotificationPayload; etag: string | null }> {
    const key = params.idempotencyKey ?? createIdempotencyKey();
    const result = await this.requestRaw<NotificationPayload>({
      method: "POST",
      path: `/notifications/${params.id}/read`,
      body: {},
      ifMatch: params.etag,
      idempotencyKey: key,
      signal: params.signal,
    });
    return {
      notification: result.data,
      etag: result.headers.get("etag"),
    };
  }
}

export function createApiClient(config?: ApiClientConfig): ApiClient {
  return new ApiClient(config);
}
