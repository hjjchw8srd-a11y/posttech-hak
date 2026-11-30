import { workflowHandlers } from "../shared/workflowHandlers";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { RouterProvider } from "react-router";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import { AppProviders } from "../../app/providers";
import { createAppRouter } from "../../app/router";
import type { BranchSchema, CustomFieldSchema, CustomValueSchema } from "../../features/branches/branchesApi";
import { MaintenancePage } from "../../features/maintenance/MaintenancePage";
import {
  getDayExclusiveEndIso,
  getMonthIsoRange,
  shiftMonth,
  type ContractorSchema,
  type MaintenanceLogSchema,
  type MaintenanceTypeSchema,
  type TaskSchema,
} from "../../features/maintenance/maintenanceApi";
import { createApiClient, type NotificationPayload, type UserPayload } from "../../shared/api/client";
import { createAppQueryClient } from "../../shared/api/queries";

const server = setupServer(...workflowHandlers);

function enforceLimit100(request: Request) {
  const url = new URL(request.url);
  const rawLimit = url.searchParams.get("limit");
  const rawOffset = url.searchParams.get("offset");
  const limit = rawLimit ? Number(rawLimit) : 50;
  const offset = rawOffset ? Number(rawOffset) : 0;
  if (!Number.isInteger(limit) || limit < 1 || limit > 100) {
    return {
      errorResponse: HttpResponse.json(
        {
          error: {
            code: "VALIDATION_ERROR",
            message: "Параметр limit не должен превышать 100.",
            details: [],
            request_id: "00000000-0000-4000-8000-000000000201",
          },
        },
        { status: 422 },
      ),
      limit,
      offset,
      url,
    };
  }
  return { errorResponse: null, limit, offset, url };
}

const BRANCH_1: BranchSchema = {
  id: "55555555-5555-4555-8555-555555555501",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  postal_code: "170000",
  settlement_id: "22222222-2222-4222-8222-222222222201",
  branch_type_id: "33333333-3333-4333-8333-333333333301",
  address: "г. Тверь, ул. Советская, д. 10",
  area_m2: "120",
  floors: 2,
  weekly_open_hours: "54",
  timezone: "Europe/Moscow",
  schedule: [],
  responsible_user_ids: [],
  heating_kind: "central",
  photo_ids: [],
};

const MAINT_TYPE_1: MaintenanceTypeSchema = {
  id: "44444444-4444-4444-8444-444444444411",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  code: "boiler_check",
  name: "Осмотр отопления",
  active: true,
  default_interval_days: 90,
};

const CONTRACTOR_1: ContractorSchema = {
  id: "33333333-3333-4333-8333-333333333311",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  name: "ООО ТеплоСервис",
  contact_label: "+7 4822 00-00-00",
};

const EMPLOYEE_USER: UserPayload = {
  id: "99999999-9999-4999-8999-999999999901",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  display_name: "Демо-сотрудник 01",
  role_code: "employee",
  branch_ids: [BRANCH_1.id],
  primary_branch_id: BRANCH_1.id,
  network_id: null,
  region_ids: [],
  active: true,
};

const MAINTENANCE_USER: UserPayload = {
  ...EMPLOYEE_USER,
  id: "99999999-9999-4999-8999-999999999902",
  display_name: "Демо-эксплуатация 01",
  role_code: "network_owner",
  branch_ids: [],
  primary_branch_id: null,
  network_id: "11111111-1111-4111-8111-111111111111",
  region_ids: ["11111111-1111-4111-8111-111111111101"],
};

const TASK_CUSTOM_FIELD: CustomFieldSchema = {
  id: "88888888-8888-4888-8888-888888888855",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  entity_type: "task",
  key: "permit_number",
  label: "Номер наряда",
  value_type: "text",
  required: true,
  active: true,
};

const TASK_ASSIGNED_TO_EMP: TaskSchema = {
  id: "11111111-1111-4111-8111-111111111121",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  branch_id: BRANCH_1.id,
  maintenance_type_id: MAINT_TYPE_1.id,
  title: "Проверка автоматики ИТП",
  assigned_user_id: EMPLOYEE_USER.id,
  contractor_id: CONTRACTOR_1.id,
  due_at: "2026-11-25T12:00:00Z",
  status: "planned",
  recurrence_days: null,
  series_id: null,
  occurrence_date: "2026-11-25",
};

const TASK_OTHER_USER: TaskSchema = {
  ...TASK_ASSIGNED_TO_EMP,
  id: "11111111-1111-4111-8111-111111111122",
  title: "Наладка вентиляции",
  assigned_user_id: MAINTENANCE_USER.id,
  contractor_id: null,
};

const NOTIF_1: NotificationPayload = {
  id: "22222222-2222-4222-8222-222222222231",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  recipient_id: EMPLOYEE_USER.id,
  task_id: TASK_ASSIGNED_TO_EMP.id,
  occurrence_date: "2026-11-25",
  kind: "overdue",
  read_at: null,
};

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
});

afterEach(() => {
  server.resetHandlers();
  cleanup();
});

afterAll(() => {
  server.close();
});

function renderMaintenanceApp(initialEntries: string[] = ["/maintenance"]) {
  const apiClient = createApiClient({ retryDelaysMs: [0, 0] });
  const queryClient = createAppQueryClient();
  const router = createAppRouter({
    pages: { maintenance: <MaintenancePage /> },
    memoryInitialEntries: initialEntries,
  });
  const view = render(
    <AppProviders apiClient={apiClient} queryClient={queryClient}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { ...view, queryClient, router };
}

describe("FE-03 MaintenancePage (calendar date-range API filters, custom values, completion & notifications)", () => {
  it("jumps to a task page and resets pagination after searching and selecting a branch", async () => {
    const branch2 = { ...BRANCH_1, id: "55555555-5555-4555-8555-555555555502", postal_code: "170002" };
    const tasks = Array.from({ length: 55 }, (_, index) => ({
      ...TASK_ASSIGNED_TO_EMP, id: `11111111-1111-4111-8111-${String(index + 1).padStart(12, "0")}`,
      title: `Проверочная работа ${index + 1}`, branch_id: index === 54 ? branch2.id : BRANCH_1.id,
    }));
    const requests: Array<{ branch: string | null; offset: number }> = [];
    const list = (items: unknown[]) => HttpResponse.json({ items, total: items.length, limit: 100, offset: 0, revision: 1 });
    server.use(
      http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
      http.get("/api/v1/auth/me", () => HttpResponse.json(MAINTENANCE_USER)),
      http.get("/api/v1/notifications", () => list([])),
      http.get("/api/v1/users", () => list([MAINTENANCE_USER, EMPLOYEE_USER])),
      http.get("/api/v1/branches", () => list([BRANCH_1, branch2])),
      http.get("/api/v1/catalogs/maintenance-types", () => list([])),
      http.get("/api/v1/catalogs/contractors", () => list([])),
      http.get("/api/v1/custom-fields", () => list([])),
      http.get("/api/v1/tasks", ({ request }) => {
        const check = enforceLimit100(request);
        const branch = check.url.searchParams.get("branch_id");
        requests.push({ branch, offset: check.offset });
        const filtered = tasks.filter(task => !branch || task.branch_id === branch);
        return HttpResponse.json({ items: filtered.slice(check.offset, check.offset + check.limit), total: filtered.length,
          limit: check.limit, offset: check.offset, revision: 1 });
      }),
    );
    const user = userEvent.setup();
    renderMaintenanceApp();
    await screen.findByText("Проверочная работа 1");
    await user.clear(screen.getByRole("spinbutton", { name: "Страница" }));
    await user.type(screen.getByRole("spinbutton", { name: "Страница" }), "2{Enter}");
    expect(await screen.findByText("Проверочная работа 55")).toBeVisible();
    expect(requests.at(-1)?.offset).toBe(50);
    await user.type(screen.getByLabelText("Отделение", { exact: true }), "170002");
    await user.click(screen.getByRole("option", { name: /170002/ }));
    await waitFor(() => expect(requests.at(-1)).toEqual({ branch: branch2.id, offset: 0 }));
    expect(await screen.findByText("Страница 1 из 1 (всего: 1)")).toBeVisible();
  });

  it("passes date-range API filters in calendar mode, creates task atomically with dynamic custom_values, and blocks double submit", async () => {
    let tasks: TaskSchema[] = [TASK_ASSIGNED_TO_EMP];
    const taskQueryRanges: Array<{ from: string | null; to: string | null }> = [];
    const createdTaskPayloads: Array<Record<string, unknown>> = [];

    server.use(
      http.get("/api/v1/users", () => HttpResponse.json({items: [EMPLOYEE_USER, MAINTENANCE_USER], total: 2, limit: 100, offset: 0, revision: 1})),
      http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
      http.get("/api/v1/auth/me", () =>
        HttpResponse.json(MAINTENANCE_USER, { headers: { ETag: '"1"' } }),
      ),
      http.get("/api/v1/notifications", () =>
        HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/branches", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: [BRANCH_1],
          total: 1,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/catalogs/maintenance-types", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: [MAINT_TYPE_1],
          total: 1,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/catalogs/contractors", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: [CONTRACTOR_1],
          total: 1,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/custom-fields", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: [TASK_CUSTOM_FIELD],
          total: 1,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/tasks", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        taskQueryRanges.push({
          from: check.url.searchParams.get("from"),
          to: check.url.searchParams.get("to"),
        });
        return HttpResponse.json({
          items: tasks,
          total: tasks.length,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.post("/api/v1/tasks", async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        createdTaskPayloads.push(body);
        await new Promise((resolve) => setTimeout(resolve, 40));
        const created: TaskSchema = {
          ...TASK_ASSIGNED_TO_EMP,
          id: "11111111-1111-4111-8111-111111111199",
          title: String(body.title),
        };
        tasks = [created, ...tasks];
        return HttpResponse.json(created, { status: 201 });
      }),
    );

    const user = userEvent.setup();
    const { queryClient, router } = renderMaintenanceApp(["/maintenance?month=2026-11"]);

    expect(await screen.findByText("Проверка автоматики ИТП")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Календарь/ }));
    await waitFor(() => {
      expect(taskQueryRanges).toContainEqual({
        from: "2026-11-01T00:00:00Z",
        to: "2026-12-01T00:00:00Z",
      });
    });

    await user.click(screen.getByRole("button", { name: "Следующий месяц" }));
    await waitFor(() => {
      expect(taskQueryRanges).toContainEqual({
        from: "2026-12-01T00:00:00Z",
        to: "2027-01-01T00:00:00Z",
      });
    });

    await user.click(screen.getByRole("button", { name: "Создать работу" }));
    await user.type(screen.getByLabelText("Наименование работы *"), "Сезонный осмотр");

    await user.click(screen.getByRole("button", { name: "Сохранить работу" }));
    expect(await screen.findByText("Обязательное поле.")).toBeInTheDocument();
    expect(createdTaskPayloads).toHaveLength(0);

    await user.type(screen.getByLabelText("Номер наряда *"), "Н-2026-1");
    const submitBtn = screen.getByRole("button", { name: "Сохранить работу" });
    await user.dblClick(submitBtn);

    await waitFor(() => expect(screen.queryByRole("button", { name: "Сохранить работу" })).not.toBeInTheDocument());
    await waitFor(() => expect(router.state.location.search).toContain("view=list"));
    await waitFor(() => expect(queryClient.getQueryCache().getAll().some(query => query.queryKey[2] === "tasks" && (query.queryKey[3] as { branch_id?: string })?.branch_id === BRANCH_1.id && query.state.status === "success")).toBe(true));
    await waitFor(() => expect(screen.getByText("Сезонный осмотр")).toBeVisible());
    expect(createdTaskPayloads).toHaveLength(1);
    expect(createdTaskPayloads[0]?.custom_values).toEqual([
      { definition_id: TASK_CUSTOM_FIELD.id, value: "Н-2026-1" },
    ]);
  });

  it("enforces employee completion permissions, logs completed task, saves task custom values, and marks notifications read", async () => {
    let tasks: TaskSchema[] = [TASK_ASSIGNED_TO_EMP, TASK_OTHER_USER];
    let logs: MaintenanceLogSchema[] = [];
    let notifications: NotificationPayload[] = [NOTIF_1];
    let taskValues: CustomValueSchema[] = [];
    const completeRequests: Array<{ ifMatch: string | null; key: string | null }> = [];

    server.use(
      http.get("/api/v1/users", () => HttpResponse.json({items: [EMPLOYEE_USER, MAINTENANCE_USER], total: 2, limit: 100, offset: 0, revision: 1})),
      http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
      http.get("/api/v1/auth/me", () =>
        HttpResponse.json(EMPLOYEE_USER, { headers: { ETag: '"1"' } }),
      ),
      http.get("/api/v1/notifications", () =>
        HttpResponse.json({
          items: notifications,
          total: notifications.length,
          limit: 20,
          offset: 0,
          revision: 1,
        }),
      ),
      http.post("/api/v1/notifications/:id/read", () => {
        notifications = [{ ...NOTIF_1, version: 2, read_at: "2026-11-26T12:05:00Z" }];
        return HttpResponse.json(notifications[0]);
      }),
      http.get("/api/v1/branches", () =>
        HttpResponse.json({ items: [BRANCH_1], total: 1, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/catalogs/maintenance-types", () =>
        HttpResponse.json({
          items: [MAINT_TYPE_1],
          total: 1,
          limit: 100,
          offset: 0,
          revision: 1,
        }),
      ),
      http.get("/api/v1/catalogs/contractors", () =>
        HttpResponse.json({
          items: [CONTRACTOR_1],
          total: 1,
          limit: 100,
          offset: 0,
          revision: 1,
        }),
      ),
      http.get("/api/v1/custom-fields", () =>
        HttpResponse.json({
          items: [TASK_CUSTOM_FIELD],
          total: 1,
          limit: 100,
          offset: 0,
          revision: 1,
        }),
      ),
      http.get("/api/v1/tasks", () =>
        HttpResponse.json({ items: tasks, total: tasks.length, limit: 50, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/tasks/:id/logs", () =>
        HttpResponse.json({ items: logs, total: logs.length, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/tasks/:id/custom-values", () =>
        HttpResponse.json({ values: taskValues }),
      ),
      http.post("/api/v1/tasks/:id/complete", async ({ request, params }) => {
        completeRequests.push({
          ifMatch: request.headers.get("if-match"),
          key: request.headers.get("idempotency-key"),
        });
        const body = (await request.json()) as {
          performed_at: string;
          outcome: string;
          note: string;
        };
        tasks = tasks.map((t) =>
          t.id === params.id ? { ...t, version: t.version + 1, status: "completed" } : t,
        );
        logs = [
          {
            id: "12121212-1212-4121-8121-121212121212",
            version: 1,
            created_at: body.performed_at,
            updated_at: body.performed_at,
            archived_at: null,
            task_id: String(params.id),
            performed_at: body.performed_at,
            author_user_id: EMPLOYEE_USER.id,
            note: body.note,
            outcome: body.outcome,
          },
        ];
        taskValues = [{ definition_id: TASK_CUSTOM_FIELD.id, value: "Н-1" }];
        const completed = tasks.find((t) => t.id === params.id)!;
        return HttpResponse.json(completed, { headers: { ETag: `"${completed.version}"` } });
      }),
    );

    const user = userEvent.setup();
    renderMaintenanceApp(["/maintenance"]);

    expect(await screen.findByText("Проверка автоматики ИТП")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Создать работу" })).not.toBeInTheDocument();

    const notifCard = screen.getByRole("region", { name: "Срочные напоминания ТО" });
    await user.click(within(notifCard).getByRole("button", { name: "Отметить прочитанным" }));
    await waitFor(() => {
      expect(screen.queryByRole("region", { name: "Срочные напоминания ТО" })).not.toBeInTheDocument();
    });

    const rows = screen.getAllByRole("row");
    const otherTaskRow = rows.find((r) => within(r).queryByText("Наладка вентиляции"))!;
    await user.click(within(otherTaskRow).getByRole("button", { name: "Открыть карточку" }));
    expect(screen.getByRole("heading", { name: "Карточка работы: Наладка вентиляции" })).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Завершить работу" })).not.toBeInTheDocument();

    const assignedRow = rows.find((r) => within(r).queryByText("Проверка автоматики ИТП"))!;
    await user.click(within(assignedRow).getByRole("button", { name: "Открыть карточку" }));

    await user.type(screen.getByLabelText("Описание выполненных работ *"), "Датчики откалиброваны");
    await user.click(screen.getByRole("button", { name: "Завершить работу" }));

    expect(await screen.findByText("Датчики откалиброваны")).toBeInTheDocument();
    expect(completeRequests[0]?.ifMatch).toBe('"1"');
    expect(completeRequests[0]?.key).toBeTruthy();
  });

  it("displays friendly 404 when maintenance tasks belong to foreign scope", async () => {
    server.use(
      http.get("/api/v1/users", () => HttpResponse.json({items: [EMPLOYEE_USER, MAINTENANCE_USER], total: 2, limit: 100, offset: 0, revision: 1})),
      http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
      http.get("/api/v1/auth/me", () =>
        HttpResponse.json(MAINTENANCE_USER, { headers: { ETag: '"1"' } }),
      ),
      http.get("/api/v1/notifications", () =>
        HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/branches", () =>
        HttpResponse.json({ items: [BRANCH_1], total: 1, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/catalogs/maintenance-types", () =>
        HttpResponse.json({ items: [MAINT_TYPE_1], total: 1, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/catalogs/contractors", () =>
        HttpResponse.json({ items: [CONTRACTOR_1], total: 1, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/custom-fields", () =>
        HttpResponse.json({ items: [], total: 0, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/tasks", () =>
        HttpResponse.json(
          {
            error: {
              code: "NOT_FOUND",
              message: "Отделение не найдено или недоступно.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000209",
            },
          },
          { status: 404 },
        ),
      ),
    );

    renderMaintenanceApp(["/maintenance?branch_id=00000000-0000-4000-8000-000000000999"]);
    expect(await screen.findByText("Не найдено · 404")).toBeInTheDocument();
  });

  it("computes exclusive next-month UTC bounds, includes last second of month, rejects invalid month, and states UTC timezone (R3)", async () => {
    expect(getMonthIsoRange("2026-11")).toEqual({
      from: "2026-11-01T00:00:00Z",
      to: "2026-12-01T00:00:00Z",
      timeZone: "UTC",
    });
    expect(getMonthIsoRange("2026-12")).toEqual({
      from: "2026-12-01T00:00:00Z",
      to: "2027-01-01T00:00:00Z",
      timeZone: "UTC",
    });
    expect(getMonthIsoRange("2024-02")).toEqual({
      from: "2024-02-01T00:00:00Z",
      to: "2024-03-01T00:00:00Z",
      timeZone: "UTC",
    });
    expect(getMonthIsoRange("2026-02")).toEqual({
      from: "2026-02-01T00:00:00Z",
      to: "2026-03-01T00:00:00Z",
      timeZone: "UTC",
    });
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
    expect(getDayExclusiveEndIso("2026-11-30")).toBe("2026-12-01T00:00:00Z");
    expect(() => getMonthIsoRange("2026-13")).toThrow();
    expect(() => getMonthIsoRange("invalid")).toThrow();
    expect(() => shiftMonth("2026-00", 1)).toThrow();
    expect(() => getDayExclusiveEndIso("2026-02-29")).toThrow();

    const taskLastSecondNov: TaskSchema = {
      ...TASK_ASSIGNED_TO_EMP,
      id: "11111111-1111-4111-8111-111111111131",
      title: "Работа в последнюю секунду ноября",
      due_at: "2026-11-30T23:59:59.999Z",
      occurrence_date: "2026-11-30",
    };

    const taskDecMidnight: TaskSchema = {
      ...TASK_ASSIGNED_TO_EMP,
      id: "11111111-1111-4111-8111-111111111132",
      title: "Работа ровно в полночь декабря",
      due_at: "2026-12-01T00:00:00Z",
      occurrence_date: "2026-12-01",
    };

    const allTasks = [taskLastSecondNov, taskDecMidnight];
    const requestedRanges: Array<{ from: string | null; to: string | null }> = [];

    server.use(
      http.get("/api/v1/users", () => HttpResponse.json({items: [EMPLOYEE_USER, MAINTENANCE_USER], total: 2, limit: 100, offset: 0, revision: 1})),
      http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
      http.get("/api/v1/auth/me", () =>
        HttpResponse.json(MAINTENANCE_USER, { headers: { ETag: '"1"' } }),
      ),
      http.get("/api/v1/notifications", () =>
        HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/branches", () =>
        HttpResponse.json({ items: [BRANCH_1], total: 1, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/catalogs/maintenance-types", () =>
        HttpResponse.json({ items: [MAINT_TYPE_1], total: 1, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/catalogs/contractors", () =>
        HttpResponse.json({ items: [CONTRACTOR_1], total: 1, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/custom-fields", () =>
        HttpResponse.json({ items: [], total: 0, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/tasks", ({ request }) => {
        const url = new URL(request.url);
        const from = url.searchParams.get("from");
        const to = url.searchParams.get("to");
        requestedRanges.push({ from, to });
        const fromMs = from ? Date.parse(from) : -Infinity;
        const toMs = to ? Date.parse(to) : Infinity;
        const filtered = allTasks.filter((t) => {
          const dueMs = Date.parse(t.due_at);
          return dueMs >= fromMs && dueMs < toMs;
        });
        return HttpResponse.json({
          items: filtered,
          total: filtered.length,
          limit: 50,
          offset: 0,
          revision: 1,
        });
      }),
    );

    const user = userEvent.setup();
    renderMaintenanceApp(["/maintenance?view=calendar&month=2026-11"]);

    expect(await screen.findByText(/Работа в последнюю секунду ноября/)).toBeInTheDocument();
    expect(screen.queryByText(/Работа ровно в полночь декабря/)).not.toBeInTheDocument();
    expect(screen.getByText("Месяц календаря (UTC): 2026-11")).toBeInTheDocument();
    expect(screen.getByText(/применяются в часовом поясе UTC/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Следующий месяц" }));
    expect(await screen.findByText(/Работа ровно в полночь декабря/)).toBeInTheDocument();
    expect(screen.queryByText(/Работа в последнюю секунду ноября/)).not.toBeInTheDocument();

    cleanup();
    requestedRanges.length = 0;

    renderMaintenanceApp(["/maintenance?view=calendar&month=2026-13"]);
    expect(await screen.findByRole("alert")).toHaveTextContent(/Некорректный месяц календаря/);
    expect(requestedRanges).toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Сбросить период" }));
    expect(await screen.findByText(/Работа в последнюю секунду ноября/)).toBeInTheDocument();
    expect(requestedRanges).toContainEqual({
      from: "2026-11-01T00:00:00Z",
      to: "2026-12-01T00:00:00Z",
    });
  });
});
