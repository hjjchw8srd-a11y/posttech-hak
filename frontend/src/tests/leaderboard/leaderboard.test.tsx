import { workflowHandlers } from "../shared/workflowHandlers";
import { chooseOption, fieldValue } from "../shared/chooseOption";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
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
import { LeaderboardPage } from "../../features/leaderboard/LeaderboardPage";
import { pickTerritoryCohort } from "../../features/leaderboard/leaderboardApi";
import type {
  LeaderboardSchema,
  MethodologySchema,
} from "../../features/leaderboard/leaderboardApi";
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

const BRANCH_COHORT_1: BranchSchema = {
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

const BRANCH_COHORT_2: BranchSchema = {
  ...BRANCH_COHORT_1,
  id: "55555555-5555-4555-8555-555555555502",
  postal_code: "180001",
  settlement_id: SETTLEMENT_PSKOV.id,
  address: "г. Псков, пл. Ленина, д. 5",
  area_m2: "300",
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

const RESOURCE_WATER: ResourceTypeSchema = {
  ...RESOURCE_ELEC,
  id: "44444444-4444-4444-8444-444444444403",
  code: "water",
  name: "Вода",
  unit: "m3",
  unit_label: "м³",
  analytic_kind: "water",
};

const REGIONAL_USER: UserPayload = {
  id: "99999999-9999-4999-8999-999999999904",
  version: 1,
  created_at: "2026-10-01T00:00:00Z",
  updated_at: "2026-10-01T00:00:00Z",
  archived_at: null,
  display_name: "Региональный менеджер",
  role_code: "network_owner",
  branch_ids: [BRANCH_COHORT_1.id],
  primary_branch_id: null,
  network_id: "11111111-1111-4111-8111-111111111111",
  region_ids: [REGION_TVER.id, REGION_PSKOV.id],
  active: true,
};

const METHODOLOGY: MethodologySchema = {
  version: 1,
  description: "Сравнение внутри сопоставимой группы по типу, климату, отоплению и площади.",
  min_group_size: 5,
  min_peers: 5,
  metrics: ["intensity_area", "intensity_visitors", "reduction_pct", "deviation_pct"],
};

function setupCatalogHandlers() {
  return [
    http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
    http.get("/api/v1/auth/me", () =>
      HttpResponse.json(REGIONAL_USER, { headers: { ETag: '"1"' } }),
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
        items: [BRANCH_COHORT_1, BRANCH_COHORT_2],
        total: 2,
        limit: 100,
        offset: 0,
        revision: 1,
      }),
    ),
    http.get("/api/v1/branches/options", () => HttpResponse.json([BRANCH_COHORT_1, BRANCH_COHORT_2])),
    http.get("/api/v1/catalogs/resource-types", () =>
      HttpResponse.json({
        items: [RESOURCE_ELEC, RESOURCE_WATER],
        total: 2,
        limit: 100,
        offset: 0,
        revision: 1,
      }),
    ),
    http.get("/api/v1/leaderboard/methodology", () => HttpResponse.json(METHODOLOGY)),
  ];
}

function renderRatingApp(initialEntries: string[] = ["/rating"]) {
  const apiClient = createApiClient({ retryDelaysMs: [0, 0] });
  const queryClient = createAppQueryClient();
  const router = createAppRouter({
    pages: { rating: <LeaderboardPage /> },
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

describe("FE-04 LeaderboardPage", () => {
  it("picks the largest local group with stable ordering and ignores unusable profiles", () => {
    const rare = { ...BRANCH_COHORT_1, id: "rare", postal_code: "000001", area_m2: "500" };
    const common = ["250", "300", "499.999"].map((area, index) => ({
      ...BRANCH_COHORT_1, id: `common-${index}`, postal_code: `17000${index}`, area_m2: area,
    }));
    const invalid = { ...rare, id: "invalid", area_m2: "0" };
    expect(pickTerritoryCohort([rare, ...common, invalid])).toBe("common-0");
    expect(pickTerritoryCohort([invalid, ...common].reverse())).toBe("common-0");
    expect(pickTerritoryCohort([invalid])).toBe("");
    expect(pickTerritoryCohort([])).toBe("");
  });

  it.each(["region", "city"])("selects a local cohort for %s instead of the owner's foreign branch", async (level) => {
    const requests: URL[] = [];
    server.use(...setupCatalogHandlers(),
      http.get("/api/v1/leaderboard", ({ request }) => {
        requests.push(new URL(request.url));
        return HttpResponse.json({ methodology_version: "2", source_revision: 1, is_demo: true,
          scope_label: "Псковская область", cohort_label: "Группа Пскова", eligible_count: 0,
          excluded_count: 0, status: "insufficient", rows: [], excluded_reasons: [],
          my_entry: null, my_entry_reason: null, total: 0, limit: 25, offset: 0 });
      }));
    renderRatingApp([`/rating?month=2025-12&level=${level}&region_id=${REGION_PSKOV.id}&settlement_id=${SETTLEMENT_PSKOV.id}&cohort_branch_id=${BRANCH_COHORT_1.id}`]);
    await waitFor(() => expect(requests.length).toBeGreaterThan(0));
    expect(requests.every(url => url.searchParams.get("cohort_branch_id") === BRANCH_COHORT_2.id)).toBe(true);
  });

  it("preserves backend row order and ranks, resets geography on country and city on region change, supports cohort/direction/pagination, and shows tooltip full score", async () => {
    const requestedUrls: URL[] = [];

    const payload: LeaderboardSchema = {
      methodology_version: "v1",
      source_revision: 11,
      is_demo: true,
      scope_label: "Тверская область и Псковская область",
      cohort_label: "Городское · 40 ч/нед. · 100–250 м²",
      eligible_count: 30,
      excluded_count: 2,
      status: "complete",
      rows: [
        {
          branch_id: BRANCH_COHORT_2.id,
          postal_code: "180001",
          settlement_name: "Псков",
          score: "14.123456789",
          rank: 12,
          previous_rank: null,
          delta_rank: null,
          history_reason: "not_comparable_history",
          can_open: false,
        },
        {
          branch_id: BRANCH_COHORT_1.id,
          postal_code: "170001",
          settlement_name: "Тверь",
          score: "10.0000019",
          rank: 2,
          previous_rank: 4,
          delta_rank: 2,
          history_reason: null,
          can_open: true,
        },
      ],
      excluded_reasons: [{ code: "missing_boundary_reading", count: 2 }],
      my_entry: {
        branch_id: BRANCH_COHORT_1.id,
        postal_code: "170001",
        settlement_name: "Тверь",
        score: "10.0000019",
        rank: 2,
        previous_rank: 4,
        delta_rank: 2,
        history_reason: null,
        can_open: true,
      },
      my_entry_reason: null,
      limit: 25,
      offset: 0,
      total: 30,
    };

    server.use(
      ...setupCatalogHandlers(),
      http.get("/api/v1/leaderboard", ({ request }) => {
        const url = new URL(request.url);
        requestedUrls.push(url);
        const level = url.searchParams.get("level");
        const regionId = url.searchParams.get("region_id");
        const settlementId = url.searchParams.get("settlement_id");

        if (level === "country" && (regionId !== null || settlementId !== null)) {
          return HttpResponse.json(
            {
              error: {
                code: "VALIDATION_ERROR",
                message: "Уровень country не допускает region_id или settlement_id.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000401",
              },
            },
            { status: 422 },
          );
        }
        if (level === "city" && regionId === REGION_PSKOV.id && settlementId === SETTLEMENT_TVER.id) {
          return HttpResponse.json(
            {
              error: {
                code: "VALIDATION_ERROR",
                message: "Населённый пункт не принадлежит региону.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000402",
              },
            },
            { status: 422 },
          );
        }
        const offset = Number(url.searchParams.get("offset") ?? "0");
        return HttpResponse.json({
          ...payload,
          offset,
        });
      }),
    );

    const user = userEvent.setup();
    renderRatingApp(["/rating"]);

    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row");
    expect(within(rows[1]!).getByText("12")).toBeInTheDocument();
    expect(within(rows[2]!).getByText("2")).toBeInTheDocument();
    expect(within(rows[1]!).queryByRole("link")).not.toBeInTheDocument();
    expect(within(rows[2]!).getByRole("link", { name: "170001" })).toHaveAttribute(
      "href",
      `/branches/${BRANCH_COHORT_1.id}`,
    );

    const fullScoreCell = within(rows[1]!).getByTitle("14.123456789");
    expect(fullScoreCell).toHaveTextContent("14,12");
    expect(within(rows[1]!).getByText("—")).toBeInTheDocument();
    expect(within(rows[2]!).getByText("+2")).toBeInTheDocument();
    expect(screen.getByText(/Методология рейтинга \(v1\)/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Вперёд" }));
    await waitFor(() => {
      expect(requestedUrls[requestedUrls.length - 1]?.searchParams.get("offset")).toBe("25");
    });

    await chooseOption(user, screen.getByLabelText("Эталон группы (отделение)"), BRANCH_COHORT_2.id);
    await chooseOption(user, screen.getByLabelText("Направление"), "attention");
    await waitFor(() => {
      const last = requestedUrls[requestedUrls.length - 1];
      expect(last?.searchParams.get("cohort_branch_id")).toBe(BRANCH_COHORT_2.id);
      expect(last?.searchParams.get("direction")).toBe("attention");
      expect(last?.searchParams.get("offset")).toBe("0");
    });

    await user.click(screen.getByRole("button", { name: "Населённый пункт" }));
    await waitFor(() => {
      const last = requestedUrls[requestedUrls.length - 1];
      expect(last?.searchParams.get("level")).toBe("city");
      expect(last?.searchParams.get("region_id")).toBe(REGION_TVER.id);
      expect(last?.searchParams.get("settlement_id")).toBe(SETTLEMENT_TVER.id);
    });

    const beforeSwitchCount = requestedUrls.length;
    await chooseOption(user, screen.getByLabelText("Регион"), REGION_PSKOV.id);
    expect(fieldValue(screen.getByLabelText("Населённый пункт"))).toBe("");
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(requestedUrls).toHaveLength(beforeSwitchCount);

    await chooseOption(user, screen.getByLabelText("Населённый пункт"), SETTLEMENT_PSKOV.id);
    await waitFor(() => {
      const last = requestedUrls[requestedUrls.length - 1];
      expect(last?.searchParams.get("region_id")).toBe(REGION_PSKOV.id);
      expect(last?.searchParams.get("settlement_id")).toBe(SETTLEMENT_PSKOV.id);
    });

    await user.click(screen.getByRole("button", { name: "Россия (доступная сеть)" }));
    expect(screen.queryByLabelText("Регион")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Населённый пункт")).not.toBeInTheDocument();
    await chooseOption(user, screen.getByLabelText("Метрика сравнения"), "deviation_pct");
    await waitFor(() => {
      const last = requestedUrls[requestedUrls.length - 1];
      expect(last?.searchParams.get("level")).toBe("country");
      expect(last?.searchParams.get("metric")).toBe("deviation_pct");
      expect(last?.searchParams.get("region_id")).toBeNull();
      expect(last?.searchParams.get("settlement_id")).toBeNull();
    });
  });

  it("handles insufficient cohort without fabricating ranks, displays my_entry_reason, and exports leaderboard with current filters", async () => {
    const exportedRequests: string[] = [];
    const createObjectUrlMock = vi.fn(() => "blob:http://localhost/lb-export-1");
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

    const insufficientPayload: LeaderboardSchema = {
      methodology_version: "v1",
      source_revision: 5,
      is_demo: true,
      scope_label: "Доступная сеть",
      cohort_label: "Городское · 40 ч/нед. · 100–250 м²",
      eligible_count: 3,
      excluded_count: 4,
      status: "insufficient",
      rows: [],
      excluded_reasons: [
        { code: "missing_visitors", count: 2 },
        { code: "estimated_readings", count: 2 },
      ],
      my_entry: null,
      my_entry_reason: "outside_cohort",
      limit: 25,
      offset: 0,
      total: 0,
    };

    server.use(
      ...setupCatalogHandlers(),
      http.get("/api/v1/leaderboard", () => HttpResponse.json(insufficientPayload)),
      http.get("/api/v1/exports/leaderboard", ({ request }) => {
        exportedRequests.push(request.url);
        return new HttpResponse("xlsx-binary", {
          status: 200,
          headers: {
            "Content-Type":
              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "Content-Disposition": 'attachment; filename="leaderboard_2026-10.xlsx"',
          },
        });
      }),
    );

    const user = userEvent.setup();
    renderRatingApp(["/rating"]);

    expect(
      await screen.findByText(/Недостаточно сопоставимых отделений для назначения мест/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByText(/Отделение относится к другой сопоставимой группе/)).toBeInTheDocument();
    expect(screen.getByText(/Нет данных о посещаемости за месяц — 2/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Экспорт рейтинга (XLSX)" }));
    expect(
      await screen.findByText(/Файл «leaderboard_2026-10\.xlsx» загружен\./),
    ).toBeInTheDocument();
    const url = new URL(exportedRequests[0]!);
    expect(url.searchParams.get("format")).toBe("xlsx");
    expect(url.searchParams.get("level")).toBe("country");
    expect(url.searchParams.get("cohort_branch_id")).toBe(BRANCH_COHORT_1.id);
    expect(revokeObjectUrlMock).toHaveBeenCalledWith("blob:http://localhost/lb-export-1");
  });

  it.each(["water", "custom"] as const)("normalizes incompatible metrics for %s before requesting the leaderboard", async (kind) => {
    const requests: URL[] = [];
    const resource: ResourceTypeSchema = kind === "water" ? RESOURCE_WATER : {
      ...RESOURCE_ELEC, id: "44444444-4444-4444-8444-444444444405",
      code: "solid_fuel", name: "Твёрдое топливо", analytic_kind: "custom",
    };
    server.use(
      http.get("/api/v1/catalogs/resource-types", () => HttpResponse.json({
        items: [resource], total: 1, limit: 100, offset: 0, revision: 1,
      })),
      ...setupCatalogHandlers(),
      http.get("/api/v1/leaderboard", ({ request }) => {
        requests.push(new URL(request.url));
        return HttpResponse.json({
          methodology_version: "v1", source_revision: 1, is_demo: true,
          scope_label: "Доступная сеть", cohort_label: "Группа", eligible_count: 0,
          excluded_count: 0, status: "insufficient", rows: [], excluded_reasons: [],
          my_entry: null, my_entry_reason: null, total: 0, limit: 25, offset: 0,
        });
      }),
    );
    renderRatingApp([`/rating?resource_id=${resource.id}&metric=${kind === "water" ? "intensity_area" : "deviation_pct"}`]);
    await waitFor(() => expect(requests.length).toBeGreaterThan(0));
    const metric = kind === "water" ? "intensity_visitors" : "intensity_area";
    expect(requests.every((url) => url.searchParams.get("metric") === metric)).toBe(true);
    expect(fieldValue(screen.getByLabelText("Метрика сравнения"))).toBe(metric);
    expect(screen.queryByRole("option", { name: kind === "water" ? "Удельное потребление на м²" : "Отклонение от ожидаемого (%)" })).not.toBeInTheDocument();
  });

  it("renders friendly server validation errors and 404 for foreign geography", async () => {
    server.use(
      ...setupCatalogHandlers(),
      http.get("/api/v1/leaderboard", ({ request }) => {
        const url = new URL(request.url);
        if (url.searchParams.get("resource_id") === RESOURCE_WATER.id) {
          return HttpResponse.json(
            {
              error: {
                code: "METRIC_RESOURCE_MISMATCH",
                message: "Метрика intensity_area не применима к ресурсу Вода.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000403",
              },
            },
            { status: 422 },
          );
        }
        return HttpResponse.json(
          {
            error: {
              code: "NOT_FOUND",
              message: "Территория вне области доступа.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000404",
            },
          },
          { status: 404 },
        );
      }),
    );

    renderRatingApp([`/rating?resource_id=${RESOURCE_WATER.id}&metric=intensity_area`]);
    expect(
      await screen.findByText(/Метрика intensity_area не применима к ресурсу Вода/),
    ).toBeInTheDocument();

    cleanup();
    renderRatingApp([`/rating?level=region&region_id=${REGION_TVER.id}`]);
    expect(await screen.findByText("Не найдено · 404")).toBeInTheDocument();
  });
});
