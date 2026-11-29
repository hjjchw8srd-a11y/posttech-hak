import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { RouterProvider } from "react-router";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import { AppProviders } from "../../app/providers";
import { createAppRouter } from "../../app/router";
import { AdminPage } from "../../features/admin/AdminPage";
import type {
  CustomFieldSchema,
  ResourceTypeSchema,
} from "../../features/admin/adminApi";
import { BranchDetailPage } from "../../features/branches/BranchDetailPage";
import { BranchesRegistryPage } from "../../features/branches/BranchesRegistryPage";
import type {
  BranchSchema,
  BranchTypeSchema,
  CustomValueSchema,
  RegionSchema,
  SettlementSchema,
} from "../../features/branches/branchesApi";
import { createApiClient, type UserPayload } from "../../shared/api/client";
import { createAppQueryClient } from "../../shared/api/queries";

const server = setupServer(
  http.get("/api/v1/branches/:id/responsible-users", () => HttpResponse.json({ current: [], candidates: [] })),
);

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
            details: [{ field: "query.limit", message: "Допустимо от 1 до 100." }],
            request_id: "00000000-0000-4000-8000-000000000099",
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

const REGION_TVER: RegionSchema = {
  id: "11111111-1111-4111-8111-111111111101",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  name: "Тверская область",
  code: "TVR",
  climate_zone: "moderate",
};

const SETTLEMENT_TVER: SettlementSchema = {
  id: "22222222-2222-4222-8222-222222222201",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  region_id: REGION_TVER.id,
  name: "Тверь",
  code: "tver-city",
};

const BRANCH_TYPE_CITY: BranchTypeSchema = {
  id: "33333333-3333-4333-8333-333333333301",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  code: "urban",
  name: "Городское отделение",
  active: true,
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

const BRANCH_1: BranchSchema = {
  id: "55555555-5555-4555-8555-555555555501",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  postal_code: "170000",
  settlement_id: SETTLEMENT_TVER.id,
  branch_type_id: BRANCH_TYPE_CITY.id,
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

const ADMIN_USER: UserPayload = {
  id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  display_name: "Демо-администратор 01",
  role_code: "admin",
  branch_ids: [],
  region_ids: [],
  active: true,
};

const EMPLOYEE_USER: UserPayload = {
  ...ADMIN_USER,
  id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
  display_name: "Демо-сотрудник 01",
  role_code: "employee",
  branch_ids: [BRANCH_1.id],
  region_ids: [],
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

function renderAdminApp(initialEntries: string[]) {
  const apiClient = createApiClient({ retryDelaysMs: [0, 0] });
  const queryClient = createAppQueryClient();
  const router = createAppRouter({
    pages: {
      admin: <AdminPage />,
      branches: <BranchesRegistryPage />,
      branchDetail: <BranchDetailPage />,
    },
    memoryInitialEntries: initialEntries,
  });
  return render(
    <AppProviders apiClient={apiClient} queryClient={queryClient}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
}

describe("FE-02 AdminPage (catalogs, custom fields propagation, users & scope)", () => {
  it("blocks non-admin user from /admin with friendly 403", async () => {
    server.use(
      http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
      http.get("/api/v1/auth/me", () =>
        HttpResponse.json(EMPLOYEE_USER, { headers: { ETag: '"1"' } }),
      ),
      http.get("/api/v1/notifications", () =>
        HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, revision: 1 }),
      ),
    );

    renderAdminApp(["/admin"]);
    expect(await screen.findByText("Доступ запрещён · 403")).toBeInTheDocument();
  });

  it("manages catalogs, creates a new custom field and immediately renders/saves it on branch card", async () => {
    let resourceTypes: ResourceTypeSchema[] = [RESOURCE_ELEC];
    let branchTypes: BranchTypeSchema[] = [BRANCH_TYPE_CITY];
    let branchesList: BranchSchema[] = [BRANCH_1];
    let customFields: CustomFieldSchema[] = [];
    let branchValues: CustomValueSchema[] = [];

    server.use(
      http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
      http.get("/api/v1/auth/me", () =>
        HttpResponse.json(ADMIN_USER, { headers: { ETag: '"1"' } }),
      ),
      http.get("/api/v1/notifications", () =>
        HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/regions", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: [REGION_TVER],
          total: 1,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/settlements", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: [SETTLEMENT_TVER],
          total: 1,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/catalogs/branch-types", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: branchTypes.slice(check.offset, check.offset + check.limit),
          total: branchTypes.length,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.post("/api/v1/catalogs/branch-types", async ({ request }) => {
        const body = (await request.json()) as { code: string; name: string; active: boolean };
        const created: BranchTypeSchema = {
          id: "33333333-3333-4333-8333-333333333399",
          version: 1,
          created_at: "2026-11-25T09:00:00Z",
          updated_at: "2026-11-25T09:00:00Z",
          archived_at: null,
          ...body,
        };
        branchTypes = [...branchTypes, created];
        return HttpResponse.json(created, { status: 201 });
      }),
      http.get("/api/v1/catalogs/equipment-types", () =>
        HttpResponse.json({ items: [], total: 0, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/catalogs/resource-types", () =>
        HttpResponse.json({
          items: resourceTypes,
          total: resourceTypes.length,
          limit: 100,
          offset: 0,
          revision: 1,
        }),
      ),
      http.patch("/api/v1/catalogs/resource-types/:id", async ({ request }) => {
        if (request.headers.get("if-match") === '"1"') {
          return HttpResponse.json(
            {
              error: {
                code: "STALE_VERSION",
                message: "Версия устарела.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000080",
              },
            },
            { status: 412 },
          );
        }
        const body = (await request.json()) as { name: string };
        resourceTypes = [{ ...RESOURCE_ELEC, version: 2, name: body.name }];
        return HttpResponse.json(resourceTypes[0]);
      }),
      http.get("/api/v1/custom-fields", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        const entityType = check.url.searchParams.get("entity_type");
        const filtered = entityType
          ? customFields.filter((f) => f.entity_type === entityType)
          : customFields;
        return HttpResponse.json({
          items: filtered.slice(check.offset, check.offset + check.limit),
          total: filtered.length,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.post("/api/v1/custom-fields", async ({ request }) => {
        const body = (await request.json()) as Omit<
          CustomFieldSchema,
          "id" | "version" | "created_at" | "updated_at" | "archived_at"
        >;
        const created: CustomFieldSchema = {
          id: "88888888-8888-4888-8888-888888888877",
          version: 1,
          created_at: "2026-11-25T09:00:00Z",
          updated_at: "2026-11-25T09:00:00Z",
          archived_at: null,
          ...body,
        };
        customFields = [...customFields, created];
        return HttpResponse.json(created, { status: 201 });
      }),
      http.get("/api/v1/users", () =>
        HttpResponse.json({
          items: [ADMIN_USER, EMPLOYEE_USER],
          total: 2,
          limit: 100,
          offset: 0,
          revision: 1,
        }),
      ),
      http.post("/api/v1/users", async ({ request }) => {
        const body = (await request.json()) as Omit<
          UserPayload,
          "id" | "version" | "created_at" | "updated_at" | "archived_at"
        >;
        return HttpResponse.json(
          {
            id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaa99",
            version: 1,
            created_at: "2026-11-25T09:00:00Z",
            updated_at: "2026-11-25T09:00:00Z",
            archived_at: null,
            ...body,
          },
          { status: 201 },
        );
      }),
      http.get("/api/v1/branches", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: branchesList.slice(check.offset, check.offset + check.limit),
          total: branchesList.length,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.post("/api/v1/branches", async ({ request }) => {
        const body = (await request.json()) as {
          postal_code: string;
          address: string;
          custom_values?: CustomValueSchema[];
        };
        const requiredFields = customFields.filter(
          (f) => f.entity_type === "branch" && f.required && f.active,
        );
        const values = body.custom_values ?? [];
        const hasMissing = requiredFields.some(
          (rf) => !values.some((v) => v.definition_id === rf.id && v.value !== null && v.value !== ""),
        );
        if (hasMissing) {
          return HttpResponse.json(
            {
              error: {
                code: "REQUIRED_CUSTOM_FIELD_MISSING",
                message: "Не заполнены обязательные пользовательские поля.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000081",
              },
            },
            { status: 422 },
          );
        }
        const createdBranch: BranchSchema = {
          ...BRANCH_1,
          id: "55555555-5555-4555-8555-555555555588",
          postal_code: body.postal_code,
          address: body.address,
        };
        branchesList = [createdBranch, ...branchesList];
        return HttpResponse.json(createdBranch, { status: 201, headers: { ETag: '"1"' } });
      }),
      http.get("/api/v1/branches/:id", () =>
        HttpResponse.json(BRANCH_1, { headers: { ETag: '"1"' } }),
      ),
      http.get("/api/v1/equipment", () =>
        HttpResponse.json({ items: [], total: 0, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/branches/:id/custom-values", () =>
        HttpResponse.json({ values: branchValues }),
      ),
      http.put("/api/v1/branches/:id/custom-values", async ({ request }) => {
        const body = (await request.json()) as { values: CustomValueSchema[] };
        branchValues = body.values;
        return HttpResponse.json({ ...BRANCH_1, version: 2 }, { headers: { ETag: '"2"' } });
      }),
    );

    const user = userEvent.setup();
    renderAdminApp(["/admin"]);

    expect(await screen.findByText("Городское отделение")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Добавить запись" }));
    await user.type(screen.getByLabelText("Код *"), "rural");
    await user.type(screen.getByLabelText("Наименование *"), "Сельское отделение");
    await user.click(screen.getByRole("button", { name: "Создать запись" }));
    expect(await screen.findByText("Сельское отделение")).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Справочник"), "resource-types");
    expect(await screen.findByText("Электроэнергия")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Изменить" }));
    await user.clear(screen.getByLabelText("Наименование *"));
    await user.type(screen.getByLabelText("Наименование *"), "Электроэнергия (обновл.)");
    await user.click(screen.getByRole("button", { name: "Сохранить изменения" }));
    expect(await screen.findByText(/Запись справочника была изменена/)).toBeInTheDocument();
    expect(screen.getByLabelText("Наименование *")).toHaveValue("Электроэнергия (обновл.)");

    await user.click(screen.getByRole("tab", { name: "Конструктор полей" }));
    await user.click(screen.getByRole("button", { name: "Добавить поле" }));
    await user.type(screen.getByLabelText("Системный ключ *"), "transformer_kva");
    await user.type(screen.getByLabelText("Заголовок поля *"), "Мощность трансформатора, кВА");
    await user.selectOptions(screen.getByLabelText("Тип значения *"), "number");
    await user.click(screen.getByLabelText("Обязательное поле"));
    await user.click(screen.getByRole("button", { name: "Создать поле" }));

    expect(await screen.findByText("Мощность трансформатора, кВА")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Пользователи и роли" }));
    const usersTable = await screen.findByRole("table");
    expect(within(usersTable).getByText("170000")).toBeInTheDocument();
    expect(within(usersTable).queryByText(BRANCH_1.id)).not.toBeInTheDocument();

    cleanup();
    renderAdminApp([`/branches/${BRANCH_1.id}`]);
    const dynamicInput = await screen.findByLabelText("Мощность трансформатора, кВА *");
    await user.type(dynamicInput, "160");
    await user.click(screen.getByRole("button", { name: "Сохранить параметры" }));
    expect(await screen.findByText("Дополнительные параметры сохранены.")).toBeInTheDocument();
    expect(branchValues).toEqual([
      { definition_id: "88888888-8888-4888-8888-888888888877", value: "160" },
    ]);

    cleanup();
    renderAdminApp(["/branches"]);
    await user.click(await screen.findByRole("button", { name: "Добавить отделение" }));
    await user.selectOptions(screen.getByLabelText("Регион *"), REGION_TVER.id);
    await user.selectOptions(
      await screen.findByLabelText("Населённый пункт *"),
      SETTLEMENT_TVER.id,
    );
    await user.selectOptions(screen.getByLabelText("Тип отделения *"), BRANCH_TYPE_CITY.id);
    await user.type(screen.getByLabelText("Почтовый индекс *"), "170001");
    await user.type(screen.getByLabelText("Адрес *"), "г. Тверь, ул. Вагжанова, 12");
    await user.type(screen.getByLabelText("Площадь, м² *"), "110");

    await user.click(screen.getByRole("button", { name: "Создать отделение" }));
    expect(await screen.findByText("Обязательное поле.")).toBeInTheDocument();
    expect(screen.getByLabelText("Почтовый индекс *")).toHaveValue("170001");

    await user.type(screen.getByLabelText("Мощность трансформатора, кВА *"), "250");
    await user.click(screen.getByRole("button", { name: "Создать отделение" }));
    expect(await screen.findByRole("link", { name: "170001" })).toBeInTheDocument();
  });

  it("paginates multi-page custom fields (>100) and branch pickers without limit>100", async () => {
    const pagedFields: CustomFieldSchema[] = Array.from({ length: 105 }, (_, i) => ({
      id: `88888888-8888-4888-8888-${String(2000 + i).padStart(12, "0")}`,
      version: 1,
      created_at: "2026-11-25T09:00:00Z",
      updated_at: "2026-11-25T09:00:00Z",
      archived_at: null,
      entity_type: "branch",
      key: `field_${i + 1}`,
      label: `Поле-${i + 1}`,
      value_type: "text",
      required: false,
      active: true,
    }));

    server.use(
      http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
      http.get("/api/v1/auth/me", () =>
        HttpResponse.json(ADMIN_USER, { headers: { ETag: '"1"' } }),
      ),
      http.get("/api/v1/notifications", () =>
        HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/regions", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: [REGION_TVER],
          total: 1,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
      http.get("/api/v1/catalogs/branch-types", ({ request }) => {
        const check = enforceLimit100(request);
        if (check.errorResponse) {
          return check.errorResponse;
        }
        return HttpResponse.json({
          items: [BRANCH_TYPE_CITY],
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
          items: pagedFields.slice(check.offset, check.offset + check.limit),
          total: pagedFields.length,
          limit: check.limit,
          offset: check.offset,
          revision: 1,
        });
      }),
    );

    const user = userEvent.setup();
    renderAdminApp(["/admin"]);
    await user.click(await screen.findByRole("tab", { name: "Конструктор полей" }));
    expect(await screen.findByText("Поле-105")).toBeInTheDocument();
  });
});
