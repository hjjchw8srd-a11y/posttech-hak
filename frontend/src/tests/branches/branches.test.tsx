import { workflowHandlers } from "../shared/workflowHandlers";
import { chooseOption } from "../shared/chooseOption";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { RouterProvider } from "react-router";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import { AppProviders } from "../../app/providers";
import { createAppRouter } from "../../app/router";
import { BranchDetailPage } from "../../features/branches/BranchDetailPage";
import { BranchesRegistryPage } from "../../features/branches/BranchesRegistryPage";
import type {
  BranchSchema,
  BranchTypeSchema,
  CustomFieldSchema,
  CustomValueSchema,
  EquipmentSchema,
  EquipmentTypeSchema,
  RegionSchema,
  SettlementSchema,
} from "../../features/branches/branchesApi";
import { createApiClient, type UserPayload } from "../../shared/api/client";
import { createAppQueryClient } from "../../shared/api/queries";

const server = setupServer(...workflowHandlers);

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

const REGION_PSKOV: RegionSchema = {
  id: "11111111-1111-4111-8111-111111111102",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  name: "Псковская область",
  code: "PSK",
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

const SETTLEMENT_PSKOV: SettlementSchema = {
  id: "22222222-2222-4222-8222-222222222202",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  region_id: REGION_PSKOV.id,
  name: "Псков",
  code: "pskov-city",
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

const EQUIPMENT_TYPE_BOILER: EquipmentTypeSchema = {
  id: "44444444-4444-4444-8444-444444444401",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  code: "boiler",
  name: "Котёл отопления",
  active: true,
};

const BRANCH_1: BranchSchema = {
  id: "55555555-5555-4555-8555-555555555501",
  version: 2,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  postal_code: "170000",
  settlement_id: SETTLEMENT_TVER.id,
  branch_type_id: BRANCH_TYPE_CITY.id,
  address: "г. Тверь, ул. Советская, д. 10, корпус с очень длинным наименованием для проверки переноса",
  area_m2: "120.5",
  floors: 2,
  weekly_open_hours: "54",
  timezone: "Europe/Moscow",
  schedule: [{ weekday: 1, open: "09:00", close: "18:00" }],
  responsible_user_ids: [],
  heating_kind: "central",
  photo_ids: ["66666666-6666-4666-8666-666666666601"],
};

const EQUIPMENT_1: EquipmentSchema = {
  id: "77777777-7777-4777-8777-777777777701",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  branch_id: BRANCH_1.id,
  name: "Тепловой узел №1",
  equipment_type_id: EQUIPMENT_TYPE_BOILER.id,
  serial_number: "SN-100",
  installed_on: "2024-05-12",
  energy_history: [],
};

const BRANCH_CUSTOM_FIELDS: CustomFieldSchema[] = [
  {
    id: "88888888-8888-4888-8888-888888888801",
    version: 1,
    created_at: "2026-11-25T09:00:00Z",
    updated_at: "2026-11-25T09:00:00Z",
    archived_at: null,
    entity_type: "branch",
    key: "contact_note",
    label: "Примечание по зданию",
    value_type: "text",
    required: true,
    active: true,
  },
  {
    id: "88888888-8888-4888-8888-888888888802",
    version: 1,
    created_at: "2026-11-25T09:00:00Z",
    updated_at: "2026-11-25T09:00:00Z",
    archived_at: null,
    entity_type: "branch",
    key: "power_limit_kw",
    label: "Выделенная мощность, кВт",
    value_type: "number",
    required: false,
    active: true,
  },
  {
    id: "88888888-8888-4888-8888-888888888803",
    version: 1,
    created_at: "2026-11-25T09:00:00Z",
    updated_at: "2026-11-25T09:00:00Z",
    archived_at: null,
    entity_type: "branch",
    key: "audit_date",
    label: "Дата энергообследования",
    value_type: "date",
    required: false,
    active: true,
  },
  {
    id: "88888888-8888-4888-8888-888888888804",
    version: 1,
    created_at: "2026-11-25T09:00:00Z",
    updated_at: "2026-11-25T09:00:00Z",
    archived_at: null,
    entity_type: "branch",
    key: "has_led",
    label: "Светодиодное освещение",
    value_type: "boolean",
    required: false,
    active: true,
  },
];

const EQUIPMENT_CUSTOM_FIELDS: CustomFieldSchema[] = [
  {
    id: "88888888-8888-4888-8888-888888888805",
    version: 1,
    created_at: "2026-11-25T09:00:00Z",
    updated_at: "2026-11-25T09:00:00Z",
    archived_at: null,
    entity_type: "equipment",
    key: "nominal_kw",
    label: "Мощность котла, кВт",
    value_type: "number",
    required: false,
    active: true,
  },
];

const REG_MANAGER_USER: UserPayload = {
  id: "99999999-9999-4999-8999-999999999901",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  display_name: "Демо-регменеджер 01",
  role_code: "network_owner",
  branch_ids: [],
  primary_branch_id: null,
  network_id: "11111111-1111-4111-8111-111111111111",
  region_ids: [REGION_TVER.id, REGION_PSKOV.id],
  active: true,
};

const EMPLOYEE_USER: UserPayload = {
  ...REG_MANAGER_USER,
  id: "99999999-9999-4999-8999-999999999902",
  display_name: "Демо-сотрудник 01",
  role_code: "employee",
  branch_ids: [BRANCH_1.id],
  primary_branch_id: BRANCH_1.id,
  network_id: null,
  region_ids: [],
};

const MAINTENANCE_USER: UserPayload = {
  ...REG_MANAGER_USER,
  id: "99999999-9999-4999-8999-999999999903",
  display_name: "Демо-эксплуатация 01",
  role_code: "network_owner",
  branch_ids: [],
  primary_branch_id: null,
  network_id: "11111111-1111-4111-8111-111111111111",
  region_ids: [REGION_TVER.id, REGION_PSKOV.id],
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

function renderBranchesApp(initialEntries: string[]) {
  const apiClient = createApiClient({ retryDelaysMs: [0, 0] });
  const queryClient = createAppQueryClient();
  const router = createAppRouter({
    pages: {
      branches: <BranchesRegistryPage />,
      branchDetail: <BranchDetailPage />,
    },
    memoryInitialEntries: initialEntries,
  });
  return {
    ...render(
      <AppProviders apiClient={apiClient} queryClient={queryClient}>
        <RouterProvider router={router} />
      </AppProviders>,
    ),
    queryClient,
    router,
  };
}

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

function setupCommonHandlers(
  activeUser: UserPayload,
  options: {
    extraSettlements?: SettlementSchema[];
    equipmentFieldsOverride?: CustomFieldSchema[];
  } = {},
) {
  let branches: BranchSchema[] = [BRANCH_1];
  let equipmentItems: EquipmentSchema[] = [EQUIPMENT_1];
  let branchValues: CustomValueSchema[] = [
    { definition_id: BRANCH_CUSTOM_FIELDS[0]!.id, value: "Главный вход со двора" },
  ];
  let equipmentValues: CustomValueSchema[] = [];
  const settlementRequests: Array<string | null> = [];
  const branchQueryLog: Array<string> = [];
  const createdBranchPayloads: Array<Record<string, unknown>> = [];
  const createdEquipmentPayloads: Array<Record<string, unknown>> = [];
  const activeEqFields = options.equipmentFieldsOverride ?? EQUIPMENT_CUSTOM_FIELDS;

  server.use(
    http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
    http.get("/api/v1/auth/me", () =>
      HttpResponse.json(activeUser, { headers: { ETag: `"${activeUser.version}"` } }),
    ),
    http.get("/api/v1/notifications", () =>
      HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, revision: 1 }),
    ),
    http.get("/api/v1/regions", ({ request }) => {
      const check = enforceLimit100(request);
      if (check.errorResponse) {
        return check.errorResponse;
      }
      const all = [REGION_TVER, REGION_PSKOV];
      return HttpResponse.json({
        items: all.slice(check.offset, check.offset + check.limit),
        total: all.length,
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
      const regionId = check.url.searchParams.get("region_id");
      settlementRequests.push(regionId);
      const all = [SETTLEMENT_TVER, SETTLEMENT_PSKOV, ...(options.extraSettlements ?? [])];
      const filtered = regionId ? all.filter((s) => s.region_id === regionId) : all;
      return HttpResponse.json({
        items: filtered.slice(check.offset, check.offset + check.limit),
        total: filtered.length,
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
    http.get("/api/v1/catalogs/equipment-types", ({ request }) => {
      const check = enforceLimit100(request);
      if (check.errorResponse) {
        return check.errorResponse;
      }
      return HttpResponse.json({
        items: [EQUIPMENT_TYPE_BOILER],
        total: 1,
        limit: check.limit,
        offset: check.offset,
        revision: 1,
      });
    }),
    http.get("/api/v1/branches", ({ request }) => {
      const check = enforceLimit100(request);
      if (check.errorResponse) {
        return check.errorResponse;
      }
      branchQueryLog.push(check.url.search);
      const q = (check.url.searchParams.get("q") ?? "").toLowerCase();
      const filtered = q
        ? branches.filter(
            (b) =>
              b.postal_code.toLowerCase().includes(q) || b.address.toLowerCase().includes(q),
          )
        : branches;
      return HttpResponse.json({
        items: filtered.slice(check.offset, check.offset + check.limit),
        total: filtered.length,
        limit: check.limit,
        offset: check.offset,
        revision: 1,
      });
    }),
    http.post("/api/v1/branches", async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      createdBranchPayloads.push(body);
      const values = Array.isArray(body.custom_values)
        ? (body.custom_values as CustomValueSchema[])
        : [];
      const requiredBranchIds = BRANCH_CUSTOM_FIELDS.filter((f) => f.required).map((f) => f.id);
      const missingRequired = requiredBranchIds.some(
        (id) => !values.some((v) => v.definition_id === id && v.value !== null && v.value !== ""),
      );
      if (missingRequired) {
        return HttpResponse.json(
          {
            error: {
              code: "REQUIRED_CUSTOM_FIELD_MISSING",
              message: "Не заполнено обязательное пользовательское поле отделения.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000098",
            },
          },
          { status: 422 },
        );
      }
      const created: BranchSchema = {
        ...BRANCH_1,
        id: "55555555-5555-4555-8555-555555555599",
        version: 1,
        postal_code: String(body.postal_code),
        settlement_id: String(body.settlement_id),
        branch_type_id: String(body.branch_type_id),
        address: String(body.address),
        area_m2: String(body.area_m2),
        floors: Number(body.floors),
        weekly_open_hours: String(body.weekly_open_hours),
        photo_ids: [],
      };
      branches = [created, ...branches];
      return HttpResponse.json(created, { status: 201, headers: { ETag: '"1"' } });
    }),
    http.get("/api/v1/branches/:id/responsible-users", () => HttpResponse.json({
      current: [], candidates: activeUser.role_code === "employee"
        ? [] : [{ id: activeUser.id, display_name: activeUser.display_name, active: true }],
    })),
    http.get("/api/v1/branches/:id", ({ params }) => {
      const found = branches.find((b) => b.id === params.id);
      if (!found) {
        return HttpResponse.json(
          {
            error: {
              code: "NOT_FOUND",
              message: "Отделение не найдено.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000060",
            },
          },
          { status: 404 },
        );
      }
      return HttpResponse.json(found, { headers: { ETag: `"${found.version}"` } });
    }),
    http.get("/api/v1/equipment", ({ request }) => {
      const check = enforceLimit100(request);
      if (check.errorResponse) {
        return check.errorResponse;
      }
      return HttpResponse.json({
        items: equipmentItems.slice(check.offset, check.offset + check.limit),
        total: equipmentItems.length,
        limit: check.limit,
        offset: check.offset,
        revision: 1,
      });
    }),
    http.post("/api/v1/equipment", async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      createdEquipmentPayloads.push(body);
      const values = Array.isArray(body.custom_values)
        ? (body.custom_values as CustomValueSchema[])
        : [];
      const requiredEqIds = activeEqFields.filter((f) => f.required).map((f) => f.id);
      const missingRequired = requiredEqIds.some(
        (id) => !values.some((v) => v.definition_id === id && v.value !== null && v.value !== ""),
      );
      if (missingRequired) {
        return HttpResponse.json(
          {
            error: {
              code: "REQUIRED_CUSTOM_FIELD_MISSING",
              message: "Не заполнено обязательное пользовательское поле оборудования.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000097",
            },
          },
          { status: 422 },
        );
      }
      const created: EquipmentSchema = {
        ...EQUIPMENT_1,
        id: "77777777-7777-4777-8777-777777777799",
        version: 1,
        name: String(body.name),
        equipment_type_id: String(body.equipment_type_id),
        serial_number: (body.serial_number as string | null) ?? null,
        installed_on: (body.installed_on as string | null) ?? null,
      };
      equipmentItems = [...equipmentItems, created];
      return HttpResponse.json(created, { status: 201, headers: { ETag: '"1"' } });
    }),
    http.get("/api/v1/custom-fields", ({ request }) => {
      const check = enforceLimit100(request);
      if (check.errorResponse) {
        return check.errorResponse;
      }
      const entityType = check.url.searchParams.get("entity_type");
      const items =
        entityType === "equipment"
          ? activeEqFields
          : entityType === "branch"
            ? BRANCH_CUSTOM_FIELDS
            : [...BRANCH_CUSTOM_FIELDS, ...activeEqFields];
      return HttpResponse.json({
        items: items.slice(check.offset, check.offset + check.limit),
        total: items.length,
        limit: check.limit,
        offset: check.offset,
        revision: 1,
      });
    }),
    http.get("/api/v1/branches/:id/custom-values", () =>
      HttpResponse.json({ values: branchValues }),
    ),
    http.put("/api/v1/branches/:id/custom-values", async ({ request, params }) => {
      const ifMatch = request.headers.get("if-match");
      const current = branches.find((b) => b.id === params.id);
      if (!current) {
        return HttpResponse.json({}, { status: 404 });
      }
      if (ifMatch !== `"${current.version}"`) {
        return HttpResponse.json(
          {
            error: {
              code: "STALE_VERSION",
              message: "Версия отделения устарела.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000061",
            },
          },
          { status: 412 },
        );
      }
      const payload = (await request.json()) as { values: CustomValueSchema[] };
      branchValues = payload.values;
      const updated = { ...current, version: current.version + 1 };
      branches = branches.map((b) => (b.id === updated.id ? updated : b));
      return HttpResponse.json(updated, { headers: { ETag: `"${updated.version}"` } });
    }),
    http.get("/api/v1/equipment/:id/custom-values", () =>
      HttpResponse.json({ values: equipmentValues }),
    ),
    http.put("/api/v1/equipment/:id/custom-values", async ({ request }) => {
      const payload = (await request.json()) as { values: CustomValueSchema[] };
      equipmentValues = payload.values;
      const updated = { ...EQUIPMENT_1, version: EQUIPMENT_1.version + 1 };
      return HttpResponse.json(updated, { headers: { ETag: `"${updated.version}"` } });
    }),
  );

  return {
    getBranches: () => branches,
    setBranchServerVersion: (version: number) => {
      branches = branches.map((b) => (b.id === BRANCH_1.id ? { ...b, version } : b));
    },
    getBranchValues: () => branchValues,
    getEquipmentValues: () => equipmentValues,
    createdBranchPayloads,
    createdEquipmentPayloads,
    settlementRequests,
    branchQueryLog,
  };
}

describe("FE-02 BranchesRegistryPage and BranchDetailPage", () => {
  it.each([
    ["BRANCH_HAS_ACTIVE_METERS", "Перейти к приборам учёта", "/readings"],
    ["BRANCH_HAS_ACTIVE_TASKS", "Перейти к регламентным работам", "/maintenance"],
  ])("links to the records blocking branch archival: %s", async (code, label, path) => {
    setupCommonHandlers(MAINTENANCE_USER);
    server.use(
      http.get("/api/v1/branches/:id", () => HttpResponse.json(
        { ...BRANCH_1, created_by_user_id: MAINTENANCE_USER.id }, { headers: { ETag: '"2"' } },
      )),
      http.delete("/api/v1/branches/:id", () => HttpResponse.json({
        error: {
          code, message: "Сначала закройте зависимые записи.", details: [],
          request_id: "00000000-0000-4000-8000-000000000409",
        },
      }, { status: 409 })),
    );
    renderBranchesApp([`/branches/${BRANCH_1.id}`]);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Удалить ОПС" }));
    await user.click(screen.getByRole("button", { name: "Подтвердить удаление ОПС" }));
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByRole("link", { name: label })).toHaveAttribute("href", `${path}?branch_id=${BRANCH_1.id}`);
  });

  it.each(["foreign", "employee", "seeded"])("hides branch deletion for %s objects or users", async kind => {
    const activeUser = kind === "employee" ? EMPLOYEE_USER : MAINTENANCE_USER;
    setupCommonHandlers(activeUser);
    server.use(http.get("/api/v1/branches/:id", () => HttpResponse.json({
      ...BRANCH_1,
      created_by_user_id: kind === "foreign" ? EMPLOYEE_USER.id : activeUser.id,
      dataset_code: kind === "seeded" ? "OPS-0001" : null,
    }, { headers: { ETag: '"2"' } })));
    renderBranchesApp([`/branches/${BRANCH_1.id}`]);
    await screen.findByRole("heading", { name: /Отделение 170000/ });
    expect(screen.queryByRole("button", { name: "Удалить ОПС" })).not.toBeInTheDocument();
  });

  it.each([false, true])("confirms own branch deletion, invalidates lists and retries a stale version: %s", async staleFirst => {
    setupCommonHandlers(MAINTENANCE_USER);
    const user = userEvent.setup();
    let version = 2;
    const deleted: Array<string | null> = [];
    server.use(
      http.get("/api/v1/branches/:id", () => HttpResponse.json({ ...BRANCH_1, created_by_user_id: MAINTENANCE_USER.id, version }, { headers: { ETag: `"${version}"` } })),
      http.delete("/api/v1/branches/:id", ({ request }) => {
        deleted.push(request.headers.get("If-Match"));
        if (staleFirst && deleted.length === 1) {
          version = 3;
          return HttpResponse.json({ error: { code: "STALE_VERSION", message: "Версия отделения устарела.", details: [], request_id: "00000000-0000-4000-8000-000000000412" } }, { status: 412 });
        }
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { queryClient } = renderBranchesApp([`/branches/${BRANCH_1.id}`]);
    await user.click(await screen.findByRole("button", { name: "Удалить ОПС" }));
    const dialog = screen.getByRole("dialog", { name: "Удалить ОПС 170000?" });
    expect(within(dialog).getByRole("button", { name: "Отмена" })).toHaveFocus();
    await user.click(within(dialog).getByRole("button", { name: "Отмена" }));
    expect(deleted).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Удалить ОПС" }));
    await user.click(screen.getByRole("button", { name: "Подтвердить удаление ОПС" }));
    if (staleFirst) {
      expect(await screen.findByRole("alert")).toHaveTextContent("Версия отделения устарела.");
      expect(screen.getByRole("button", { name: "Подтвердить удаление ОПС" })).toBeDisabled();
      await user.click(screen.getByRole("button", { name: "Обновить паспорт" }));
      await waitFor(() => expect(screen.getByRole("button", { name: "Подтвердить удаление ОПС" })).toBeEnabled());
      await user.click(screen.getByRole("button", { name: "Подтвердить удаление ОПС" }));
    }
    expect(await screen.findByRole("status")).toHaveTextContent("ОПС удалено из рабочих списков");
    expect(deleted).toEqual(staleFirst ? ['"2"', '"3"'] : ['"2"']);
    const detail = queryClient.getQueryCache().findAll().find(query => query.queryKey.includes("branch-detail"));
    expect(detail?.state.isInvalidated).toBe(true);
  });

  it.each([false, true])("assigns and clears responsibility with a current version, stale first: %s", async (staleFirst) => {
    setupCommonHandlers(REG_MANAGER_USER);
    let branch = { ...BRANCH_1, responsible_user_ids: [] as string[] };
    const assignments: { ids: string[]; etag: string | null }[] = [];
    let rejected = false;
    server.use(
      http.get("/api/v1/branches/:id", () => HttpResponse.json(branch, { headers: { ETag: `"${branch.version}"` } })),
      http.get("/api/v1/branches/:id/responsible-users", () => HttpResponse.json({
        current: branch.responsible_user_ids.length ? [{ id: REG_MANAGER_USER.id, display_name: REG_MANAGER_USER.display_name, active: true }] : [],
        candidates: [{ id: REG_MANAGER_USER.id, display_name: REG_MANAGER_USER.display_name, active: true }],
      })),
      http.patch("/api/v1/branches/:id", async ({ request }) => {
        const body = await request.json() as { responsible_user_ids: string[] };
        if (staleFirst && !rejected) {
          rejected = true;
          branch = { ...branch, version: branch.version + 1 };
          return HttpResponse.json({ error: { code: "STALE_VERSION", message: "Версия отделения устарела.", details: [], request_id: "00000000-0000-4000-8000-000000000412" } }, { status: 412 });
        }
        assignments.push({ ids: body.responsible_user_ids, etag: request.headers.get("If-Match") });
        branch = { ...branch, responsible_user_ids: body.responsible_user_ids, version: branch.version + 1 };
        return HttpResponse.json(branch, { headers: { ETag: `"${branch.version}"` } });
      }),
    );
    const user = userEvent.setup();
    renderBranchesApp([`/branches/${BRANCH_1.id}`]);
    const panel = await screen.findByRole("region", { name: "Ответственный за отделение" });
    await user.click(await within(panel).findByRole("button", { name: "Назначить / изменить ответственного" }));
    await chooseOption(user, within(panel).getByLabelText("Ответственный"), REG_MANAGER_USER.id);
    await user.click(within(panel).getByRole("button", { name: "Сохранить ответственного" }));
    if (staleFirst) {
      expect(await within(panel).findByRole("alert")).toHaveTextContent("Версия отделения устарела");
      expect(within(panel).getByRole("button", { name: "Сохранить ответственного" })).toBeDisabled();
      await user.click(within(panel).getByRole("button", { name: "Обновить версию карточки" }));
      await waitFor(() => expect(within(panel).getByRole("button", { name: "Сохранить ответственного" })).toBeEnabled());
      expect(within(panel).getByLabelText("Ответственный")).toHaveValue(REG_MANAGER_USER.display_name);
      await user.click(within(panel).getByRole("button", { name: "Сохранить ответственного" }));
    }
    expect(await within(panel).findByRole("status")).toHaveTextContent("Права доступа не изменены");
    expect(assignments[0]).toEqual({ ids: [REG_MANAGER_USER.id], etag: `"${BRANCH_1.version + Number(staleFirst)}"` });
    expect(within(panel).getByText(REG_MANAGER_USER.display_name)).toBeInTheDocument();
    await user.click(within(panel).getByRole("button", { name: "Назначить / изменить ответственного" }));
    await chooseOption(user, within(panel).getByLabelText("Ответственный"), "");
    await user.click(within(panel).getByRole("button", { name: "Сохранить ответственного" }));
    await waitFor(() => expect(assignments[1]).toEqual({ ids: [], etag: `"${BRANCH_1.version + Number(staleFirst) + 1}"` }));
  });

  it("filters branches with dependent region/settlement selects showing names, validates required custom_values, and submits custom_values atomically on create", async () => {
    const state = setupCommonHandlers(REG_MANAGER_USER);
    const user = userEvent.setup();
    renderBranchesApp(["/branches"]);

    expect(await screen.findByRole("link", { name: "170000" })).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getByText("Тверь")).toBeInTheDocument();
    expect(within(table).queryByText(SETTLEMENT_TVER.id)).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Регион"), "Псковская");
    await user.click(screen.getByRole("option", { name: REGION_PSKOV.name }));
    await waitFor(() => {
      expect(state.settlementRequests).toContain(REGION_PSKOV.id);
    });
    const settlementSelect = screen.getByLabelText("Населённый пункт");
    await user.click(settlementSelect);
    expect(screen.getByRole("option", { name: "Псков" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Добавить отделение" }));
    await chooseOption(user, screen.getByLabelText("Регион *"), REGION_PSKOV.id);
    await chooseOption(user, screen.getByLabelText("Населённый пункт *"), SETTLEMENT_PSKOV.id);
    await chooseOption(user, screen.getByLabelText("Тип отделения *"), BRANCH_TYPE_CITY.id);
    await user.type(screen.getByLabelText("Почтовый индекс *"), "180000");
    await user.type(screen.getByLabelText("Адрес *"), "г. Псков, Октябрьский пр-т, 5");
    await user.type(screen.getByLabelText("Площадь, м² *"), "95");
    await user.click(screen.getByRole("button", { name: "Создать отделение" }));
    expect(screen.getByText("Укажите отапливаемую площадь больше 0 и не больше общей.")).toBeInTheDocument();
    expect(screen.getByText("Выберите размещение отделения.")).toBeInTheDocument();
    expect(state.createdBranchPayloads).toHaveLength(0);
    await user.type(screen.getByLabelText("Отапливаемая площадь, м² *"), "80");
    await chooseOption(user, screen.getByLabelText("Размещение *"), "embedded");
    await user.type(screen.getByLabelText("Этажей *"), "1");
    await chooseOption(user, screen.getByLabelText("Отопление *"), "central");

    await user.click(screen.getByRole("button", { name: "Создать отделение" }));
    expect(await screen.findByText("Обязательное поле.")).toBeInTheDocument();
    expect(screen.getByLabelText("Почтовый индекс *")).toHaveValue("180000");
    expect(state.createdBranchPayloads).toHaveLength(0);

    await user.type(screen.getByLabelText("Примечание по зданию *"), "Охраняемый двор");
    await user.click(screen.getByRole("button", { name: "Создать отделение" }));
    expect(await screen.findByRole("link", { name: "180000" })).toBeInTheDocument();
    expect(state.createdBranchPayloads[0]).toMatchObject({
      heated_area_m2: "80", placement_type: "embedded", weekly_open_hours: "45",
    });
    expect(state.createdBranchPayloads[0]?.custom_values).toEqual([
      { definition_id: BRANCH_CUSTOM_FIELDS[0]!.id, value: "Охраняемый двор" },
    ]);
  });

  it("edits custom fields and calculates scenario savings on the analytics tab", async () => {
    const state = setupCommonHandlers(REG_MANAGER_USER);
    const user = userEvent.setup();
    renderBranchesApp([`/branches/${BRANCH_1.id}`]);

    expect(await screen.findByRole("heading", { name: /Отделение 170000/ })).toBeInTheDocument();

    const noteInput = screen.getByLabelText("Примечание по зданию *");
    const powerInput = screen.getByLabelText("Выделенная мощность, кВт");
    const dateInput = screen.getByLabelText("Дата энергообследования");
    const boolSelect = screen.getByLabelText("Светодиодное освещение");

    await user.clear(noteInput);
    await user.type(powerInput, "не_число");
    await user.click(screen.getByRole("button", { name: "Сохранить параметры" }));

    expect(await screen.findByText("Обязательное поле.")).toBeInTheDocument();
    expect(screen.getByText("Введите корректное число.")).toBeInTheDocument();

    await user.type(noteInput, "Новый черновик");
    await user.clear(powerInput);
    await user.type(powerInput, "42.5");
    await user.type(dateInput, "2026-10-01");
    await chooseOption(user, boolSelect, "true");

    state.setBranchServerVersion(9);
    await user.click(screen.getByRole("button", { name: "Сохранить параметры" }));

    expect(await screen.findByText(/Версия объекта устарела \(412\)/)).toBeInTheDocument();
    expect(screen.getByLabelText("Примечание по зданию *")).toHaveValue("Новый черновик");
    expect(screen.getByLabelText("Выделенная мощность, кВт")).toHaveValue("42.5");

    await user.click(screen.getByRole("button", { name: "Загрузить актуальную версию" }));
    await waitFor(() => {
      expect(screen.getByText("Версия паспорта: 9")).toBeInTheDocument();
    });

    await user.clear(screen.getByLabelText("Примечание по зданию *"));
    await user.type(screen.getByLabelText("Примечание по зданию *"), "Сохранённое значение");
    await user.type(screen.getByLabelText("Выделенная мощность, кВт"), "50");
    await chooseOption(user, screen.getByLabelText("Светодиодное освещение"), "true");
    await user.click(screen.getByRole("button", { name: "Сохранить параметры" }));

    expect(await screen.findByText("Дополнительные параметры сохранены.")).toBeInTheDocument();
    expect(state.getBranchValues()).toEqual(
      expect.arrayContaining([
        { definition_id: BRANCH_CUSTOM_FIELDS[0]!.id, value: "Сохранённое значение" },
        { definition_id: BRANCH_CUSTOM_FIELDS[1]!.id, value: "50" },
        { definition_id: BRANCH_CUSTOM_FIELDS[3]!.id, value: true },
      ]),
    );

    await user.click(screen.getByRole("tab", { name: "Ресурсы и показания" }));
    expect(
      screen.getByRole("link", { name: "Открыть «Ресурсы и показания»" }),
    ).toHaveAttribute("href", `/readings?branch_id=${BRANCH_1.id}`);

    await user.click(screen.getByRole("tab", { name: "Работы и журнал" }));
    expect(screen.getByRole("link", { name: "Открыть «Эксплуатация»" })).toHaveAttribute(
      "href",
      `/maintenance?branch_id=${BRANCH_1.id}`,
    );

    const readingsMonth = "2025-12";
    server.use(http.get("/api/v1/analytics/benefit-period", () =>
      HttpResponse.json({ month: readingsMonth, has_actual: true }),
    ));
    server.use(http.get("/api/v1/analytics/benefit", ({ request }) => {
      const params = new URL(request.url).searchParams;
      const fraction = Number(params.get("fraction_pct"));
      return HttpResponse.json({ items: [{
        branch_label: BRANCH_1.postal_code, resource: "heat", resource_name: "Тепло", unit: "gcal",
        month: params.get("month"), mode: "actual", is_demo: false,
        quantity: "25", expected: "22", excess: "3", tariff: "1000", tariff_status: "single",
        amount_rub: "3000.00", saving_rub: (3000 * fraction / 100).toFixed(2),
        fraction_pct: fraction, peer_count: 1, leader_label: "170002", denominator: "общая площадь",
        reason: null, hypothesis: "Возможны потери через входную группу.",
        action: "Проверить доводчик.", evidence: null,
      }] });
    }));
    await user.click(screen.getByRole("tab", { name: "Аналитика" }));
    expect(await screen.findByText("3 Гкал")).toBeVisible();
    await chooseOption(user, screen.getByLabelText("Устранить перерасход"), "50");
    expect(await screen.findByText(/1\s500,00\s₽/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Открыть аналитику отделения" })).toHaveAttribute(
      "href",
      `/analytics?branch_id=${BRANCH_1.id}&month=${readingsMonth}`,
    );
  });

  it("uploads and deletes branch JPEG photos with Idempotency-Key and If-Match and handles 415", async () => {
    setupCommonHandlers(REG_MANAGER_USER);
    const seenUploadKeys: string[] = [];
    const seenDeleteIfMatch: string[] = [];

    server.use(
      http.post("/api/v1/branches/:id/photos", async ({ request }) => {
        seenUploadKeys.push(request.headers.get("idempotency-key") ?? "");
        if (seenUploadKeys.length === 1) {
          return HttpResponse.json(
            {
              error: {
                code: "UNSUPPORTED_MEDIA_TYPE",
                message: "Разрешены только файлы JPEG.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000070",
              },
            },
            { status: 415 },
          );
        }
        return HttpResponse.json(
          {
            id: "66666666-6666-4666-8666-666666666602",
            version: 1,
            created_at: "2026-11-25T09:00:00Z",
            updated_at: "2026-11-25T09:00:00Z",
            archived_at: null,
            branch_id: BRANCH_1.id,
            filename: "facade.jpg",
            mime: "image/jpeg",
            size: 128,
            sha256: "abc",
          },
          { status: 201 },
        );
      }),
      http.delete("/api/v1/photos/:id", ({ request }) => {
        seenDeleteIfMatch.push(request.headers.get("if-match") ?? "");
        return new HttpResponse(null, { status: 204 });
      }),
      http.get("/api/v1/photos/:id/metadata", ({ params }) =>
        HttpResponse.json({ id: params.id, version: 1 }),
      ),
    );

    const user = userEvent.setup();
    renderBranchesApp([`/branches/${BRANCH_1.id}`]);

    const fileInput = await screen.findByLabelText("Загрузить JPEG (до 5 МБ)");
    const jpegFile = new File(["binary"], "facade.jpg", { type: "image/jpeg" });
    await user.upload(fileInput, jpegFile);

    await user.click(screen.getByRole("button", { name: "Загрузить фото" }));
    expect(await screen.findByText("Разрешены только файлы JPEG.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Загрузить фото" }));
    await waitFor(() => {
      expect(seenUploadKeys).toHaveLength(2);
    });
    expect(seenUploadKeys[1]).toBe(seenUploadKeys[0]);

    await user.click(screen.getByRole("button", { name: "Удалить фото" }));
    await waitFor(() => {
      expect(seenDeleteIfMatch).toEqual(['"1"']);
    });
  });

  it.each([204, 409, 412])("deletes equipment with confirmation and handles status %s", async (status) => {
    setupCommonHandlers(REG_MANAGER_USER);
    let items = [EQUIPMENT_1];
    const seenVersions: Array<string | null> = [];
    server.use(
      http.get("/api/v1/equipment", () => HttpResponse.json({
        items, total: items.length, limit: 100, offset: 0, revision: 1,
      })),
      http.delete("/api/v1/equipment/:id", ({ request }) => {
        seenVersions.push(request.headers.get("if-match"));
        if (status === 204 || seenVersions.length > 1) {
          items = [];
          return new HttpResponse(null, { status: 204 });
        }
        if (status === 412) items = [{ ...EQUIPMENT_1, version: EQUIPMENT_1.version + 1 }];
        return HttpResponse.json({ error: {
          code: status === 409 ? "EQUIPMENT_IN_USE" : "STALE_VERSION",
          message: status === 409 ? "Оборудование связано с действующим прибором учёта." : "Версия устарела.",
          details: [], request_id: "00000000-0000-4000-8000-000000000071",
        } }, { status });
      }),
    );
    const user = userEvent.setup();
    renderBranchesApp([`/branches/${BRANCH_1.id}`]);
    const openDelete = () => screen.getByRole("button", { name: `Удалить оборудование: ${EQUIPMENT_1.name}` });
    await user.click(await screen.findByRole("tab", { name: "Оборудование" }));
    await screen.findByRole("button", { name: `Удалить оборудование: ${EQUIPMENT_1.name}` });
    await user.click(openDelete());
    await user.click(screen.getByRole("button", { name: /^Отмена$/ }));
    expect(seenVersions).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Карточка / параметры" }));
    await screen.findByRole("heading", { name: `Редактирование оборудования: ${EQUIPMENT_1.name}` });
    await user.click(openDelete());
    await user.click(screen.getByRole("button", { name: "Подтвердить удаление" }));
    await waitFor(() => expect(seenVersions).toEqual([`"${EQUIPMENT_1.version}"`]));
    if (status === 409) {
      expect(await screen.findByRole("alert")).toHaveTextContent("действующим прибором учёта");
      expect(openDelete()).toBeVisible();
      return;
    }
    if (status === 412) {
      expect(await screen.findByRole("alert")).toHaveTextContent("изменено другим пользователем");
      await user.click(openDelete());
      await user.click(screen.getByRole("button", { name: "Подтвердить удаление" }));
      await waitFor(() => expect(seenVersions).toEqual([
        `"${EQUIPMENT_1.version}"`, `"${EQUIPMENT_1.version + 1}"`,
      ]));
    }
    await waitFor(() => expect(screen.queryByRole("button", { name: `Удалить оборудование: ${EQUIPMENT_1.name}` })).not.toBeInTheDocument());
    expect(screen.queryByRole("heading", { name: `Редактирование оборудования: ${EQUIPMENT_1.name}` })).not.toBeInTheDocument();
  });

  it("enforces role permissions for employee (read-only) and network owner (passport and equipment edits)", async () => {
    setupCommonHandlers(EMPLOYEE_USER);
    renderBranchesApp(["/branches"]);
    expect(await screen.findByRole("link", { name: "170000" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Добавить отделение" })).not.toBeInTheDocument();

    cleanup();
    setupCommonHandlers(EMPLOYEE_USER);
    renderBranchesApp([`/branches/${BRANCH_1.id}`]);
    await screen.findByRole("heading", { name: "Паспорт отделения" });
    expect(screen.queryByRole("button", { name: "Закрыть ОПС" })).not.toBeInTheDocument();
    await userEvent.setup().click(await screen.findByRole("tab", { name: "Оборудование" }));
    await screen.findByRole("button", { name: "Карточка / параметры" });
    expect(screen.queryByRole("button", { name: /Удалить оборудование:/ })).not.toBeInTheDocument();

    cleanup();
    const state = setupCommonHandlers(MAINTENANCE_USER);
    const user = userEvent.setup();
    renderBranchesApp([`/branches/${BRANCH_1.id}`]);

    expect(await screen.findByRole("heading", { name: /Отделение 170000/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Редактировать паспорт" })).toBeInTheDocument();

    const branchSection = screen.getByRole("region", {
      name: "Дополнительные параметры отделения",
    });
    expect(
      within(branchSection).queryByRole("button", { name: "Сохранить параметры" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Оборудование" }));
    await user.click(screen.getByRole("button", { name: "Карточка / параметры" }));
    const eqInput = await screen.findByLabelText("Мощность котла, кВт");
    await user.type(eqInput, "120");
    await user.click(screen.getAllByRole("button", { name: "Сохранить параметры" }).at(-1)!);

    expect(await screen.findByText("Дополнительные параметры сохранены.")).toBeInTheDocument();
    expect(state.getEquipmentValues()).toEqual([
      { definition_id: EQUIPMENT_CUSTOM_FIELDS[0]!.id, value: "120" },
    ]);
  });

  it("collects multi-page settlements (>100) without exceeding limit=100 and creates equipment atomically with required custom_values (R1, R2)", async () => {
    const extraSettlements: SettlementSchema[] = Array.from({ length: 105 }, (_, index) => ({
      id: `22222222-2222-4222-8222-${String(1000 + index).padStart(12, "0")}`,
      version: 1,
      created_at: "2026-11-25T09:00:00Z",
      updated_at: "2026-11-25T09:00:00Z",
      archived_at: null,
      region_id: REGION_TVER.id,
      name: `Город-${index + 1}`,
      code: `city-${index + 1}`,
    }));
    const requiredEqField: CustomFieldSchema = {
      ...EQUIPMENT_CUSTOM_FIELDS[0]!,
      required: true,
    };

    const state = setupCommonHandlers(REG_MANAGER_USER, {
      extraSettlements,
      equipmentFieldsOverride: [requiredEqField],
    });
    const user = userEvent.setup();
    renderBranchesApp(["/branches"]);

    const regionFilter = await screen.findByLabelText("Регион");
    await user.type(regionFilter, "Тверская");
    await user.click(screen.getByRole("option", { name: REGION_TVER.name }));
    await user.type(screen.getByLabelText("Населённый пункт"), "Город-105");
    expect(await screen.findByRole("option", { name: "Город-105" })).toBeInTheDocument();

    await user.click(await screen.findByRole("link", { name: "170000" }));
    await user.click(await screen.findByRole("tab", { name: "Оборудование" }));
    await user.click(await screen.findByRole("button", { name: "Добавить оборудование" }));

    await user.type(screen.getByLabelText("Наименование *"), "Новый теплосчётчик");
    await chooseOption(user, screen.getByLabelText("Тип оборудования *"), EQUIPMENT_TYPE_BOILER.id);

    await user.click(screen.getByRole("button", { name: "Сохранить оборудование" }));
    expect(await screen.findByText("Обязательное поле.")).toBeInTheDocument();
    expect(screen.getByLabelText("Наименование *")).toHaveValue("Новый теплосчётчик");
    expect(state.createdEquipmentPayloads).toHaveLength(0);

    await user.type(screen.getByLabelText("Мощность котла, кВт *"), "75");
    await user.click(screen.getByRole("button", { name: "Сохранить оборудование" }));
    expect(await screen.findByText("Новый теплосчётчик")).toBeInTheDocument();
    expect(state.createdEquipmentPayloads[0]?.custom_values).toEqual([
      { definition_id: requiredEqField.id, value: "75" },
    ]);
  });
});
