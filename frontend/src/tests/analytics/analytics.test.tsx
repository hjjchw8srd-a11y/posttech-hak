import { workflowHandlers } from "../shared/workflowHandlers";
import { chooseOption, fieldValue } from "../shared/chooseOption";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { RouterProvider } from "react-router";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { AppProviders } from "../../app/providers";
import { createAppRouter } from "../../app/router";
import { AnalyticsPage } from "../../features/analytics/AnalyticsPage";
import { BenefitCalculator } from "../../features/analytics/BenefitCalculator";
import type {
  AnomalyListSchema,
  ConsumptionListSchema,
  DashboardSchema,
  RecommendationListSchema,
} from "../../features/analytics/analyticsApi";
import { LegacyOverviewPage as OverviewPage } from "../../features/analytics/OverviewPage";
import type {
  BranchSchema,
  RegionSchema,
  SettlementSchema,
} from "../../features/branches/branchesApi";
import type { LeaderboardSchema } from "../../features/leaderboard/leaderboardApi";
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

const BRANCH_FOREIGN: BranchSchema = {
  ...BRANCH_1,
  id: "55555555-5555-4555-8555-555555555599",
  postal_code: "180099",
  settlement_id: SETTLEMENT_PSKOV.id,
  address: "г. Псков, ул. Октябрьская, д. 9",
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

function setupCommonCatalogHandlers(user = MANAGER_USER) {
  return [
    http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
    http.get("/api/v1/auth/me", () =>
      HttpResponse.json(user, { headers: { ETag: '"1"' } }),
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
        items: [BRANCH_1, BRANCH_FOREIGN],
        total: 2,
        limit: 100,
        offset: 0,
        revision: 1,
      }),
    ),
    http.get("/api/v1/catalogs/resource-types", () =>
      HttpResponse.json({
        items: [RESOURCE_ELEC, RESOURCE_WATER],
        total: 2,
        limit: 100,
        offset: 0,
        revision: 1,
      }),
    ),
  ];
}

it("loads a staff member's own forecast at the latest available month without loading the leaderboard", async () => {
  const leaderboardRequest = vi.fn(() => new HttpResponse(null, { status: 403 }));
  server.use(
    ...setupCommonCatalogHandlers({
      ...MANAGER_USER,
      role_code: "employee",
      primary_branch_id: BRANCH_1.id,
    }),
    http.get(`/api/v1/branches/${BRANCH_1.id}/dataset`, () => HttpResponse.json({
      branch_code: "OPS-0304",
      dataset_version: "2.1",
      months: ["2025-11", "2025-12"],
      passport: {},
      items: [
        { resource: "gas", unit: "m3", actual: "0", cost_rub: "0", forecast: "34.2", forecast_source: "gas" },
        { resource: "personnel", unit: "RUB", actual: "114223.69", cost_rub: "114223.69", forecast: null, forecast_source: null },
      ],
    })),
    http.get("/api/v1/analytics/dashboard", () => new HttpResponse(null, { status: 500 })),
    http.get("/api/v1/analytics/recommendations", () => HttpResponse.json({ items: [] })),
    http.get("/api/v1/leaderboard", leaderboardRequest),
  );

  renderAnalyticsApp(["/"]);
  const panel = (await screen.findByRole("heading", { name: "Факт и прогноз ОПС OPS-0304" }))
    .closest("section")!;
  expect(screen.getByLabelText("Период")).toHaveValue("2025-12");
  expect(within(panel).getByText("0 м³")).toBeInTheDocument();
  expect(within(panel).getByText("34,2 м³")).toBeInTheDocument();
  expect(within(panel).getByText("Нет прогноза")).toBeInTheDocument();
  expect(screen.queryByText("Краткий рейтинг отделений")).not.toBeInTheDocument();
  expect(leaderboardRequest).not.toHaveBeenCalled();
});

it.each([RESOURCE_ELEC, RESOURCE_WATER])("shows the receipt month's overspend for $code before optional forecasting", async (resource) => {
  const month = "2025-12";
  let releaseCatalog = () => {};
  const catalogReady = new Promise<void>((resolve) => { releaseCatalog = resolve; });
  let stored = false;
  const quote = {
    resource_type_id: resource.id, month, quantity: "650", cost_rub: "124.55", version: 1,
  };
  const save = vi.fn(async ({ request }: { request: Request }) => {
    expect(new URL(request.url).searchParams.get("month")).toBe(month);
    expect(await request.json()).toEqual({ quantity: "650", cost_rub: "124.55" });
    stored = true;
    return HttpResponse.json(quote);
  });
  const calculate = vi.fn(() => HttpResponse.json({
    month: "2026-01", quantity: "34.2", unit: "kwh", cost_rub: "120.22", reason: null,
  }));
  const expectation = (request: Request, electric: boolean) => {
    const params = new URL(request.url).searchParams;
    const result = {
      month: params.get("month"),
      quantity: "500",
      actual_quantity: stored && params.get("month") === month ? "650" : null,
    };
    if (!electric) expect(params.get("resource_type_id")).toBe(resource.id);
    return HttpResponse.json(electric
      ? { ...result, deviation_kwh: result.actual_quantity ? "150" : null, equipment_kwh: "0", equipment: [] }
      : { ...result, unit: resource.unit, deviation_quantity: result.actual_quantity ? "150" : null });
  };
  server.use(
    ...setupCommonCatalogHandlers({ ...MANAGER_USER, role_code: "employee", primary_branch_id: BRANCH_1.id }),
    http.get(`/api/v1/branches/${BRANCH_1.id}/dataset`, () => HttpResponse.json(null)),
    http.get("/api/v1/analytics/dashboard", () => new HttpResponse(null, { status: 500 })),
    http.get("/api/v1/analytics/recommendations", () => HttpResponse.json({ items: [] })),
    http.get(`/api/v1/branches/${BRANCH_1.id}/receipts`, () => HttpResponse.json(stored ? [quote] : [])),
    http.put(`/api/v1/branches/${BRANCH_1.id}/receipts/${resource.id}`, save),
    http.get(`/api/v1/branches/${BRANCH_1.id}/electricity-expectation`, ({ request }) => expectation(request, true)),
    http.get(`/api/v1/branches/${BRANCH_1.id}/receipt-expectation`, ({ request }) => expectation(request, false)),
    http.get(`/api/v1/branches/${BRANCH_1.id}/receipt-forecast`, calculate),
  );
  server.use(http.get("/api/v1/catalogs/resource-types", async () => {
    await catalogReady;
    return HttpResponse.json({ items: [RESOURCE_ELEC, RESOURCE_WATER], revision: 1 });
  }));
  const user = userEvent.setup();
  renderAnalyticsApp(["/"]);
  await user.click(await screen.findByText("Квитанция за месяц"));
  await user.click(screen.getByRole("button", { name: "Загрузить таблицу" }));
  const upload = screen.getByLabelText("Файл таблицы (Excel или CSV)");
  expect(upload).toBeDisabled();
  releaseCatalog();
  await waitFor(() => expect(upload).toBeEnabled());
  fireEvent.change(screen.getByLabelText("Месяц квитанции"), { target: { value: month } });
  await chooseOption(user, screen.getByLabelText("Ресурс квитанции"), resource.id);

  const cost = await screen.findByRole("textbox", { name: "Начислено, ₽" });
  await user.type(cost, "124,55");
  await user.type(screen.getByRole("textbox", { name: `Расход за месяц, ${resource.unit_label}` }), "650");
  await user.click(screen.getByRole("button", { name: "Подтвердить данные квитанции" }));
  await screen.findByText("Данные квитанции сохранены.");
  expect(await screen.findByText(`Перерасход за месяц — 150 ${resource.unit_label}`)).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: `${resource.name} за ${month}` })).toBeInTheDocument();
  expect(calculate).not.toHaveBeenCalled();

  await user.click(screen.getByText("Прогноз на следующий месяц", { exact: true }));
  await user.click(screen.getByRole("button", { name: "Рассчитать прогноз на следующий месяц" }));
  expect(await screen.findByText("Прогноз на 2026-01")).toBeInTheDocument();
  expect(screen.getByText(`34,2 ${resource.unit_label}`, { exact: false })).toBeInTheDocument();
  expect(save).toHaveBeenCalledTimes(1);
  expect(calculate).toHaveBeenCalledTimes(1);
});

function renderAnalyticsApp(initialEntries: string[]) {
  const apiClient = createApiClient({ retryDelaysMs: [0, 0] });
  const queryClient = createAppQueryClient();
  const router = createAppRouter({
    pages: {
      overview: <OverviewPage />,
      analytics: <AnalyticsPage />,
    },
    memoryInitialEntries: initialEntries,
  });
  return render(
    <AppProviders apiClient={apiClient} queryClient={queryClient}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
}

it.each([undefined, "2025-11"])("uses available benefit readings and preserves explicit month %s", async (requestedMonth) => {
  const periodRequest = vi.fn(() => HttpResponse.json({ month: "2025-12", has_actual: true }));
  const benefitRequest = vi.fn(({ request }: { request: Request }) => {
    const month = new URL(request.url).searchParams.get("month");
    return HttpResponse.json({ items: [{ branch_label: "170001", resource: "electricity", resource_name: "Электроэнергия", unit: "kwh", month, mode: "actual", is_demo: false, quantity: "620", expected: "500", excess: "120", tariff: "1.2", tariff_status: "single", amount_rub: "144.00", saving_rub: "144.00", fraction_pct: 100, peer_count: 5, leader_label: null, denominator: "общая площадь", reason: null, evidence: null, hypothesis: null, action: null }] });
  });
  server.use(...setupCommonCatalogHandlers({ ...MANAGER_USER, role_code: "employee", primary_branch_id: BRANCH_1.id }),
    http.get("/api/v1/analytics/benefit-period", periodRequest),
    http.get("/api/v1/analytics/benefit", benefitRequest));
  const router = createAppRouter({ pages: { overview: <BenefitCalculator branchId={BRANCH_1.id} /> }, memoryInitialEntries: [requestedMonth ? `/?month=${requestedMonth}` : "/"] });
  render(<AppProviders apiClient={createApiClient({ retryDelaysMs: [0, 0] })} queryClient={createAppQueryClient()}><RouterProvider router={router} /></AppProviders>);
  expect(await screen.findByText("620 кВт·ч")).toBeInTheDocument();
  expect(screen.getByLabelText("Месяц")).toHaveValue(requestedMonth ?? "2025-12");
  expect(screen.getByText(/Ориентир — сопоставимое отделение своей сети\./)).toBeInTheDocument();
  expect(periodRequest).toHaveBeenCalledTimes(requestedMonth ? 0 : 1);
  expect(benefitRequest.mock.calls.every(([argument]) => new URL(argument.request.url).searchParams.get("month") === (requestedMonth ?? "2025-12"))).toBe(true);
  fireEvent.change(screen.getByLabelText("Месяц"), { target: { value: "2025-10" } });
  await waitFor(() => expect(router.state.location.search).toContain("month=2025-10"));
  await router.navigate("/?month=2025-09");
  await waitFor(() => expect(screen.getByLabelText("Месяц")).toHaveValue("2025-09"));
});

it("keeps heat consumption visible when there is no separate charge", async () => {
  server.use(
    ...setupCommonCatalogHandlers({ ...MANAGER_USER, role_code: "employee", primary_branch_id: BRANCH_1.id }),
    http.get("/api/v1/analytics/benefit", () => HttpResponse.json({ items: [{
      branch_label: "900304", resource: "heat", resource_name: "Тепловая энергия", unit: "gcal",
      month: "2025-01", mode: "actual", is_demo: false, quantity: "8.272", expected: "4.13",
      excess: "4.142", tariff: null, tariff_status: "not_billed", amount_rub: "0.00",
      saving_rub: "0.00", fraction_pct: 100, peer_count: 4, leader_label: null,
      denominator: "общая площадь", reason: null, evidence: null, hypothesis: null, action: null,
    }] })),
  );
  const router = createAppRouter({
    pages: { overview: <BenefitCalculator branchId={BRANCH_1.id} /> },
    memoryInitialEntries: ["/?month=2025-01"],
  });
  render(<AppProviders apiClient={createApiClient()} queryClient={createAppQueryClient()}>
    <RouterProvider router={router} />
  </AppProviders>);
  expect(await screen.findByText("Нет отдельного начисления")).toBeVisible();
  expect(screen.getByText(/^За тепло нет отдельного счёта\./)).toBeVisible();
  expect(screen.getByText("8,27 Гкал")).toBeVisible();
  expect(screen.getByText("4,14 Гкал")).toBeVisible();
  expect(screen.queryByText(/перерасход × тариф/)).not.toBeInTheDocument();
});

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

describe("FE-04 OverviewPage and AnalyticsPage", () => {
  it("renders dashboard KPIs without converting null to 0, renders recommendation details, respects can_open, and shows own branch outside TOP10", async () => {
    const dashboard: DashboardSchema = {
      month: "2026-10",
      branch_count: 12,
      total_cost_rub: null,
      known_total_rub: "184500.00",
      complete_count: 10,
      total_count: 12,
      costs: [
        {
          resource_id: RESOURCE_ELEC.id,
          name: "Электроэнергия",
          quantity: "15200",
          unit: "kwh",
          cost_rub: "91200.00",
          known_total_rub: "91200.00",
          quality: "complete",
          reason: null,
        },
        {
          resource_id: RESOURCE_WATER.id,
          name: "Вода",
          quantity: null,
          unit: "m3",
          cost_rub: null,
          known_total_rub: "12300.00",
          quality: "partial",
          reason: "tariff_gap",
        },
      ],
      dynamics: [
        {
          month: "2026-09",
          cost_rub: "210000.00",
          known_total_rub: "210000.00",
          quality: "complete",
        },
        {
          month: "2026-10",
          cost_rub: null,
          known_total_rub: "184500.00",
          quality: "partial",
        },
      ],
      anomalies_count: 1,
      potential_saving_rub: null,
      saving_known_total_rub: "3000.00",
      overdue_count: 2,
      attention: [
        {
          branch_id: BRANCH_1.id,
          postal_code: "170001",
          reason: "missing_boundary_reading",
          can_open: true,
        },
        {
          branch_id: BRANCH_FOREIGN.id,
          postal_code: "180099",
          reason: "tariff_gap",
          can_open: false,
        },
      ],
      quality: "partial",
      source_revision: 7,
      methodology_version: "v1",
      is_demo: true,
    };

    const recommendations: RecommendationListSchema = {
      items: [
        {
          id: "rec-1",
          anomaly_key: "anom-1",
          branch_id: BRANCH_1.id,
          resource_id: RESOURCE_ELEC.id,
          month: "2026-10",
          problem: "Электроэнергия выше ожидаемого на 25%",
          observed: "2500",
          expected: "2000",
          deviation_pct: "25.00",
          hypothesis: "Возможна работа освещения вне рабочего графика.",
          action: "Проверить расписание освещения и реле времени.",
          potential_saving_rub: "3000.00",
          formula: "(observed - expected) * tariff_price",
          assumptions: [
            "Устранение всего отклонения сверх медианы группы",
            "Неизменная ставка тарифа 6.00 RUB",
          ],
          reason: null,
          method_version: "v1",
          source_revision: 7,
          quality: "complete",
        },
      ],
      total: 1,
      limit: 1,
      offset: 0,
      revision: 7,
    };

    const top10Rows = Array.from({ length: 10 }, (_, idx) => ({
      branch_id: `55555555-5555-4555-8555-0000000000${String(idx + 1).padStart(2, "0")}`,
      postal_code: `17010${idx}`,
      settlement_name: "Тверь",
      score: `${8 + idx}.50`,
      rank: idx + 1,
      previous_rank: null,
      delta_rank: null,
      history_reason: "not_comparable_history",
      can_open: true,
    }));

    const compactLeaderboard: LeaderboardSchema = {
      methodology_version: "v1",
      source_revision: 7,
      is_demo: true,
      scope_label: "Доступная сеть",
      cohort_label: "Городское · 40 ч/нед. · 100–250 м²",
      eligible_count: 14,
      excluded_count: 0,
      status: "complete",
      rows: top10Rows,
      excluded_reasons: [],
      my_entry: {
        branch_id: BRANCH_1.id,
        postal_code: "170001",
        settlement_name: "Тверь",
        score: "19.25",
        rank: 14,
        previous_rank: null,
        delta_rank: null,
        history_reason: "not_comparable_history",
        can_open: true,
      },
      my_entry_reason: null,
      limit: 10,
      offset: 0,
      total: 14,
    };

    server.use(
      ...setupCommonCatalogHandlers(),
      http.get("/api/v1/analytics/dashboard", () => HttpResponse.json(dashboard)),
      http.get("/api/v1/analytics/recommendations", () => HttpResponse.json(recommendations)),
      http.get("/api/v1/leaderboard", () => HttpResponse.json(compactLeaderboard)),
    );

    renderAnalyticsApp(["/"]);

    expect(await screen.findByText("Обзор сети")).toBeInTheDocument();
    expect(await screen.findByText(/Неполный итог: нет подтверждённых расходов по 2 из 12 записей/)).toBeInTheDocument();
    expect(screen.getByText(/Известно по части рекомендаций: 3000\.00 ₽/)).toBeInTheDocument();
    expect(screen.queryByText(/^0 ₽$/)).not.toBeInTheDocument();

    const resourcesCard = screen.getByRole("heading", { name: "Расходы по категориям" }).closest("article")!;
    const partialResource = within(resourcesCard).getByText("Вода").closest("details")!;
    const partialSummary = partialResource.querySelector("summary")!;
    expect(partialSummary).toHaveTextContent(/12\s300\s₽/);
    expect(partialSummary).toHaveTextContent("Неполный итог");
    expect(partialSummary).not.toHaveTextContent("Недостаточно данных");
    expect(within(partialResource).getByRole("link", { name: "Проверить данные: Вода" })).toHaveAttribute(
      "href", `/analytics?month=2026-10&resource_id=${RESOURCE_WATER.id}&tab=consumption`,
    );

    const summaryTable = await screen.findByRole("table", {
      name: "Табличное резюме динамики расходов",
    });
    expect(within(summaryTable).getByText("2026-09")).toBeInTheDocument();
    expect(within(summaryTable).getByText("Недостаточно данных")).toBeInTheDocument();

    const attentionCard = screen
      .getByRole("heading", { name: /Приоритеты внимания/ })
      .closest("article")!;
    const attentionLink = within(attentionCard).getByRole("link", { name: "Отделение 170001" });
    expect(attentionLink).toHaveAttribute("href", `/branches/${BRANCH_1.id}`);
    expect(within(attentionCard).getByText("Отделение 180099")).toBeInTheDocument();
    expect(within(attentionCard).queryByRole("link", { name: "Отделение 180099" })).not.toBeInTheDocument();

    expect(screen.getByText(/Электроэнергия выше ожидаемого на 25%/)).toBeInTheDocument();
    expect(screen.getByText(/Возможна работа освещения вне рабочего графика/)).toBeInTheDocument();
    expect(screen.getByText(/Как оцениваем экономию/)).toBeInTheDocument();
    expect(screen.queryByText(/round_half_up/)).not.toBeInTheDocument();
    expect(screen.getByText(/Неизменная ставка тарифа 6\.00 RUB/)).toBeInTheDocument();

    expect(await screen.findByText("Отдельно (вне ТОП-10)")).toBeInTheDocument();
    expect(screen.getByText(/Место 14 из 14/)).toBeInTheDocument();
  });

  it("resets settlement when region changes, shows 422 period error, renders anomalies/recommendations, and exports consumption with matching filters", async () => {
    const seenConsumptionQueries: Array<{ regionId: string | null; settlementId: string | null; month: string | null }> = [];
    const seenExportUrls: string[] = [];

    const consumptionPayload: ConsumptionListSchema = {
      items: [
        {
          branch_id: BRANCH_1.id,
          resource_id: RESOURCE_ELEC.id,
          month: "2026-10",
          quantity: "1500",
          cost_rub: null,
          intensity_area: "10.00",
          intensity_visitors: null,
          expected: "1200",
          deviation_pct: "25.00",
          quality: "partial",
          reason: "tariff_boundary_reading_missing",
        },
      ],
      total: 1,
      limit: 25,
      offset: 0,
      revision: 8,
    };

    const anomaliesPayload: AnomalyListSchema = {
      items: [
        {
          id: "anom-10",
          branch_id: BRANCH_1.id,
          resource_id: RESOURCE_ELEC.id,
          month: "2026-10",
          observed: "1500",
          expected: "1200",
          deviation_pct: "25.00",
          method: "peer_median_v1",
          source_revision: 8,
          quality: "complete",
        },
      ],
      total: 1,
      limit: 25,
      offset: 0,
      revision: 8,
    };

    const recommendationsPayload: RecommendationListSchema = {
      items: [
        {
          id: "rec-10",
          anomaly_key: "anom-10",
          branch_id: BRANCH_1.id,
          resource_id: RESOURCE_ELEC.id,
          month: "2026-10",
          problem: "Перерасход электроэнергии на 25%",
          observed: "1500",
          expected: "1200",
          deviation_pct: "25.00",
          hypothesis: "Нарушен режим отключения оборудования.",
          action: "Провести осмотр щитка и таймеров.",
          potential_saving_rub: null,
          formula: "variable_tariff",
          assumptions: ["Учтён переменный тариф в месяце"],
          reason: "variable_tariff_estimate_unavailable",
          method_version: "v1",
          source_revision: 8,
          quality: "partial",
        },
      ],
      total: 1,
      limit: 25,
      offset: 0,
      revision: 8,
    };

    const createObjectUrlMock = vi.fn(() => "blob:http://localhost/export-consumption-1");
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
      ...setupCommonCatalogHandlers(),
      http.get("/api/v1/analytics/consumption", ({ request }) => {
        const url = new URL(request.url);
        const month = url.searchParams.get("month");
        seenConsumptionQueries.push({
          regionId: url.searchParams.get("region_id"),
          settlementId: url.searchParams.get("settlement_id"),
          month,
        });
        if (month === "2026-11") {
          return HttpResponse.json(
            {
              error: {
                code: "PERIOD_NOT_CLOSED",
                message: "Период 2026-11 ещё не закрыт для расчёта аналитики.",
                details: [],
                request_id: "00000000-0000-4000-8000-000000000301",
              },
            },
            { status: 422 },
          );
        }
        return HttpResponse.json(consumptionPayload);
      }),
      http.get("/api/v1/analytics/anomalies", () => HttpResponse.json(anomaliesPayload)),
      http.get("/api/v1/analytics/recommendations", () => HttpResponse.json(recommendationsPayload)),
      http.get("/api/v1/exports/consumption", ({ request }) => {
        seenExportUrls.push(request.url);
        return new HttpResponse("branch_id,quantity\n170001,1500\n", {
          status: 200,
          headers: {
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": 'attachment; filename="consumption_2026-10.csv"',
          },
        });
      }),
    );

    const user = userEvent.setup();
    renderAnalyticsApp(["/analytics"]);

    expect(await screen.findByText(/1\s500 кВт·ч/, {}, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByText(/Отсутствует показание на границе смены тарифа/)).toBeInTheDocument();

    const regionSelect = screen.getByLabelText("Регион");
    const settlementSelect = screen.getByLabelText("Населённый пункт");

    await chooseOption(user, regionSelect, REGION_TVER.id);
    await chooseOption(user, settlementSelect, SETTLEMENT_TVER.id);
    await waitFor(() => {
      expect(seenConsumptionQueries).toContainEqual({
        regionId: REGION_TVER.id,
        settlementId: SETTLEMENT_TVER.id,
        month: "2026-10",
      });
    });

    await chooseOption(user, regionSelect, REGION_PSKOV.id);
    expect(fieldValue(settlementSelect)).toBe("");
    await waitFor(() => {
      const last = seenConsumptionQueries[seenConsumptionQueries.length - 1];
      expect(last).toEqual({
        regionId: REGION_PSKOV.id,
        settlementId: null,
        month: "2026-10",
      });
    });

    await user.click(screen.getByRole("button", { name: "Экспорт потребления (CSV)" }));
    expect(await screen.findByText(/Файл «consumption_2026-10\.csv» загружен\./)).toBeInTheDocument();
    expect(seenExportUrls).toHaveLength(1);
    const exportedUrl = new URL(seenExportUrls[0]!);
    expect(exportedUrl.searchParams.get("format")).toBe("csv");
    expect(exportedUrl.searchParams.get("region_id")).toBe(REGION_PSKOV.id);
    expect(exportedUrl.searchParams.get("settlement_id")).toBeNull();
    expect(revokeObjectUrlMock).toHaveBeenCalledWith("blob:http://localhost/export-consumption-1");

    await user.click(screen.getByRole("tab", { name: "Аномалии" }));
    expect(await screen.findByText("peer_median_v1")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "Рекомендации" }));
    expect(await screen.findByText(/Перерасход электроэнергии на 25%/)).toBeInTheDocument();
    expect(screen.getByText(/Переменный тариф не позволяет оценить экономию/)).toBeInTheDocument();
  });

  it("displays explicit backend error when period is not closed (422)", async () => {
    server.use(
      ...setupCommonCatalogHandlers(),
      http.get("/api/v1/analytics/consumption", () =>
        HttpResponse.json(
          {
            error: {
              code: "PERIOD_NOT_CLOSED",
              message: "Период 2026-11 ещё не закрыт для расчёта аналитики.",
              details: [],
              request_id: "00000000-0000-4000-8000-000000000301",
            },
          },
          { status: 422 },
        ),
      ),
    );

    renderAnalyticsApp(["/analytics?month=2026-11"]);
    expect(
      await screen.findByText(/Период 2026-11 ещё не закрыт для расчёта аналитики/),
    ).toBeInTheDocument();
  });
});
