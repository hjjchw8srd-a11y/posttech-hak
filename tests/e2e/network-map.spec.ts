import { fillLogin } from "./support/login";
import { expect, test, type Page } from "../../frontend/node_modules/@playwright/test";
import { randomUUID } from "node:crypto";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { E2EStack, REPO_ROOT } from "./support/stack";

const stack = new E2EStack({ backendPort: 18064, frontendPort: 15184 });
test.beforeAll(async () => { await stack.start(); });
test.afterAll(async () => { await stack.stop(); });

async function login(page: Page, role: string) {
  await page.goto(`${stack.origin}/login`);
  await fillLogin(page, role);
  await expect(page.getByRole("button", { name: "Профиль", exact: true })).toBeVisible();
  await expect(page.locator(".map-kpis")).toBeVisible();
}

test("Карта: иерархия, совпадающие координаты, поиск и возврат из карточки", async ({ page }) => {
  const errors: string[] = [];
  const overviewRequests: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", request => overviewRequests.push(new URL(request.url()).pathname));
  await login(page, "Владелец сети ОПС");
  await expect(page.getByRole("heading", { name: "Расходы за месяц" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Основные проблемы" })).toBeVisible();
  await expect(page.locator(".map-pie-critical").first()).toBeVisible();
  await expect(page.locator(".map-pie-critical").first()).toHaveCSS("border-top-color", "rgb(255, 255, 255)");
  await expect(page.getByLabel("Поиск региона, города, ОПС или сети")).toHaveCSS("border-radius", "12px");
  expect(overviewRequests.filter(path => /^\/api\/v1\/(branches|analytics|leaderboard|network-map\/top)(?:\/|$)/.test(path))).toEqual([]);
  const magadan = page.locator('[data-region-iso="RU-MAG"]');
  await expect(magadan).toBeAttached();
  await magadan.dispatchEvent("click");
  await expect(magadan).toHaveAttribute("stroke", "#000000");
  expect(new URL(page.url()).searchParams.has("region_id")).toBe(false);
  await page.getByRole("navigation", { name: "Географическая навигация" }).getByRole("button", { name: "Россия" }).click();
  await expect(magadan).toHaveAttribute("stroke", "#96afc5");
  const search = page.getByLabel("Поиск региона, города, ОПС или сети");
  await search.fill("Тверская область");
  await expect(page.locator(".map-search-results button").first()).toBeVisible();
  await page.getByRole("button", { name: "Найти на карте", exact: true }).click();
  await expect.poll(() => new URL(page.url()).searchParams.get("region_id")).not.toBeNull();
  const tver = page.locator('[data-region-iso="RU-TVE"]');
  await expect(tver).toHaveAttribute("stroke", "#000000");
  await search.fill("Тверь");
  await expect(page.locator(".map-search-results button").first()).toContainText("Тверь");
  await search.press("Enter");
  await expect.poll(() => new URL(page.url()).searchParams.get("settlement_id")).not.toBeNull();
  await expect(tver).toHaveAttribute("stroke", "#000000");
  await expect(page.locator(".map-main-column")).toHaveAttribute("aria-busy", "false");
  await expect(page.locator(".leaflet-zoom-anim")).toHaveCount(0);
  await expect(page.locator('[data-region-iso="RU-IRK"]')).toHaveAttribute("aria-label", "Иркутская область");
  await expect(page.locator(".map-pie").first()).toHaveCSS("background-image", /conic-gradient/);
  await expect(page.locator('.map-pie-marker[data-node-kind="branch"]').first()).toBeVisible();
  await expect(page.locator(".network-map-canvas")).toHaveAttribute("data-moving", "false");
  await page.locator('.map-pie-marker[data-node-kind="branch"]').first().hover();
  await expect(page.locator(".map-status-tooltip")).toHaveCSS("border-radius", "14px");
  await expect(page.locator(".map-status-tooltip")).toHaveCSS("font-family", await search.evaluate(element => getComputedStyle(element).fontFamily));
  await page.getByRole("button", { name: "Приблизить карту", exact: true }).click();
  await expect(page.locator(".map-pin-marker").first()).toBeVisible();
  await expect(page.locator(".network-map-canvas")).toHaveAttribute("data-moving", "false");
  await page.getByRole("button", { name: "Отдалить карту", exact: true }).click();
  await expect(page.locator('.map-pie-marker[data-node-kind="branch"]').first()).toBeVisible();
  await page.locator('.map-pie-marker[data-node-kind="branch"]').first().click();
  await expect(page.locator(".leaflet-zoom-anim")).toHaveCount(0);
  await expect(page.locator(".map-pin-marker").first()).toBeVisible();
  expect(await page.locator(".map-pin-marker").count()).toBeGreaterThan(1);
  expect(await page.locator(".map-spider-link").count()).toBeGreaterThan(1);
  await expect(page.locator(".network-map-canvas")).toHaveAttribute("data-moving", "false");
  await page.locator(".network-map-stage").screenshot({ path: join(REPO_ROOT, "outputs", "map-review", "map-pins-r2.png") });
  await page.locator(".map-pin-marker").first().click();
  await expect(page).toHaveURL(/\/branches\//);
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Расходы за месяц" })).toBeVisible();
  await expect(page.locator(".leaflet-control-attribution")).toHaveCount(0);
  const month = await page.locator("#map-month").inputValue();
  await expect(page.getByRole("link", { name: "Рейтинг", exact: true })).toBeVisible();
  await page.goto(`${stack.origin}/rating?month=${month}`);
  const heatRanking = page.getByText("Топ-5 отделений по теплу", { exact: true });
  await expect(heatRanking).toBeVisible();
  expect(overviewRequests).not.toContain("/api/v1/network-map/top");
  await heatRanking.click();
  await expect(page.locator(".heat-ranking-list li")).toHaveCount(5);
  expect(errors).toEqual([]);
});

test("Карта: сотрудник получает своё ОПС, инженер видит назначенное отделение до появления заявки", async ({ browser }) => {
  const employeeContext = await browser.newContext();
  const engineerContext = await browser.newContext();
  const employee = await employeeContext.newPage();
  const engineer = await engineerContext.newPage();
  try {
    await login(employee, "Сотрудник отделения");
    await expect(employee.getByRole("article", { name: "Выбранное отделение" })).toBeVisible();
    const own = await (await employee.request.get(`${stack.origin}/api/v1/network-map?month=2025-12`)).json();
    expect(own.nodes[0].status).not.toBe("unknown");
    expect(own.nodes[0].assessment_note).toContain("Фактические данные:");
    await expect(employee.locator(".map-object-meta")).not.toContainText("Место:");
    expect((await (await employee.request.get(`${stack.origin}/api/v1/network-map?month=2025-12`)).json()).branch_count).toBe(1);
    await expect(employee.getByLabel("Поиск региона, города, ОПС или сети")).toHaveCount(0);
    await expect(employee.getByRole("region", { name: "Квитанция за месяц" })).toHaveCount(0);
    await expect(employee.getByRole("link", { name: "Квитанции", exact: true })).toBeVisible();
    await employee.goto(`${stack.origin}/?month=2026-11`);
    await expect(employee.getByRole("article", { name: "Выбранное отделение" }))
      .toContainText("За выбранный месяц нет фактических показаний.");
    await employee.getByText("Как определяется цвет", { exact: true }).click();
    await expect(employee.getByText(/медиану удельного расхода минимум пяти других/)).toBeVisible();
    await employee.goto(`${stack.origin}/analytics?tab=consumption&month=2026-11`);
    await expect(employee.getByRole("cell", { name: "Отсутствуют граничные показания периода" }).first())
      .toBeVisible();
    await login(engineer, "Демо-инженер");
    await expect(engineer.locator(".map-kpis")).toContainText("1 доступных ОПС");
    await expect(engineer.locator(".leaflet-marker-icon").first()).toBeVisible();
    await expect(engineer.getByRole("link", { name: "Техническое состояние", exact: true })).toBeVisible();
    await expect(engineer.getByRole("link", { name: "ZONT · оборудование", exact: true })).toBeVisible();
    const branches = await (await engineer.request.get(`${stack.origin}/api/v1/branches?limit=100`)).json();
    const branch = branches.items[0];
    const response = await engineer.request.post(`${stack.origin}/api/v1/service-requests`, {
      headers: { Origin: stack.origin, "Idempotency-Key": randomUUID() },
      data: { branch_id: branch.id, title: "Проверить узел на карте", description: "Синтетический вызов для проверки карты", priority: "normal" },
    });
    expect(response.status(), await response.text()).toBe(201);
    await engineer.reload();
    await expect(engineer.locator(".map-kpis")).toContainText("1 доступных ОПС");
    await engineer.getByRole("button", { name: "Список", exact: true }).click();
    await engineer.locator(".map-list button").first().click();
    await expect(engineer.getByRole("article", { name: "Выбранное отделение" })).toContainText(branch.postal_code);
    await engineer.getByRole("link", { name: "Заявка 1", exact: true }).click();
    await expect(engineer).toHaveURL(/\/requests\//);
  } finally { await employeeContext.close(); await engineerContext.close(); }
});

test("Карта: полный экран, стрелки по региону и сохранение географии", async ({ page }) => {
  await login(page, "Владелец сети ОПС");
  await page.getByLabel("Поиск региона, города, ОПС или сети").fill("Тверская область");
  await page.locator(".map-search-results button").filter({ hasText: "Тверская область" }).first().click();
  await expect(page.getByRole("button", { name: "Следующее отделение", exact: true })).toBeEnabled();
  const region = new URL(page.url()).searchParams.get("region_id");
  await page.getByRole("button", { name: "На весь экран", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Полноэкранная карта сети ОПС" });
  await expect(dialog).toBeVisible();
  await expect.poll(() => dialog.evaluate(element => Math.round(element.getBoundingClientRect().height))).toBe(page.viewportSize()!.height);
  await page.getByRole("button", { name: "Следующее отделение", exact: true }).click();
  const preview = page.getByRole("article", { name: "Отделение на карте", exact: true });
  await expect(preview).toBeVisible();
  const first = await preview.locator("strong").textContent();
  await expect(page.locator(".map-navigation-controls")).toContainText("1 из");
  await page.getByRole("button", { name: "Предыдущее отделение", exact: true }).click();
  await expect(preview.locator("strong")).not.toHaveText(first!);
  await page.getByRole("button", { name: "Следующее отделение", exact: true }).click();
  await expect(preview.locator("strong")).toHaveText(first!);
  await expect(page.locator(".map-pin.map-marker-selected")).toBeVisible();
  expect(new URL(page.url()).searchParams.get("region_id")).toBe(region);
  expect(new URL(page.url()).searchParams.get("settlement_id")).toBeNull();
  await dialog.screenshot({ path: join(REPO_ROOT, "outputs", "map-review", "map-fullscreen-r3.png") });
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("button", { name: "На весь экран", exact: true })).toBeFocused();
  await expect(preview.locator("strong")).toHaveText(first!);
  await page.getByRole("button", { name: "На весь экран", exact: true }).click();
  await page.getByRole("button", { name: "Открыть отделение", exact: true }).click();
  await expect(page).toHaveURL(/\/branches\//);
  await expect.poll(() => page.evaluate(() => document.fullscreenElement === null)).toBe(true);
  expect(await page.evaluate(() => document.body.style.overflow)).not.toBe("hidden");
});

test("Карточка сотрудника: период с показаниями и сравнение со своей сетью", async ({ page }) => {
  await login(page, "Сотрудник отделения");
  const month = await page.locator("#map-month").inputValue();
  const comparison = page.getByRole("link", { name: "Потребление и ориентир моего ОПС" });
  const comparisonUrl = new URL((await comparison.getAttribute("href"))!, stack.origin);
  expect(comparisonUrl.searchParams.get("month")).toBe(month);
  await comparison.click();
  await expect(page.getByRole("tab", { name: "Потребление и удельные" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText(/обезличенный ориентир отделений вашей сети/)).toBeVisible();
  const consumptionRows = page.getByRole("table").locator("tbody tr");
  await expect(consumptionRows.first()).toBeVisible();
  const branchLinks = await consumptionRows.getByRole("link").evaluateAll(links =>
    [...new Set(links.map(link => link.getAttribute("href")))],
  );
  expect(branchLinks).toEqual([`/branches/${comparisonUrl.searchParams.get("branch_id")}`]);
  await page.goBack();
  await page.getByRole("link", { name: "Перейти в отделение", exact: true }).click();
  expect(new URL(page.url()).searchParams.get("month")).toBe(month);
  const branchPath = new URL(page.url()).pathname;
  await page.getByRole("tab", { name: "Аналитика", exact: true }).click();
  const calculator = page.locator("section.surface-card").filter({ has: page.getByRole("heading", { name: "Калькулятор выгоды", exact: true }) });
  await expect(calculator.getByLabel("Месяц", { exact: true })).toHaveValue(month);
  await expect(calculator.locator(".recommendation-item").first()).toBeVisible();
  await expect(calculator.locator(".recommendation-item dd").first()).not.toHaveText("—");
  await page.goto(`${stack.origin}${branchPath}`);
  await page.getByRole("tab", { name: "Аналитика", exact: true }).click();
  await expect(calculator.getByLabel("Месяц", { exact: true })).toHaveValue(month);
  await expect.poll(() => new URL(page.url()).searchParams.get("month")).toBe(month);
  await calculator.getByLabel("Месяц", { exact: true }).fill("2025-12");
  await expect(calculator.locator(".recommendation-item dd").first()).not.toHaveText("—");
  await expect.poll(() => new URL(page.url()).searchParams.get("month")).toBe("2025-12");
  await page.reload();
  await page.getByRole("tab", { name: "Аналитика", exact: true }).click();
  await expect(calculator.getByLabel("Месяц", { exact: true })).toHaveValue("2025-12");
  await expect(page.getByRole("link", { name: "Открыть аналитику отделения", exact: true })).toHaveAttribute("href", /month=2025-12/);
});

test("Карта: полноэкранный резервный режим на мобильном экране", async ({ page }) => {
  await page.addInitScript(() => { Object.defineProperty(HTMLElement.prototype, "requestFullscreen", { value: undefined, configurable: true }); });
  await page.setViewportSize({ width: 360, height: 800 });
  await login(page, "Владелец сети ОПС");
  await page.getByLabel("Поиск региона, города, ОПС или сети").fill("Тверская область");
  await page.locator(".map-search-results button").filter({ hasText: "Тверская область" }).first().click();
  await expect(page.getByRole("button", { name: "Следующее отделение", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "На весь экран", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Полноэкранная карта сети ОПС" });
  await expect(dialog).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await expect(dialog).toHaveCSS("height", "800px");
  await page.getByRole("button", { name: "Следующее отделение", exact: true }).click();
  await expect(page.getByRole("article", { name: "Отделение на карте", exact: true })).toBeVisible();
  await expect(page.locator(".map-pin.map-marker-selected")).toBeVisible();
  await expect(page.locator(".network-map-canvas")).toHaveAttribute("data-moving", "false");
  await page.getByRole("button", { name: "Следующее отделение", exact: true }).focus();
  await page.keyboard.press("Tab");
  expect(await page.evaluate(() => Boolean(document.activeElement?.closest(".map-fullscreen")))).toBe(true);
  await dialog.screenshot({ path: join(REPO_ROOT, "outputs", "map-review", "map-fullscreen-mobile-r3.png") });
  await page.getByRole("button", { name: "Свернуть карту", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  expect(await page.evaluate(() => document.body.style.overflow)).not.toBe("hidden");
});

test("Карта: адаптивность, фильтры, управление масштабом и отсутствие внешних тайлов", async ({ page }) => {
  const remote: string[] = [];
  page.on("request", request => { if (/^https?:/.test(request.url()) && !request.url().startsWith(stack.origin)) remote.push(request.url()); });
  await login(page, "Владелец сети ОПС");
  await expect(page.locator(".leaflet-overlay-pane path").first()).toBeVisible();
  mkdirSync(join(REPO_ROOT, "outputs", "map-review"), { recursive: true });
  for (const width of [1440, 768, 360]) {
    await page.setViewportSize({ width, height: 950 });
    await expect(page.getByRole("region", { name: "Интерактивная карта России" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2)).toBe(true);
    await page.screenshot({ path: join(REPO_ROOT, "outputs", "map-review", `map-${width}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1440, height: 950 });
  await page.getByLabel("С активными заявками").click();
  await expect(page.getByLabel("С активными заявками")).toBeChecked();
  const filtered = await (await page.request.get(`${stack.origin}/api/v1/network-map?month=2025-12&active_only=true`)).json();
  await expect(page.locator(".map-kpis")).toContainText(`${filtered.branch_count} доступных ОПС`);
  expect(filtered.branch_count).toBeLessThan(64);
  expect(filtered.nodes.every((node: { active_requests: number }) => node.active_requests > 0)).toBe(true);
  await page.getByRole("button", { name: "Сбросить всё" }).click();
  await expect(page.locator(".leaflet-marker-icon").first()).toBeVisible();
  await page.getByRole("button", { name: "Приблизить карту", exact: true }).click();
  await expect.poll(() => Number(new URL(page.url()).searchParams.get("map_zoom"))).toBeGreaterThan(1);
  expect(remote).toEqual([]);
});

test("Инженерные разделы закрыты для владельца", async ({ page }) => {
  await login(page, "Владелец сети ОПС");
  const nav = page.getByRole("navigation", { name: "Основная навигация" });
  await expect(nav.getByRole("link", { name: "Техническое состояние" })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "ZONT · оборудование" })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "Квитанции" })).toHaveCount(0);
  for (const path of ["/engineering", "/monitoring", "/receipts"]) {
    await page.goto(`${stack.origin}${path}`);
    await expect(page.getByRole("heading", { name: "Недостаточно прав для раздела" })).toBeVisible();
  }
});
