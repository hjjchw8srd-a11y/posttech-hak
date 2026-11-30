import { workflowHandlers } from "../shared/workflowHandlers";
import { chooseOption, fieldValue } from "../shared/chooseOption";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { RouterProvider } from "react-router";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { AppProviders } from "../../app/providers";
import { createAppRouter } from "../../app/router";
import type {
  BranchSchema,
  RegionSchema,
  SettlementSchema,
} from "../../features/branches/branchesApi";
import { ReportsPage } from "../../features/reports/ReportsPage";
import type { ResourceTypeSchema } from "../../features/resources/resourcesApi";
import { createApiClient, type UserPayload } from "../../shared/api/client";
import { createAppQueryClient } from "../../shared/api/queries";

const server = setupServer(...workflowHandlers);

const REGION_TVER: RegionSchema = {
  id: "11111111-1111-4111-8111-111111111101",
  version: 1,
  created_at: "2026-10-01T00:00:00Z",
  updated_at: "2026-10-01T00:00:00Z",
  archived_at: null,
  code: "69",
  name: "Тверская область",
  climate_zone: "temperate",
};

const REGION_PSKOV: RegionSchema = {
  id: "11111111-1111-4111-8111-111111111102",
  version: 1,
  created_at: "2026-10-01T00:00:00Z",
  updated_at: "2026-10-01T00:00:00Z",
  archived_at: null,
  code: "60",
  name: "Псковская область",
  climate_zone: "temperate",
};

const SETTLEMENT_TVER: SettlementSchema = {
  id: "22222222-2222-4222-8222-222222222201",
  version: 1,
  created_at: "2026-10-01T00:00:00Z",
  updated_at: "2026-10-01T00:00:00Z",
  archived_at: null,
  region_id: REGION_TVER.id,
  code: "tver",
  name: "Тверь",
};

const SETTLEMENT_PSKOV: SettlementSchema = {
  id: "22222222-2222-4222-8222-222222222202",
  version: 1,
  created_at: "2026-10-01T00:00:00Z",
  updated_at: "2026-10-01T00:00:00Z",
  archived_at: null,
  region_id: REGION_PSKOV.id,
  code: "pskov",
  name: "Псков",
};

const BRANCH_1: BranchSchema = {
  id: "55555555-5555-4555-8555-555555555501",
  version: 1,
  created_at: "2026-10-01T00:00:00Z",
  updated_at: "2026-10-01T00:00:00Z",
  archived_at: null,
  postal_code: "170001",
  settlement_id: SETTLEMENT_TVER.id,
  branch_type_id: "33333333-3333-4333-8333-333333333301",
  address: "г. Тверь, ул. Советская, д. 1",
  area_m2: "150",
  floors: 1,
  weekly_open_hours: "40",
  timezone: "Europe/Moscow",
  schedule: [],
  responsible_user_ids: [],
  heating_kind: "central",
  photo_ids: [],
};

const RESOURCE_ELEC: ResourceTypeSchema = {
  id: "44444444-4444-4444-8444-444444444401",
  version: 1,
  created_at: "2026-10-01T00:00:00Z",
  updated_at: "2026-10-01T00:00:00Z",
  archived_at: null,
  code: "electricity",
  name: "Электроэнергия",
  unit: "kwh",
  unit_label: "кВт·ч",
  analytic_kind: "electricity",
  active: true,
};

const MANAGER_USER: UserPayload = {
  id: "99999999-9999-4999-8999-999999999901",
  version: 1,
  created_at: "2026-10-01T00:00:00Z",
  updated_at: "2026-10-01T00:00:00Z",
  archived_at: null,
  display_name: "Руководитель сети",
  role_code: "network_owner",
  branch_ids: [BRANCH_1.id],
  primary_branch_id: null,
  network_id: "11111111-1111-4111-8111-111111111111",
  region_ids: [],
  active: true,
};

function setupCommonHandlers() {
  return [
    http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
    http.get("/api/v1/auth/demo-users", () => HttpResponse.json({ items: [] })),
    http.get("/api/v1/auth/me", () =>
      HttpResponse.json(MANAGER_USER, { headers: { ETag: '"1"' } }),
    ),
    http.get("/api/v1/notifications", () =>
      HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, revision: 1 }),
    ),
    http.get("/api/v1/regions", () =>
      HttpResponse.json({
        items: [REGION_TVER, REGION_PSKOV],
        total: 2,
        limit: 100,
        offset: 0,
        revision: 1,
      }),
    ),
    http.get("/api/v1/settlements", () =>
      HttpResponse.json({
        items: [SETTLEMENT_TVER, SETTLEMENT_PSKOV],
        total: 2,
        limit: 100,
        offset: 0,
        revision: 1,
      }),
    ),
    http.get("/api/v1/branches", () =>
      HttpResponse.json({
        items: [BRANCH_1],
        total: 1,
        limit: 100,
        offset: 0,
        revision: 1,
      }),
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
  ];
}

function renderReportsApp(initialEntries: string[] = ["/reports"]) {
  const apiClient = createApiClient({ retryDelaysMs: [0, 0] });
  const queryClient = createAppQueryClient();
  const router = createAppRouter({
    pages: { reports: <ReportsPage /> },
    memoryInitialEntries: initialEntries,
  });
  return render(
    <AppProviders apiClient={apiClient} queryClient={queryClient}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
}

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
});

afterEach(() => {
  server.resetHandlers();
  cleanup();
  vi.restoreAllMocks();
});

afterAll(() => {
  server.close();
});

describe("FE-04 ReportsPage", () => {
  it("downloads binary CSV/XLSX with matching filters, decodes UTF-8 filename, resets settlement on region switch, and revokes object URL", async () => {
    const requestedUrls: URL[] = [];
    const createObjectUrlMock = vi.fn(() => "blob:http://localhost/report-blob-1");
    const revokeObjectUrlMock = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    Object.defineProperty(URL, "createObjectURL", {
      value: createObjectUrlMock,
      configurable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      value: revokeObjectUrlMock,
      configurable: true,
    });

    server.use(
      ...setupCommonHandlers(),
      http.get("/api/v1/exports/:dataset", ({ request, params }) => {
        const url = new URL(request.url);
        requestedUrls.push(url);
        if (params.dataset === "consumption") {
          return new HttpResponse(new Uint8Array([80, 75, 3, 4]), {
            status: 200,
            headers: {
              "Content-Type":
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
              "Content-Disposition":
                "attachment; filename=\"consumption.xlsx\"; filename*=UTF-8''%D0%BF%D0%BE%D1%82%D1%80%D0%B5%D0%B1%D0%BB%D0%B5%D0%BD%D0%B8%D0%B5_2026-10.xlsx",
            },
          });
        }
        return new HttpResponse("\uFEFFrank,postal_code\n1,170001\n", {
          status: 200,
          headers: {
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": 'attachment; filename="leaderboard_city.csv"',
          },
        });
      }),
    );

    const user = userEvent.setup();
    renderReportsApp(["/reports"]);

    expect(await screen.findByLabelText("Набор данных *")).toBeInTheDocument();

    const regionSelect = screen.getByLabelText("Регион");
    const settlementSelect = screen.getByLabelText("Населённый пункт");
    await chooseOption(user, regionSelect, REGION_TVER.id);
    await chooseOption(user, settlementSelect, SETTLEMENT_TVER.id);
    await chooseOption(user, regionSelect, REGION_PSKOV.id);
    expect(fieldValue(settlementSelect)).toBe("");

    await chooseOption(user, screen.getByLabelText("Формат файла *"), "xlsx");
    await chooseOption(user, screen.getByLabelText("Ресурс"), RESOURCE_ELEC.id);
    await user.click(screen.getByRole("button", { name: "Скачать Excel (.xlsx)" }));

    expect(
      await screen.findByText(/Файл «потребление_2026-10\.xlsx» успешно сформирован и скачан\./),
    ).toBeInTheDocument();
    expect(revokeObjectUrlMock).toHaveBeenCalledWith("blob:http://localhost/report-blob-1");
    expect(requestedUrls[0]?.pathname).toBe("/api/v1/exports/consumption");
    expect(requestedUrls[0]?.searchParams.get("format")).toBe("xlsx");
    expect(requestedUrls[0]?.searchParams.get("region_id")).toBe(REGION_PSKOV.id);
    expect(requestedUrls[0]?.searchParams.get("settlement_id")).toBeNull();
    expect(requestedUrls[0]?.searchParams.get("resource_id")).toBe(RESOURCE_ELEC.id);

    await chooseOption(user, screen.getByLabelText("Набор данных *"), "leaderboard");
    await chooseOption(user, screen.getByLabelText("Формат файла *"), "csv");
    await chooseOption(user, screen.getByLabelText("Уровень рейтинга *"), "city");
    await chooseOption(user, screen.getByLabelText("Регион"), REGION_TVER.id);
    await chooseOption(user, screen.getByLabelText("Населённый пункт"), SETTLEMENT_TVER.id);
    await chooseOption(user, screen.getByLabelText("Направление *"), "attention");

    await user.click(screen.getByRole("button", { name: "Скачать CSV (UTF-8)" }));
    expect(
      await screen.findByText(/Файл «leaderboard_city\.csv» успешно сформирован и скачан\./),
    ).toBeInTheDocument();

    const lbUrl = requestedUrls[1]!;
    expect(lbUrl.pathname).toBe("/api/v1/exports/leaderboard");
    expect(lbUrl.searchParams.get("level")).toBe("city");
    expect(lbUrl.searchParams.get("region_id")).toBe(REGION_TVER.id);
    expect(lbUrl.searchParams.get("settlement_id")).toBe(SETTLEMENT_TVER.id);
    expect(lbUrl.searchParams.get("cohort_branch_id")).toBe(BRANCH_1.id);
    expect(lbUrl.searchParams.get("direction")).toBe("attention");
    expect(lbUrl.searchParams.get("resource_id")).toBe(RESOURCE_ELEC.id);
  });

  it("handles 429 rate limit, 422 EXPORT_LIMIT, and 401 unauthorized session expiry cleanly", async () => {
    let callStep = 0;

    const createObjectUrlMock = vi.fn(() => "blob:http://localhost/unused");
    const revokeObjectUrlMock = vi.fn();
    Object.defineProperty(URL, "createObjectURL", {
      value: createObjectUrlMock,
      configurable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      value: revokeObjectUrlMock,
      configurable: true,
    });

    server.use(
      ...setupCommonHandlers(),
      http.get("/api/v1/exports/branches", () => {
        callStep += 1;
        if (callStep === 1) {
          return HttpResponse.json(
            {
              error: {
                code: "EXPORT_LIMIT",
                message: "Превышен лимит 10000 строк для выгрузки. Сузьте фильтры.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000501",
              },
            },
            { status: 422 },
          );
        }
        if (callStep === 2) {
          return HttpResponse.json(
            {
              error: {
                code: "RATE_LIMITED",
                message: "Слишком много выгрузок.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000502",
              },
            },
            { status: 429, headers: { "Retry-After": "15" } },
          );
        }
        if (callStep === 3) {
          return HttpResponse.json(
            {
              error: {
                code: "FORBIDDEN",
                message: "Недостаточно прав для выгрузки выбранного набора.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000504",
              },
            },
            { status: 403 },
          );
        }
        return HttpResponse.json(
          {
            error: {
              code: "UNAUTHORIZED",
              message: "Требуется авторизация.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000503",
            },
          },
          { status: 401 },
        );
      }),
    );

    const user = userEvent.setup();
    renderReportsApp(["/reports?dataset=branches"]);

    await user.click(await screen.findByRole("button", { name: "Скачать CSV (UTF-8)" }));
    expect(
      await screen.findByText(/Превышен лимит 10000 строк для выгрузки/),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Повторить попытку" }));
    expect(await screen.findByText(/Слишком много выгрузок\./)).toBeInTheDocument();
    expect(screen.getByText(/примерно через 15 с\./)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Повторить попытку" }));
    expect(
      await screen.findByText(/Недостаточно прав для выгрузки выбранного набора/),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Скачать CSV (UTF-8)" }));
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Вход в систему" })).toBeInTheDocument();
    });
    expect(createObjectUrlMock).not.toHaveBeenCalled();
    expect(revokeObjectUrlMock).not.toHaveBeenCalled();
  });
});
