import { workflowHandlers } from "../shared/workflowHandlers";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { RouterProvider } from "react-router";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { AppProviders } from "../../app/providers";
import { createAppRouter } from "../../app/router";
import { useAuth } from "../../features/auth/authContext";
import {
  ApiClientError,
  createApiClient,
  type NotificationPayload,
  type UserPayload,
} from "../../shared/api/client";
import { createAppQueryClient } from "../../shared/api/queries";

const server = setupServer(...workflowHandlers);

const ADMIN_USER: UserPayload = {
  id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  version: 2,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  display_name: "Демо-владелец сети ОПС",
  role_code: "network_owner",
  branch_ids: [],
  primary_branch_id: null,
  network_id: "11111111-1111-4111-8111-111111111111",
  region_ids: [],
  active: true,
};

const EMPLOYEE_USER: UserPayload = {
  id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  display_name: "Демо-сотрудник 01",
  role_code: "employee",
  branch_ids: ["bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"],
  primary_branch_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  network_id: null,
  region_ids: [],
  active: true,
};

const ADMIN_NOTIFICATION: NotificationPayload = {
  id: "11111111-1111-4111-8111-111111111111",
  version: 2,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  recipient_id: ADMIN_USER.id,
  task_id: "99999999-9999-4999-8999-999999999999",
  occurrence_date: "2026-11-25",
  kind: "overdue",
  read_at: null,
};

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
});

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});

afterEach(() => {
  server.resetHandlers();
  cleanup();
});

afterAll(() => {
  server.close();
});

function renderAppWithMemoryRouter(initialEntries: string[] = ["/"]) {
  const apiClient = createApiClient({ retryDelaysMs: [0, 0] });
  const queryClient = createAppQueryClient();
  const router = createAppRouter({ memoryInitialEntries: initialEntries });
  const view = render(
    <AppProviders apiClient={apiClient} queryClient={queryClient}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { ...view, queryClient, router };
}

describe("FE-01 authentication, role shell, notifications and cache isolation", () => {
  it("redirects unauthenticated user to /login, signs in as admin, marks notification read, logs out, and clears cache before employee login", async () => {
    let activeUser: UserPayload | null = null;
    let adminNotifications: NotificationPayload[] = [ADMIN_NOTIFICATION];
    const readAttempts: Array<{ ifMatch: string | null; key: string | null }> = [];

    server.use(
      http.get("/api/v1/health", () => {
        return HttpResponse.json({ status: "ok", is_demo: true });
      }),
      http.get("/api/v1/auth/me", () => {
        if (!activeUser) {
          return HttpResponse.json(
            {
              error: {
                code: "UNAUTHORIZED",
                message: "Требуется вход в систему.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000010",
              },
            },
            { status: 401 },
          );
        }
        return HttpResponse.json(activeUser, {
          headers: { ETag: `"${activeUser.version}"` },
        });
      }),
      http.get("/api/v1/auth/demo-users", () => {
        return HttpResponse.json({
          items: [
            {
              id: ADMIN_USER.id,
              display_name: ADMIN_USER.display_name,
              role_code: ADMIN_USER.role_code,
              scope_label: "Вся доступная сеть",
            },
            {
              id: EMPLOYEE_USER.id,
              display_name: EMPLOYEE_USER.display_name,
              role_code: EMPLOYEE_USER.role_code,
              scope_label: "170000 · Тверь",
            },
          ],
        });
      }),
      http.post("/api/v1/auth/demo-session", async ({ request }) => {
        const body = (await request.json()) as { user_id: string };
        activeUser = body.user_id === ADMIN_USER.id ? ADMIN_USER : EMPLOYEE_USER;
        return HttpResponse.json({
          user: activeUser,
          expires_at: "2026-11-25T17:00:00Z",
        });
      }),
      http.delete("/api/v1/auth/session", () => {
        activeUser = null;
        return new HttpResponse(null, { status: 204 });
      }),
      http.get("/api/v1/notifications", () => {
        if (!activeUser) {
          return HttpResponse.json(
            {
              error: {
                code: "UNAUTHORIZED",
                message: "Сессия истекла.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000011",
              },
            },
            { status: 401 },
          );
        }
        const items = activeUser.id === ADMIN_USER.id ? adminNotifications : [];
        return HttpResponse.json({
          items,
          total: items.length,
          limit: 20,
          offset: 0,
          revision: 1,
        });
      }),
      http.post("/api/v1/notifications/:id/read", ({ request }) => {
        readAttempts.push({
          ifMatch: request.headers.get("if-match"),
          key: request.headers.get("idempotency-key"),
        });
        if (readAttempts.length === 1) {
          return HttpResponse.json(
            {
              error: {
                code: "STORAGE_BUSY",
                message: "Повторите отметку уведомления.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000012",
              },
            },
            { status: 503 },
          );
        }
        adminNotifications = adminNotifications.map((item) => ({
          ...item,
          version: item.version + 1,
          read_at: "2026-11-25T09:10:00Z",
        }));
        return HttpResponse.json(adminNotifications[0], { headers: { ETag: '"3"' } });
      }),
    );

    const user = userEvent.setup();
    const { queryClient } = renderAppWithMemoryRouter(["/admin"]);

    expect(await screen.findByRole("heading", { name: "Вход в систему" })).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("ДЕМО-РЕЖИМ");
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);

    await user.click(await screen.findByRole("radio", { name: /Демо-владелец сети ОПС/i }));
    await user.click(screen.getByRole("button", { name: "Войти в систему" }));

    expect(await screen.findByRole("heading", { name: "Управление" })).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Основная навигация" });
    expect(within(nav).getByRole("link", { name: "Управление" })).toBeInTheDocument();

    const notifToggle = screen.getByRole("button", { name: /Уведомления/i });
    await waitFor(() => {
      expect(notifToggle).toHaveTextContent("1");
    });

    await user.click(notifToggle);
    const popover = screen.getByRole("region", { name: "Уведомления эксплуатации" });
    expect(within(popover).getByText("Просрочено")).toBeInTheDocument();

    await user.click(within(popover).getByRole("button", { name: "Отметить прочитанным" }));
    expect(await within(popover).findByText("Повторите отметку уведомления.")).toBeInTheDocument();

    await user.click(within(popover).getByRole("button", { name: "Отметить прочитанным" }));
    await waitFor(() => {
      expect(notifToggle).toHaveTextContent("0");
    });
    expect(readAttempts).toHaveLength(2);
    expect(readAttempts[0]?.ifMatch).toBe('"2"');
    expect(readAttempts[0]?.key).toBeTruthy();
    expect(readAttempts[1]?.key).toBe(readAttempts[0]?.key);

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("region", { name: "Уведомления эксплуатации" })).not.toBeInTheDocument();
    expect(notifToggle).toHaveFocus();

    const cachedBeforeLogout = queryClient.getQueryCache().getAll();
    expect(cachedBeforeLogout.length).toBeGreaterThan(0);

    await user.click(screen.getByRole("button", { name: "Выйти" }));
    expect(await screen.findByRole("heading", { name: "Вход в систему" })).toBeInTheDocument();

    const adminNotificationKeys = queryClient
      .getQueryCache()
      .getAll()
      .filter((q) => Array.isArray(q.queryKey) && q.queryKey[0] === ADMIN_USER.id);
    expect(adminNotificationKeys).toHaveLength(0);

    await user.click(await screen.findByRole("radio", { name: /Демо-сотрудник 01/i }));
    await user.click(screen.getByRole("button", { name: "Войти в систему" }));

    expect(await screen.findByText("Демо-сотрудник 01")).toBeInTheDocument();
    const empNav = screen.getByRole("navigation", { name: "Основная навигация" });
    expect(within(empNav).queryByRole("link", { name: "Управление" })).not.toBeInTheDocument();
  });

  it("handles session expiry (401) cleanly by clearing cache and redirecting to /login", async () => {
    let sessionAlive = true;

    server.use(
      http.get("/api/v1/health", () => {
        return HttpResponse.json({ status: "ok", is_demo: true });
      }),
      http.get("/api/v1/auth/me", () => {
        return HttpResponse.json(EMPLOYEE_USER, { headers: { ETag: '"1"' } });
      }),
      http.get("/api/v1/auth/demo-users", () => {
        return HttpResponse.json({
          items: [
            {
              id: EMPLOYEE_USER.id,
              display_name: EMPLOYEE_USER.display_name,
              role_code: EMPLOYEE_USER.role_code,
              scope_label: "170000 · Тверь",
            },
          ],
        });
      }),
      http.get("/api/v1/notifications", () => {
        if (!sessionAlive) {
          return HttpResponse.json(
            {
              error: {
                code: "UNAUTHORIZED",
                message: "Сессия истекла.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000020",
              },
            },
            { status: 401 },
          );
        }
        return HttpResponse.json({
          items: [ADMIN_NOTIFICATION],
          total: 1,
          limit: 20,
          offset: 0,
          revision: 1,
        });
      }),
      http.post("/api/v1/notifications/:id/read", () => {
        return HttpResponse.json(
          {
            error: {
              code: "UNAUTHORIZED",
              message: "Сессия истекла.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000021",
            },
          },
          { status: 401 },
        );
      }),
    );

    const user = userEvent.setup();
    const { queryClient } = renderAppWithMemoryRouter(["/branches"]);

    expect(await screen.findByRole("heading", { name: "Отделения" })).toBeInTheDocument();

    const notifButton = screen.getByRole("button", { name: /Уведомления/i });
    await waitFor(() => {
      expect(notifButton).toHaveTextContent("1");
    });

    sessionAlive = false;
    await user.click(notifButton);
    await user.click(screen.getByRole("button", { name: "Отметить прочитанным" }));

    expect(await screen.findByRole("heading", { name: "Вход в систему" })).toBeInTheDocument();
    expect(screen.getByText(/Сессия завершена или истекла/i)).toBeInTheDocument();

    const leftoverScopedQueries = queryClient
      .getQueryCache()
      .getAll()
      .filter((q) => Array.isArray(q.queryKey) && q.queryKey[0] === EMPLOYEE_USER.id);
    expect(leftoverScopedQueries).toHaveLength(0);
  });

  it("blocks non-admin direct navigation to /admin with friendly 403, handles mobile drawer and 404 fallback", async () => {
    server.use(
      http.get("/api/v1/health", () => {
        return HttpResponse.json({ status: "ok", is_demo: true });
      }),
      http.get("/api/v1/auth/me", () => {
        return HttpResponse.json(EMPLOYEE_USER, { headers: { ETag: '"1"' } });
      }),
      http.get("/api/v1/notifications", () => {
        return HttpResponse.json({
          items: [],
          total: 0,
          limit: 20,
          offset: 0,
          revision: 1,
        });
      }),
    );

    const user = userEvent.setup();
    renderAppWithMemoryRouter(["/admin"]);

    expect(await screen.findByText("Доступ запрещён · 403")).toBeInTheDocument();

    const menuButton = screen.getByRole("button", { name: "Открыть меню навигации" });
    expect(menuButton).toHaveAttribute("aria-expanded", "false");
    await user.click(menuButton);
    expect(menuButton).toHaveAttribute("aria-expanded", "true");
    await user.keyboard("{Escape}");
    expect(menuButton).toHaveAttribute("aria-expanded", "false");
    expect(menuButton).toHaveFocus();

    await user.click(screen.getByRole("link", { name: "Вернуться на главную" }));
    expect(await screen.findByRole("heading", { name: "Обзор" })).toBeInTheDocument();

    cleanup();
    renderAppWithMemoryRouter(["/rating"]);
    expect(await screen.findByText("Доступ запрещён · 403")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Рейтинг" })).not.toBeInTheDocument();

    cleanup();
    renderAppWithMemoryRouter(["/unknown-section"]);
    expect(await screen.findByText("Не найдено · 404")).toBeInTheDocument();
  });

  it("renders friendly empty and error states on DemoLoginPage when backend disables demo mode or returns empty list", async () => {
    let returnEmpty = false;
    server.use(
      http.get("/api/v1/health", () => {
        return HttpResponse.json({ status: "ok", is_demo: true });
      }),
      http.get("/api/v1/auth/me", () => {
        return HttpResponse.json(
          {
            error: {
              code: "UNAUTHORIZED",
              message: "Требуется вход в систему.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000030",
            },
          },
          { status: 401 },
        );
      }),
      http.get("/api/v1/auth/demo-users", () => {
        if (!returnEmpty) {
          return HttpResponse.json(
            {
              error: {
                code: "DEMO_DISABLED",
                message: "Демонстрационный вход отключён.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000031",
              },
            },
            { status: 403 },
          );
        }
        return HttpResponse.json({ items: [] });
      }),
    );

    renderAppWithMemoryRouter(["/login"]);
    expect(await screen.findByText("Доступ запрещён · 403")).toBeInTheDocument();
    expect(screen.getByText("Демонстрационный вход отключён.")).toBeInTheDocument();

    returnEmpty = true;
    cleanup();
    renderAppWithMemoryRouter(["/login"]);
    expect(await screen.findByText("Нет активных демо-пользователей")).toBeInTheDocument();
  });

  it("keeps authenticated session and visible error on logout 503/429 failure until 204 retry or 401 succeeds (F1)", async () => {
    let serverAuthenticated = true;
    let logoutBehavior: "fail-503" | "fail-429" | "succeed-204" | "expired-401" = "fail-503";

    server.use(
      http.get("/api/v1/health", () => {
        return HttpResponse.json({ status: "ok", is_demo: true });
      }),
      http.get("/api/v1/auth/me", () => {
        if (!serverAuthenticated) {
          return HttpResponse.json(
            {
              error: {
                code: "UNAUTHORIZED",
                message: "Требуется вход в систему.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000040",
              },
            },
            { status: 401 },
          );
        }
        return HttpResponse.json(ADMIN_USER, { headers: { ETag: '"2"' } });
      }),
      http.get("/api/v1/auth/demo-users", () => {
        return HttpResponse.json({
          items: [
            {
              id: ADMIN_USER.id,
              display_name: ADMIN_USER.display_name,
              role_code: ADMIN_USER.role_code,
              scope_label: "Вся доступная сеть",
            },
          ],
        });
      }),
      http.get("/api/v1/notifications", () => {
        return HttpResponse.json({
          items: [ADMIN_NOTIFICATION],
          total: 1,
          limit: 20,
          offset: 0,
          revision: 1,
        });
      }),
      http.delete("/api/v1/auth/session", () => {
        if (logoutBehavior === "fail-503") {
          return HttpResponse.json(
            {
              error: {
                code: "STORAGE_BUSY",
                message: "Хранилище временно занято.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000041",
              },
            },
            { status: 503 },
          );
        }
        if (logoutBehavior === "fail-429") {
          return HttpResponse.json(
            {
              error: {
                code: "RATE_LIMITED",
                message: "Слишком много запросов выхода.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000042",
              },
            },
            { status: 429, headers: { "Retry-After": "5" } },
          );
        }
        if (logoutBehavior === "expired-401") {
          serverAuthenticated = false;
          return HttpResponse.json(
            {
              error: {
                code: "UNAUTHORIZED",
                message: "Сессия уже истекла.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000043",
              },
            },
            { status: 401 },
          );
        }
        serverAuthenticated = false;
        return new HttpResponse(null, { status: 204 });
      }),
    );

    const user = userEvent.setup();
    const { queryClient } = renderAppWithMemoryRouter(["/branches"]);

    expect(await screen.findByRole("heading", { name: "Отделения" })).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Уведомления/i })).toHaveTextContent("1");
    });

    await user.click(screen.getByRole("button", { name: "Выйти" }));

    expect(await screen.findByText("Хранилище временно занято.")).toBeInTheDocument();
    expect(screen.getByText("Демо-владелец сети ОПС")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Отделения" })).toBeInTheDocument();
    expect(
      queryClient
        .getQueryCache()
        .getAll()
        .filter((q) => Array.isArray(q.queryKey) && q.queryKey[0] === ADMIN_USER.id)
        .map(q => q.queryKey[2]),
    ).toEqual(expect.arrayContaining(["notifications", "workflow-notifications", "telemetry-notifications"]));

    logoutBehavior = "fail-429";
    await user.click(screen.getByRole("button", { name: "Повторить выход" }));
    expect(await screen.findByText("Слишком много запросов выхода.")).toBeInTheDocument();
    expect(screen.getByText("Демо-владелец сети ОПС")).toBeInTheDocument();

    logoutBehavior = "succeed-204";
    await user.click(screen.getByRole("button", { name: "Повторить выход" }));
    expect(await screen.findByRole("heading", { name: "Вход в систему" })).toBeInTheDocument();
    expect(
      queryClient
        .getQueryCache()
        .getAll()
        .filter((q) => Array.isArray(q.queryKey) && q.queryKey[0] === ADMIN_USER.id),
    ).toHaveLength(0);

    cleanup();
    serverAuthenticated = true;
    logoutBehavior = "expired-401";
    const secondRun = renderAppWithMemoryRouter(["/branches"]);
    expect(await screen.findByRole("heading", { name: "Отделения" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Выйти" }));
    expect(await screen.findByRole("heading", { name: "Вход в систему" })).toBeInTheDocument();
    expect(
      secondRun.queryClient
        .getQueryCache()
        .getAll()
        .filter((q) => Array.isArray(q.queryKey) && q.queryKey[0] === ADMIN_USER.id),
    ).toHaveLength(0);
  });

  it("ignores stale bootstrap/refresh responses and late 401 from prior session after login or logout (F2)", async () => {
    function AuthLifecycleHarness() {
      const auth = useAuth();
      return (
        <div>
          <output data-testid="auth-status">{auth.status}</output>
          <output data-testid="auth-user">{auth.user?.id ?? "none"}</output>
          <button
            type="button"
            onClick={() => {
              void auth.login(EMPLOYEE_USER.id);
            }}
          >
            Войти B
          </button>
          <button
            type="button"
            onClick={() => {
              void auth.refreshUser();
            }}
          >
            Обновить профиль
          </button>
          <button
            type="button"
            onClick={() => {
              void auth.logout();
            }}
          >
            Выйти из теста
          </button>
          <button
            type="button"
            onClick={() => {
              void clientRef?.listNotifications().catch(() => {});
            }}
          >
            Запрос уведомлений
          </button>
        </div>
      );
    }

    let resolveBootstrap!: (value: { user: UserPayload; etag: string | null }) => void;
    const pendingBootstrap = new Promise<{ user: UserPayload; etag: string | null }>((resolve) => {
      resolveBootstrap = resolve;
    });

    let resolveRefresh!: (value: { user: UserPayload; etag: string | null }) => void;
    const pendingRefresh = new Promise<{ user: UserPayload; etag: string | null }>((resolve) => {
      resolveRefresh = resolve;
    });

    let releaseLateUnauthorized!: () => void;
    const lateUnauthorizedGate = new Promise<void>((resolve) => {
      releaseLateUnauthorized = resolve;
    });

    let notifRequestCount = 0;
    server.use(
      http.get("/api/v1/health", () => {
        return HttpResponse.json({ status: "ok", is_demo: true });
      }),
      http.post("/api/v1/auth/demo-session", () => {
        return HttpResponse.json({
          user: EMPLOYEE_USER,
          expires_at: "2026-11-25T17:00:00Z",
        });
      }),
      http.delete("/api/v1/auth/session", () => {
        return new HttpResponse(null, { status: 204 });
      }),
      http.get("/api/v1/notifications", async () => {
        notifRequestCount += 1;
        if (notifRequestCount === 1) {
          await lateUnauthorizedGate;
        }
        return HttpResponse.json(
          {
            error: {
              code: "UNAUTHORIZED",
              message: "Сессия истекла.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000050",
            },
          },
          { status: 401 },
        );
      }),
    );

    const apiClient = createApiClient({ retryDelaysMs: [0, 0] });
    const clientRef = apiClient;
    const queryClient = createAppQueryClient();
    const getCurrentUserSpy = vi
      .spyOn(apiClient, "getCurrentUser")
      .mockReturnValueOnce(pendingBootstrap)
      .mockReturnValueOnce(pendingRefresh);

    const user = userEvent.setup();
    render(
      <AppProviders apiClient={apiClient} queryClient={queryClient}>
        <AuthLifecycleHarness />
      </AppProviders>,
    );

    expect(screen.getByTestId("auth-status")).toHaveTextContent("loading");

    await user.click(screen.getByRole("button", { name: "Запрос уведомлений" }));
    await user.click(screen.getByRole("button", { name: "Войти B" }));

    await waitFor(() => {
      expect(screen.getByTestId("auth-status")).toHaveTextContent("authenticated");
      expect(screen.getByTestId("auth-user")).toHaveTextContent(EMPLOYEE_USER.id);
    });

    resolveBootstrap({ user: ADMIN_USER, etag: '"2"' });
    releaseLateUnauthorized();

    await waitFor(() => {
      expect(getCurrentUserSpy).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByTestId("auth-status")).toHaveTextContent("authenticated");
    expect(screen.getByTestId("auth-user")).toHaveTextContent(EMPLOYEE_USER.id);

    await user.click(screen.getByRole("button", { name: "Обновить профиль" }));
    await user.click(screen.getByRole("button", { name: "Выйти из теста" }));

    await waitFor(() => {
      expect(screen.getByTestId("auth-status")).toHaveTextContent("unauthenticated");
    });

    resolveRefresh({ user: ADMIN_USER, etag: '"2"' });
    await Promise.resolve();
    expect(screen.getByTestId("auth-status")).toHaveTextContent("unauthenticated");
    expect(screen.getByTestId("auth-user")).toHaveTextContent("none");

    await user.click(screen.getByRole("button", { name: "Войти B" }));
    await waitFor(() => {
      expect(screen.getByTestId("auth-status")).toHaveTextContent("authenticated");
      expect(screen.getByTestId("auth-user")).toHaveTextContent(EMPLOYEE_USER.id);
    });

    await user.click(screen.getByRole("button", { name: "Запрос уведомлений" }));
    await waitFor(() => {
      expect(screen.getByTestId("auth-status")).toHaveTextContent("unauthenticated");
      expect(screen.getByTestId("auth-user")).toHaveTextContent("none");
    });

    cleanup();
    let rejectStaleBootstrap!: (reason?: unknown) => void;
    const staleRejectedBootstrap = new Promise<{ user: UserPayload; etag: string | null }>(
      (_resolve, reject) => {
        rejectStaleBootstrap = reject;
      },
    );
    const secondClient = createApiClient({ retryDelaysMs: [0, 0] });
    vi.spyOn(secondClient, "getCurrentUser").mockReturnValueOnce(staleRejectedBootstrap);
    const secondQueryClient = createAppQueryClient();
    function SecondHarness() {
      const auth = useAuth();
      return (
        <div>
          <output data-testid="second-status">{auth.status}</output>
          <output data-testid="second-user">{auth.user?.id ?? "none"}</output>
          <output data-testid="second-notice">{auth.noticeMessage ?? ""}</output>
          <button
            type="button"
            onClick={() => {
              void auth.login(EMPLOYEE_USER.id);
            }}
          >
            Вход B2
          </button>
        </div>
      );
    }

    render(
      <AppProviders apiClient={secondClient} queryClient={secondQueryClient}>
        <SecondHarness />
      </AppProviders>,
    );
    await user.click(screen.getByRole("button", { name: "Вход B2" }));
    await waitFor(() => {
      expect(screen.getByTestId("second-user")).toHaveTextContent(EMPLOYEE_USER.id);
    });
    rejectStaleBootstrap(
      new ApiClientError({
        status: 401,
        kind: "unauthorized",
        code: "UNAUTHORIZED",
        message: "Старый 401",
      }),
    );
    await Promise.resolve();
    expect(screen.getByTestId("second-status")).toHaveTextContent("authenticated");
    expect(screen.getByTestId("second-user")).toHaveTextContent(EMPLOYEE_USER.id);
    expect(screen.getByTestId("second-notice")).toHaveTextContent("");
  });
});
