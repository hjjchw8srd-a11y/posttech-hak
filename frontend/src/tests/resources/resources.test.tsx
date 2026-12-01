import { workflowHandlers } from "../shared/workflowHandlers";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { RouterProvider } from "react-router";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { AppProviders } from "../../app/providers";
import { createAppRouter } from "../../app/router";
import type { BranchSchema } from "../../features/branches/branchesApi";
import { ResourcesPage } from "../../features/resources/ResourcesPage";
import type {
  ImportPreviewSchema,
  MeterSchema,
  ReadingSchema,
  ResourceTypeSchema,
  TariffSchema,
  VisitorSchema,
} from "../../features/resources/resourcesApi";
import { createApiClient, type UserPayload } from "../../shared/api/client";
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
            request_id: "00000000-0000-4000-8000-000000000101",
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

const RESOURCE_ELEC: ResourceTypeSchema = {
  id: "44444444-4444-4444-8444-444444444401",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  code: "electricity",
  name: "Электроэнергия",
  unit: "kwh",
  unit_label: "кВт·ч",
  analytic_kind: "electricity",
  active: true,
};

const METER_1: MeterSchema = {
  id: "66666666-6666-4666-8666-666666666601",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  branch_id: BRANCH_1.id,
  resource_type_id: RESOURCE_ELEC.id,
  serial_number: "EL-001",
  multiplier: "1",
  installed_at: "2025-11-01T00:00:00Z",
  retired_at: null,
  initial_value: "1000",
  replacement_of_id: null,
  equipment_id: null,
};

const READING_1: ReadingSchema = {
  id: "77777777-7777-4777-8777-777777777701",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  meter_id: METER_1.id,
  measured_at: "2026-10-31T21:00:00Z",
  value: "12345.6789",
  source: "manual",
  quality: "actual",
};

const TARIFF_1: TariffSchema = {
  id: "88888888-8888-4888-8888-888888888801",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  branch_id: BRANCH_1.id,
  resource_type_id: RESOURCE_ELEC.id,
  valid_from: "2026-01-01T00:00:00Z",
  valid_to: null,
  price_per_unit: "6.45",
  currency: "RUB",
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

function renderResourcesApp(initialEntries: string[] = ["/readings"], queryClient = createAppQueryClient()) {
  const apiClient = createApiClient({ retryDelaysMs: [0, 0] });
  const router = createAppRouter({
    pages: { readings: <ResourcesPage /> },
    memoryInitialEntries: initialEntries,
  });
  const view = render(
    <AppProviders apiClient={apiClient} queryClient={queryClient}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { ...view, router };
}

describe("FE-03 ResourcesPage (meters, readings, tariffs, visitors, import)", () => {
  it("renders string Decimal values, prevents employee from editing tariffs/meters, and creates manual reading & visitor count", async () => {
    let readings: ReadingSchema[] = [READING_1];
    let visitors: VisitorSchema[] = [];

    server.use(
      http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
      http.get("/api/v1/auth/me", () =>
        HttpResponse.json(EMPLOYEE_USER, { headers: { ETag: '"1"' } }),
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
      http.get("/api/v1/catalogs/resource-types", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: [RESOURCE_ELEC],
          total: 1,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/meters", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: [METER_1],
          total: 1,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/readings", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: readings.slice(check.offset, check.offset + check.limit),
          total: readings.length,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.post("/api/v1/readings", async ({ request }) => {
        const body = (await request.json()) as {
          meter_id: string;
          measured_at: string;
          value: string;
          source: "manual";
          quality: "actual" | "estimated";
        };
        const created: ReadingSchema = {
          id: "77777777-7777-4777-8777-777777777799",
          version: 1,
          created_at: "2026-11-25T09:00:00Z",
          updated_at: "2026-11-25T09:00:00Z",
          archived_at: null,
          ...body,
        };
        readings = [created, ...readings];
        return HttpResponse.json(created, { status: 201, headers: { ETag: '"1"' } });
      }),
      http.get("/api/v1/tariffs", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: [TARIFF_1],
          total: 1,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/visitors", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: visitors,
          total: visitors.length,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.post("/api/v1/visitors", async ({ request }) => {
        const body = (await request.json()) as {
          branch_id: string;
          month: string;
          visitors: number;
        };
        const created: VisitorSchema = {
          id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaa01",
          version: 1,
          created_at: "2026-11-25T09:00:00Z",
          updated_at: "2026-11-25T09:00:00Z",
          archived_at: null,
          ...body,
        };
        visitors = [created];
        return HttpResponse.json(created, { status: 201 });
      }),
    );

    const user = userEvent.setup();
    const queryClient = createAppQueryClient();
    const { router } = renderResourcesApp(["/readings?month=2026-10"], queryClient);

    expect(await screen.findByText("12345.6789 кВт·ч")).toBeInTheDocument();
    const dashboardKey = [EMPLOYEE_USER.id, EMPLOYEE_USER.version, "analytics-dashboard", { month: "2026-11" }];
    queryClient.setQueryData(dashboardKey, { total_cost_rub: "100" });
    expect(screen.queryByRole("button", { name: "Добавить прибор" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Ввести показание" }));
    await user.type(screen.getByLabelText("Показание *"), "12500.25");
    await user.click(screen.getByRole("button", { name: "Сохранить показание" }));
    expect(await screen.findByText("12500.25 кВт·ч")).toBeInTheDocument();
    expect(queryClient.getQueryState(dashboardKey)?.isInvalidated).toBe(true);
    queryClient.setQueryData(dashboardKey, { total_cost_rub: "100" });

    await user.click(screen.getByRole("tab", { name: "Тарифы" }));
    expect(await screen.findByText("6.45 RUB")).toBeInTheDocument();
    expect(router.state.location.search).toContain("tab=tariffs");
    expect(router.state.location.search).toContain("month=2026-10");
    expect(screen.queryByRole("button", { name: "Добавить тариф" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Изменить тариф" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Посещаемость" }));
    await user.click(await screen.findByRole("button", { name: "Добавить посещаемость" }));
    await user.type(screen.getByLabelText("Количество посетителей *"), "4200");
    await user.click(screen.getByRole("button", { name: "Сохранить посещаемость" }));
    expect(await screen.findByText("4200")).toBeInTheDocument();
    await router.navigate(-1);
    await waitFor(() => expect(screen.getByRole("tab", { name: "Тарифы" })).toHaveAttribute("aria-selected", "true"));
    expect(queryClient.getQueryState(dashboardKey)?.isInvalidated).toBe(true);
  });

  it("blocks commit when preview has errors, reuses Idempotency-Key on commit retry, handles 409 expired preview, and updates readings", async () => {
    const seenCommitKeys: string[] = [];
    let commitCallCount = 0;
    let returnInvalidPreview = true;
    let simulateExpired409 = false;

    const invalidPreview: ImportPreviewSchema = {
      id: "cccccccc-cccc-4ccc-8ccc-ccccccccccc1",
      version: 1,
      expires_at: "2026-11-26T13:00:00Z",
      valid_count: 0,
      errors: [
        {
          row: 2,
          field: "value",
          code: "INVALID_VALUE",
          message: "Показание меньше предыдущего.",
        },
      ],
      rows: [],
      state: "validated",
    };

    const validPreview: ImportPreviewSchema = {
      id: "cccccccc-cccc-4ccc-8ccc-ccccccccccc2",
      version: 1,
      expires_at: "2026-11-26T13:00:00Z",
      valid_count: 1,
      errors: [],
      rows: [
        {
          meter_id: METER_1.id,
          measured_at: "2026-11-25T09:00:00Z",
          value: "12600",
          source: "import",
          quality: "actual",
        },
      ],
      state: "validated",
    };

    server.use(
      http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
      http.get("/api/v1/auth/me", () =>
        HttpResponse.json(EMPLOYEE_USER, { headers: { ETag: '"1"' } }),
      ),
      http.get("/api/v1/notifications", () =>
        HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/branches", () =>
        HttpResponse.json({ items: [BRANCH_1], total: 1, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/catalogs/resource-types", () =>
        HttpResponse.json({
          items: [RESOURCE_ELEC],
          total: 1,
          limit: 100,
          offset: 0,
          revision: 1,
        }),
      ),
      http.get("/api/v1/meters", () =>
        HttpResponse.json({ items: [METER_1], total: 1, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/readings", () =>
        HttpResponse.json({
          items: [READING_1],
          total: 1,
          limit: 25,
          offset: 0,
          revision: 1,
        }),
      ),
      http.post("/api/v1/imports/readings/preview", () => {
        if (returnInvalidPreview) {
          return HttpResponse.json(invalidPreview, { status: 201, headers: { ETag: '"1"' } });
        }
        return HttpResponse.json(validPreview, { status: 201, headers: { ETag: '"1"' } });
      }),
      http.post("/api/v1/imports/:id/commit", ({ request }) => {
        commitCallCount += 1;
        seenCommitKeys.push(request.headers.get("idempotency-key") ?? "");
        if (simulateExpired409) {
          return HttpResponse.json(
            {
              error: {
                code: "PREVIEW_EXPIRED",
                message: "Срок действия предпросмотра истёк.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000105",
              },
            },
            { status: 409 },
          );
        }
        if (commitCallCount === 1) {
          return HttpResponse.json(
            {
              error: {
                code: "STORAGE_BUSY",
                message: "Повторите подтверждение импорта.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000106",
              },
            },
            { status: 503 },
          );
        }
        return HttpResponse.json({
          import_id: validPreview.id,
          created_count: 1,
          revision: 2,
        });
      }),
    );

    const user = userEvent.setup();
    renderResourcesApp(["/readings"]);

    await user.click(await screen.findByRole("tab", { name: "Импорт показаний" }));

    const fileInput = screen.getByLabelText("Файл показаний (.csv, .xlsx)");
    await user.upload(fileInput, new File(["bad"], "bad.csv", { type: "text/csv" }));
    await user.click(screen.getByRole("button", { name: "Проверить файл" }));

    expect(await screen.findByText("Показание меньше предыдущего.")).toBeInTheDocument();
    const commitBtnBad = screen.getByRole("button", { name: "Подтвердить импорт" });
    expect(commitBtnBad).toBeDisabled();
    expect(commitCallCount).toBe(0);

    returnInvalidPreview = false;
    await user.upload(fileInput, new File(["ok"], "ok.csv", { type: "text/csv" }));
    await user.click(screen.getByRole("button", { name: "Проверить файл" }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Подтвердить импорт" })).toBeEnabled();
    });

    await user.click(screen.getByRole("button", { name: "Подтвердить импорт" }));
    expect(await screen.findByText("Повторите подтверждение импорта.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Подтвердить импорт" }));
    expect(
      await screen.findByText(/Импорт завершён · загружено записей: 1/),
    ).toBeInTheDocument();
    expect(seenCommitKeys).toHaveLength(2);
    expect(seenCommitKeys[1]).toBe(seenCommitKeys[0]);

    simulateExpired409 = true;
    await user.upload(fileInput, new File(["expired"], "exp.csv", { type: "text/csv" }));
    await user.click(screen.getByRole("button", { name: "Проверить файл" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Подтвердить импорт" })).toBeEnabled();
    });
    await user.click(screen.getByRole("button", { name: "Подтвердить импорт" }));
    expect(await screen.findByText(/Срок действия предпросмотра истёк/)).toBeInTheDocument();
  });

  it("allows maintenance to create tariff with Idempotency-Key and surfaces foreign 404 errors", async () => {
    const tariffKeys: string[] = [];

    server.use(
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
      http.get("/api/v1/catalogs/resource-types", () =>
        HttpResponse.json({
          items: [RESOURCE_ELEC],
          total: 1,
          limit: 100,
          offset: 0,
          revision: 1,
        }),
      ),
      http.get("/api/v1/meters", () =>
        HttpResponse.json({ items: [METER_1], total: 1, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/readings", () =>
        HttpResponse.json(
          {
            error: {
              code: "NOT_FOUND",
              message: "Отделение не найдено или недоступно.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000109",
            },
          },
          { status: 404 },
        ),
      ),
      http.get("/api/v1/tariffs", () =>
        HttpResponse.json({
          items: [TARIFF_1],
          total: 1,
          limit: 50,
          offset: 0,
          revision: 1,
        }),
      ),
      http.post("/api/v1/tariffs", async ({ request }) => {
        tariffKeys.push(request.headers.get("idempotency-key") ?? "");
        const body = (await request.json()) as {
          branch_id: string;
          resource_type_id: string;
          valid_from: string;
          valid_to: string | null;
          price_per_unit: string;
          currency: "RUB";
        };
        return HttpResponse.json(
          {
            ...TARIFF_1,
            id: "88888888-8888-4888-8888-888888888899",
            price_per_unit: body.price_per_unit,
          },
          { status: 201 },
        );
      }),
    );

    const user = userEvent.setup();
    renderResourcesApp(["/readings"]);

    expect(await screen.findByText("Не найдено · 404")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Тарифы" }));
    await user.click(await screen.findByRole("button", { name: "Добавить тариф" }));
    await user.type(screen.getByLabelText("Ставка, RUB *"), "7.10");
    await user.click(screen.getByRole("button", { name: "Создать тариф" }));

    await waitFor(() => {
      expect(tariffKeys).toHaveLength(1);
    });
    expect(within(screen.getByRole("table")).getByText("6.45 RUB")).toBeInTheDocument();
  });

  it("paginates tariffs and visitors beyond 50 records without truncation and resets page on branch filter change (R1)", async () => {
    const branch2: BranchSchema = {
      ...BRANCH_1,
      id: "55555555-5555-4555-8555-555555555502",
      postal_code: "170002",
      address: "г. Тверь, ул. Ленина, д. 20",
    };

    const allMeters = Array.from({ length: 105 }, (_, index) => ({
      ...METER_1, id: `66666666-6666-4666-8666-${String(index + 1).padStart(12, "0")}`, serial_number: `EL-${index + 1}`,
    }));
    const gas = { ...RESOURCE_ELEC, id: "44444444-4444-4444-8444-444444444402", code: "gas", name: "Газ" };
    const tariffSearches: Array<{ q: string | null; resource: string | null }> = [];
    const readingOffsets: number[] = [];
    const allTariffs: TariffSchema[] = Array.from({ length: 55 }, (_, idx) => {
      const num = idx + 1;
      return {
        ...TARIFF_1,
        id: `88888888-8888-4888-8888-${String(num).padStart(12, "0")}`,
        branch_id: num <= 53 ? BRANCH_1.id : branch2.id,
        price_per_unit: `${10 + num}.55`,
        resource_type_id: num === 55 ? gas.id : RESOURCE_ELEC.id,
      };
    });

    const allVisitors: VisitorSchema[] = Array.from({ length: 55 }, (_, idx) => {
      const num = idx + 1;
      return {
        id: `aaaaaaaa-aaaa-4aaa-8aaa-${String(num).padStart(12, "0")}`,
        version: 1,
        created_at: "2026-11-25T09:00:00Z",
        updated_at: "2026-11-25T09:00:00Z",
        archived_at: null,
        branch_id: num <= 53 ? BRANCH_1.id : branch2.id,
        month: "2026-11",
        visitors: 5000 + num,
      };
    });

    const tariffRequests: Array<{ branchId: string | null; offset: number; limit: number }> = [];
    const visitorRequests: Array<{ branchId: string | null; offset: number; limit: number }> = [];

    server.use(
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
          items: [BRANCH_1, branch2],
          total: 2,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/catalogs/resource-types", () =>
        HttpResponse.json({
          items: [RESOURCE_ELEC, gas],
          total: 2,
          limit: 100,
          offset: 0,
          revision: 1,
        }),
      ),
      http.get("/api/v1/meters", ({ request }) => {
        const check = enforceLimit100(request);
        return HttpResponse.json({ items: allMeters.slice(check.offset, check.offset + check.limit), total: allMeters.length, limit: check.limit, offset: check.offset, revision: 1 });
      }),
      http.get("/api/v1/readings", ({ request }) => {
        const check = enforceLimit100(request);
        readingOffsets.push(check.offset);
        return HttpResponse.json({ items: [{ ...READING_1, id: String(check.offset) }], total: 55, limit: check.limit, offset: check.offset, revision: 1 });
      }),
      http.get("/api/v1/tariffs", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        const branchFilter = check.url.searchParams.get("branch_id");
        tariffRequests.push({ branchId: branchFilter, offset: check.offset, limit: check.limit });
        const q = check.url.searchParams.get("q");
        const resource = check.url.searchParams.get("resource_id");
        tariffSearches.push({ q, resource });
        const filtered = allTariffs.filter(t => (!branchFilter || t.branch_id === branchFilter)
          && (!q || t.price_per_unit.includes(q)) && (!resource || t.resource_type_id === resource));
        return HttpResponse.json({
          items: filtered.slice(check.offset, check.offset + check.limit),
          total: filtered.length,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/visitors", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        const branchFilter = check.url.searchParams.get("branch_id");
        visitorRequests.push({ branchId: branchFilter, offset: check.offset, limit: check.limit });
        const filtered = branchFilter
          ? allVisitors.filter((v) => v.branch_id === branchFilter)
          : allVisitors;
        return HttpResponse.json({
          items: filtered.slice(check.offset, check.offset + check.limit),
          total: filtered.length,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
    );

    const user = userEvent.setup();
    renderResourcesApp(["/readings"]);

    const metersRegion = await screen.findByRole("region", { name: "Приборы учёта (105)" });
    expect(within(metersRegion).queryByText("EL-105")).not.toBeInTheDocument();
    await user.clear(within(metersRegion).getByRole("spinbutton"));
    await user.type(within(metersRegion).getByRole("spinbutton"), "3");
    await user.click(within(metersRegion).getByRole("button", { name: "Перейти" }));
    expect(within(metersRegion).getByText("EL-105")).toBeVisible();
    await user.type(screen.getByLabelText("Поиск прибора по номеру, ресурсу или отделению"), "EL-104");
    expect(await screen.findByText("Приборы учёта (1)")).toBeInTheDocument();
    expect(within(metersRegion).getByText("EL-104")).toBeVisible();
    expect(within(metersRegion).getByText("Страница 1 из 1 (всего: 1)")).toBeInTheDocument();
    const readingsRegion = screen.getByRole("region", { name: "Показания приборов (55)" });
    await user.clear(within(readingsRegion).getByRole("spinbutton"));
    await user.type(within(readingsRegion).getByRole("spinbutton"), "2{Enter}");
    await waitFor(() => expect(readingOffsets.at(-1)).toBe(25));
    await user.type(screen.getByLabelText("Прибор учёта", { exact: true }), "EL-105");
    await user.click(screen.getByRole("option", { name: /EL-105/ }));
    await waitFor(() => expect(readingOffsets.at(-1)).toBe(0));
    await user.click(screen.getByRole("tab", { name: "Тарифы" }));
    expect(await screen.findByText("Тарифы на ресурсы (55)")).toBeInTheDocument();
    expect(screen.getByText("Страница 1 из 2 (всего: 55)")).toBeInTheDocument();
    expect(screen.queryByText("65.55 RUB")).not.toBeInTheDocument();

    await user.clear(screen.getByRole("spinbutton"));
    await user.type(screen.getByRole("spinbutton"), "2{Enter}");
    expect(await screen.findByText("65.55 RUB")).toBeInTheDocument();
    expect(screen.getByText("Страница 2 из 2 (всего: 55)")).toBeInTheDocument();
    const lastTariffRow = screen.getByText("65.55 RUB").closest("tr")!;
    expect(within(lastTariffRow).getByRole("button", { name: "Изменить тариф" })).toBeEnabled();

    await user.type(screen.getByLabelText("Поиск тарифа по ресурсу или ставке"), "65.55");
    await user.click(screen.getByRole("button", { name: "Применить" }));
    expect(await screen.findByText("Тарифы на ресурсы (1)")).toBeInTheDocument();
    expect(tariffSearches.at(-1)?.q).toBe("65.55");
    expect(screen.getByText("Страница 1 из 1 (всего: 1)")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Ресурс тарифа"), "Электро");
    await user.click(screen.getByRole("option", { name: "Электроэнергия" }));
    expect(await screen.findByText("Тарифы не найдены")).toBeInTheDocument();
    expect(tariffSearches.at(-1)?.resource).toBe(RESOURCE_ELEC.id);
    await user.click(screen.getByRole("button", { name: "Сбросить" }));
    expect(await screen.findByText("Тарифы на ресурсы (55)")).toBeInTheDocument();

    await user.click(screen.getByLabelText("Отделение", { exact: true }));
    await user.type(screen.getByLabelText("Отделение", { exact: true }), "170002");
    await user.click(screen.getByRole("option", { name: /170002/ }));
    expect(await screen.findByText("Тарифы на ресурсы (2)")).toBeInTheDocument();
    expect(tariffRequests[tariffRequests.length - 1]).toEqual({
      branchId: branch2.id,
      offset: 0,
      limit: 50,
    });

    await user.click(screen.getByLabelText("Отделение", { exact: true }));
    await user.click(screen.getByRole("option", { name: "Все доступные отделения" }));
    await user.click(screen.getByRole("tab", { name: "Посещаемость" }));
    expect(await screen.findByText("Посещаемость отделений (55)")).toBeInTheDocument();
    expect(screen.getByText("Страница 1 из 2 (всего: 55)")).toBeInTheDocument();
    expect(screen.queryByText("5055")).not.toBeInTheDocument();

    await user.clear(screen.getByRole("spinbutton"));
    await user.type(screen.getByRole("spinbutton"), "2{Enter}");
    expect(await screen.findByText("5055")).toBeInTheDocument();
    expect(screen.getByText("Страница 2 из 2 (всего: 55)")).toBeInTheDocument();
    const lastVisitorRow = screen.getByText("5055").closest("tr")!;
    expect(within(lastVisitorRow).queryByRole("button", { name: "Изменить" })).not.toBeInTheDocument();

    await user.click(screen.getByLabelText("Отделение", { exact: true }));
    await user.type(screen.getByLabelText("Отделение", { exact: true }), "170002");
    await user.click(screen.getByRole("option", { name: /170002/ }));
    expect(await screen.findByText("Посещаемость отделений (2)")).toBeInTheDocument();
    expect(visitorRequests[visitorRequests.length - 1]).toEqual({
      branchId: branch2.id,
      offset: 0,
      limit: 50,
    });
  });

  it("ignores/aborts stale preview A after selecting B and isolates in-flight commit A from preview B (R2)", async () => {
    const createDeferred = <T,>() => {
      let resolve!: (value: T) => void;
      const promise = new Promise<T>((res) => {
        resolve = res;
      });
      return { promise, resolve };
    };

    const previewADeferred = createDeferred<Response>();
    const commitADeferred = createDeferred<Response>();
    let aSignalAborted = false;
    const observedPreviewFiles: string[] = [];
    const previewKeys: Array<string | null> = [];
    const committedRequests: Array<{ previewId: string; key: string | null }> = [];

    const originalFetch = globalThis.fetch.bind(globalThis);
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation((input, init) => {
        if (
          typeof input === "string" &&
          input.endsWith("/api/v1/imports/readings/preview") &&
          init?.body instanceof FormData
        ) {
          const entry = init.body.get("file");
          if (entry instanceof File) {
            observedPreviewFiles.push(entry.name);
          }
        }
        return originalFetch(input, init);
      });

    const previewA: ImportPreviewSchema = {
      id: "cccccccc-cccc-4ccc-8ccc-aaaaaaaaaaa1",
      version: 1,
      expires_at: "2026-11-26T13:00:00Z",
      valid_count: 2,
      errors: [],
      rows: [
        {
          meter_id: METER_1.id,
          measured_at: "2026-11-25T08:00:00Z",
          value: "11111",
          source: "import",
          quality: "actual",
        },
      ],
      state: "validated",
    };

    const previewB: ImportPreviewSchema = {
      id: "cccccccc-cccc-4ccc-8ccc-bbbbbbbbbbb2",
      version: 1,
      expires_at: "2026-11-26T13:00:00Z",
      valid_count: 3,
      errors: [],
      rows: [
        {
          meter_id: METER_1.id,
          measured_at: "2026-11-25T10:00:00Z",
          value: "22222",
          source: "import",
          quality: "actual",
        },
      ],
      state: "validated",
    };

    try {
      server.use(
        http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
        http.get("/api/v1/auth/me", () =>
          HttpResponse.json(EMPLOYEE_USER, { headers: { ETag: '"1"' } }),
        ),
        http.get("/api/v1/notifications", () =>
          HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, revision: 1 }),
        ),
        http.get("/api/v1/branches", () =>
          HttpResponse.json({ items: [BRANCH_1], total: 1, limit: 100, offset: 0, revision: 1 }),
        ),
        http.get("/api/v1/catalogs/resource-types", () =>
          HttpResponse.json({
            items: [RESOURCE_ELEC],
            total: 1,
            limit: 100,
            offset: 0,
            revision: 1,
          }),
        ),
        http.get("/api/v1/meters", () =>
          HttpResponse.json({ items: [METER_1], total: 1, limit: 100, offset: 0, revision: 1 }),
        ),
        http.get("/api/v1/readings", () =>
          HttpResponse.json({
            items: [READING_1],
            total: 1,
            limit: 25,
            offset: 0,
            revision: 1,
          }),
        ),
        http.post("/api/v1/imports/readings/preview", ({ request }) => {
          const callIndex = previewKeys.length;
          previewKeys.push(request.headers.get("idempotency-key"));

          if (callIndex === 0) {
            return HttpResponse.json(
              {
                error: {
                  code: "STORAGE_BUSY",
                  message: "Повторите проверку файла.",
                  details: [],
                  request_id: "00000000-0000-4000-8000-000000000188",
                },
              },
              { status: 503 },
            );
          }

          if (callIndex === 1) {
            request.signal.addEventListener("abort", () => {
              aSignalAborted = true;
            });
            return previewADeferred.promise;
          }

          const currentFileName = observedPreviewFiles[callIndex] ?? "";
          return HttpResponse.json(currentFileName === "a.csv" ? previewA : previewB, {
            status: 201,
            headers: { ETag: '"1"' },
          });
        }),
        http.post("/api/v1/imports/:id/commit", ({ params, request }) => {
          const previewId = String(params.id);
          committedRequests.push({
            previewId,
            key: request.headers.get("idempotency-key"),
          });
          if (previewId === previewA.id) {
            return commitADeferred.promise;
          }
          return HttpResponse.json({
            import_id: previewId,
            created_count: 3,
            revision: 3,
          });
        }),
      );

      const user = userEvent.setup();
      renderResourcesApp(["/readings"]);

      await user.click(await screen.findByRole("tab", { name: "Импорт показаний" }));

      const fileInput = screen.getByLabelText("Файл показаний (.csv, .xlsx)");
      await user.upload(fileInput, new File(["payload-a"], "a.csv", { type: "text/csv" }));
      await user.click(screen.getByRole("button", { name: "Проверить файл" }));
      expect(await screen.findByText("Повторите проверку файла.")).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Проверить файл" }));
      await waitFor(() => {
        expect(previewKeys).toHaveLength(2);
      });
      expect(observedPreviewFiles).toEqual(["a.csv", "a.csv"]);
      expect(previewKeys[0]).toBeTruthy();
      expect(previewKeys[1]).toBe(previewKeys[0]);

      await user.upload(fileInput, new File(["payload-b"], "b.csv", { type: "text/csv" }));
      previewADeferred.resolve(
        HttpResponse.json(previewA, { status: 201, headers: { ETag: '"1"' } }),
      );
      await new Promise((resolve) => setTimeout(resolve, 30));

      expect(aSignalAborted).toBe(true);
      expect(screen.queryByText(/Результат проверки файла/)).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Подтвердить импорт" })).not.toBeInTheDocument();
      expect(committedRequests).toHaveLength(0);

      await user.click(screen.getByRole("button", { name: "Проверить файл" }));
      expect(await screen.findByText("Результат проверки файла: b.csv")).toBeInTheDocument();
      expect(observedPreviewFiles[2]).toBe("b.csv");
      expect(previewKeys[2]).not.toBe(previewKeys[1]);
      expect(screen.getByText("22222 кВт·ч")).toBeInTheDocument();
      expect(screen.queryByText("11111 кВт·ч")).not.toBeInTheDocument();

      await user.upload(fileInput, new File(["payload-a-2"], "a.csv", { type: "text/csv" }));
      await user.click(screen.getByRole("button", { name: "Проверить файл" }));
      expect(await screen.findByText("Результат проверки файла: a.csv")).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Подтвердить импорт" }));
      await waitFor(() => {
        expect(committedRequests).toHaveLength(1);
      });
      expect(committedRequests[0]?.previewId).toBe(previewA.id);

      await user.upload(fileInput, new File(["payload-b-2"], "b.csv", { type: "text/csv" }));
      await user.click(screen.getByRole("button", { name: "Проверить файл" }));
      expect(await screen.findByText("Результат проверки файла: b.csv")).toBeInTheDocument();
      expect(screen.getByText("Готов к применению")).toBeInTheDocument();

      commitADeferred.resolve(
        HttpResponse.json({
          import_id: previewA.id,
          created_count: 2,
          revision: 2,
        }),
      );

      expect(
        await screen.findByText(/Импорт завершён · загружено записей: 2 · файл: a\.csv/),
      ).toBeInTheDocument();
      expect(screen.getByText("Результат проверки файла: b.csv")).toBeInTheDocument();
      expect(screen.getByText("Готов к применению")).toBeInTheDocument();
      expect(screen.queryByText("Применён")).not.toBeInTheDocument();

      const commitBtnB = screen.getByRole("button", { name: "Подтвердить импорт" });
      expect(commitBtnB).toBeEnabled();
      await user.click(commitBtnB);

      await waitFor(() => {
        expect(committedRequests).toHaveLength(2);
      });
      expect(committedRequests[1]?.previewId).toBe(previewB.id);
      expect(committedRequests[1]?.key).toBeTruthy();
      expect(committedRequests[1]?.key).not.toBe(committedRequests[0]?.key);
      expect(
        await screen.findByText(/Импорт завершён · загружено записей: 3 · файл: b\.csv/),
      ).toBeInTheDocument();
    } finally {
      fetchSpy.mockRestore();
    }
  });
});
