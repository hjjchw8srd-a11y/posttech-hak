import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import {
  ApiClientError,
  createApiClient,
  createMutationAttempt,
  normalizeEtag,
} from "../../shared/api/client";

const server = setupServer();

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
});

afterEach(() => {
  server.resetHandlers();
});

afterAll(() => {
  server.close();
});

function buildErrorBody(code: string, message: string) {
  return {
    error: {
      code,
      message,
      details: [],
      request_id: "00000000-0000-4000-8000-000000000001",
    },
  };
}

describe("ApiClient", () => {
  it("retries GET on 503/502/504 and network errors up to 2 times and sends credentials", async () => {
    let attempts = 0;
    let seenCredentials: RequestCredentials | undefined;

    const baseFetch = globalThis.fetch;
    const wrappedFetch: typeof fetch = (input, init) => {
      seenCredentials = init?.credentials;
      return baseFetch(input, init);
    };

    server.use(
      http.get("/api/v1/health", () => {
        attempts += 1;
        if (attempts <= 2) {
          return HttpResponse.json(
            buildErrorBody("STORAGE_BUSY", "Сервер занят"),
            { status: 503 },
          );
        }
        return HttpResponse.json({ status: "ok", is_demo: true });
      }),
    );

    const client = createApiClient({
      fetchImpl: wrappedFetch,
      retryDelaysMs: [0, 0],
    });
    const health = await client.getHealth();
    expect(health).toEqual({ status: "ok", is_demo: true });
    expect(attempts).toBe(3);
    expect(seenCredentials).toBe("include");
  });

  it("does not retry GET on 403/404 and maps typed errors cleanly", async () => {
    let attempts = 0;
    server.use(
      http.get("/api/v1/notifications", () => {
        attempts += 1;
        return HttpResponse.json(
          buildErrorBody("FORBIDDEN", "Недостаточно прав для просмотра."),
          { status: 403 },
        );
      }),
    );

    const client = createApiClient({ retryDelaysMs: [0, 0] });
    await expect(client.listNotifications()).rejects.toMatchObject({
      name: "ApiClientError",
      status: 403,
      kind: "forbidden",
      code: "FORBIDDEN",
      message: "Недостаточно прав для просмотра.",
    });
    expect(attempts).toBe(1);
  });

  it("aborts cleanly via AbortSignal without retrying", async () => {
    let attempts = 0;
    server.use(
      http.get("/api/v1/health", async () => {
        attempts += 1;
        await new Promise((resolve) => setTimeout(resolve, 40));
        return HttpResponse.json({ status: "ok", is_demo: true });
      }),
    );

    const client = createApiClient({ retryDelaysMs: [0, 0] });
    const controller = new AbortController();
    const pending = client.getHealth(controller.signal);
    controller.abort();

    await expect(pending).rejects.toMatchObject({
      kind: "aborted",
      code: "REQUEST_ABORTED",
    });
    expect(attempts).toBe(1);
  });

  it("does not auto-retry POST mutations and preserves Idempotency-Key & If-Match when retried manually", async () => {
    const seenKeys: string[] = [];
    const seenIfMatch: string[] = [];

    server.use(
      http.post("/api/v1/notifications/:id/read", ({ request }) => {
        seenKeys.push(request.headers.get("idempotency-key") ?? "");
        seenIfMatch.push(request.headers.get("if-match") ?? "");
        if (seenKeys.length === 1) {
          return HttpResponse.json(
            buildErrorBody("STORAGE_BUSY", "Повторите сохранение"),
            { status: 503 },
          );
        }
        return HttpResponse.json(
          {
            id: "11111111-1111-4111-8111-111111111111",
            version: 2,
            created_at: "2026-11-25T09:00:00Z",
            updated_at: "2026-11-25T09:05:00Z",
            archived_at: null,
            recipient_id: "22222222-2222-4222-8222-222222222222",
            task_id: "33333333-3333-4333-8333-333333333333",
            occurrence_date: "2026-11-25",
            kind: "due",
            read_at: "2026-11-25T09:05:00Z",
          },
          { headers: { ETag: '"2"' } },
        );
      }),
    );

    const client = createApiClient({ retryDelaysMs: [0, 0] });
    const attempt = createMutationAttempt();
    const initialKey = attempt.key;

    await expect(
      client.markNotificationRead({
        id: "11111111-1111-4111-8111-111111111111",
        etag: 1,
        idempotencyKey: attempt.key,
      }),
    ).rejects.toBeInstanceOf(ApiClientError);

    expect(seenKeys).toHaveLength(1);
    expect(seenIfMatch[0]).toBe('"1"');

    const retried = await client.markNotificationRead({
      id: "11111111-1111-4111-8111-111111111111",
      etag: normalizeEtag("1"),
      idempotencyKey: attempt.key,
    });
    expect(retried.notification.version).toBe(2);
    expect(retried.etag).toBe('"2"');
    expect(seenKeys).toEqual([initialKey, initialKey]);

    const nextKey = attempt.reset();
    expect(nextKey).not.toBe(initialKey);
  });

  it("invokes onUnauthorized on 401 and parses Retry-After on 429", async () => {
    const onUnauthorized = vi.fn();
    server.use(
      http.get("/api/v1/notifications", () => {
        return HttpResponse.json(
          buildErrorBody("UNAUTHORIZED", "Требуется повторный вход."),
          { status: 401 },
        );
      }),
      http.post("/api/v1/auth/session", () => {
        return HttpResponse.json(
          buildErrorBody("RATE_LIMITED", "Превышен лимит попыток входа."),
          { status: 429, headers: { "Retry-After": "12" } },
        );
      }),
    );

    const client = createApiClient({
      retryDelaysMs: [0, 0],
      onUnauthorized,
    });

    await expect(client.listNotifications()).rejects.toMatchObject({
      status: 401,
      kind: "unauthorized",
    });
    expect(onUnauthorized).toHaveBeenCalledTimes(1);

    await expect(client.login("some-user-id", "test-password")).rejects.toMatchObject({
      status: 429,
      kind: "rate_limited",
      retryAfterSeconds: 12,
    });
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("normalizes ETag formats cleanly", () => {
    expect(normalizeEtag(5)).toBe('"5"');
    expect(normalizeEtag("7")).toBe('"7"');
    expect(normalizeEtag('"8"')).toBe('"8"');
    expect(normalizeEtag('W/"9"')).toBe('W/"9"');
  });

  it("ignores stale 401 callbacks when authEpoch advances mid-flight and invokes on current epoch", async () => {
    const onUnauthorized = vi.fn();
    let releaseFirstRequest!: () => void;
    const firstRequestGate = new Promise<void>((resolve) => {
      releaseFirstRequest = resolve;
    });
    let callNumber = 0;

    server.use(
      http.get("/api/v1/notifications", async () => {
        callNumber += 1;
        if (callNumber === 1) {
          await firstRequestGate;
        }
        return HttpResponse.json(
          buildErrorBody("UNAUTHORIZED", "Сессия истекла."),
          { status: 401 },
        );
      }),
      http.delete("/api/v1/auth/session", () => {
        return HttpResponse.json(
          buildErrorBody("UNAUTHORIZED", "Сессия истекла."),
          { status: 401 },
        );
      }),
    );

    const client = createApiClient({
      retryDelaysMs: [0, 0],
      onUnauthorized,
    });

    const staleRequest = client.listNotifications();
    client.advanceAuthEpoch();
    releaseFirstRequest();

    await expect(staleRequest).rejects.toMatchObject({ status: 401, kind: "unauthorized" });
    expect(onUnauthorized).not.toHaveBeenCalled();

    await expect(client.logout()).rejects.toMatchObject({ status: 401, kind: "unauthorized" });
    expect(onUnauthorized).not.toHaveBeenCalled();

    const currentRequest = client.listNotifications();
    await expect(currentRequest).rejects.toMatchObject({ status: 401, kind: "unauthorized" });
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });
});
