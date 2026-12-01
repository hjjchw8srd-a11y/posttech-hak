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
  await page.locator("label.demo-user-option").filter({ hasText: role }).first().click();
  await page.getByRole("button", { name: "Войти в систему" }).click();
  await expect(page.getByRole("button", { name: "Выйти", exact: true })).toBeVisible();
  await expect(page.locator(".map-kpis")).toBeVisible();
}

test("Карта: иерархия, совпадающие координаты, поиск и возврат из карточки", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await login(page, "Владелец сети ОПС");
  await expect(page.getByRole("heading", { name: "Регионы России" })).toBeVisible();
  await expect(page.locator(".leaflet-overlay-pane path").first()).toBeVisible();
  await page.locator(".map-rank-row").first().click();
  await expect(page.getByRole("heading", { name: "Города региона" })).toBeVisible();
  await expect(page.locator(".map-main-column")).toHaveAttribute("aria-busy", "false");
  await page.locator(".map-rank-row").first().click();
  await expect(page.getByRole("heading", { name: "Отделения города" })).toBeVisible();
  await expect(page.locator(".map-main-column")).toHaveAttribute("aria-busy", "false");
  await expect.poll(() => new URL(page.url()).searchParams.get("map_zoom")).not.toBeNull();
  await expect(page.locator(".leaflet-zoom-anim")).toHaveCount(0);
  await page.locator('.leaflet-overlay-pane path[role="button"]').first().click();
  await expect(page.getByRole("region", { name: "Объекты с близкими координатами" })).toBeVisible();
  await page.locator(".map-overlap > button").first().click();
  const card = page.getByRole("article", { name: "Выбранное отделение" });
  await expect(card).toBeVisible();
  await expect(card.getByText(/Центр населённого пункта, не адрес ОПС/)).toBeVisible();
  const before = new URL(page.url()).searchParams;
  const postalCode = (await card.getByRole("heading").innerText()).replace("ОПС № ", "");
  await card.getByRole("link", { name: "Перейти в отделение" }).click();
  await expect(page).toHaveURL(/\/branches\//);
  await page.goBack();
  await expect(card).toBeVisible();
  expect(new URL(page.url()).searchParams.get("map_branch")).toBe(before.get("map_branch"));
  await page.getByRole("button", { name: "Россия", exact: true }).click();
  await page.getByLabel("Поиск региона, города, ОПС или сети").fill(postalCode);
  await page.locator(".map-search-results button").first().click();
  await expect(card).toBeVisible();
  await expect(card.getByRole("heading")).toContainText(postalCode);
  expect(errors).toEqual([]);
});

test("Карта: сотрудник получает один объект, инженер — только рабочий вызов", async ({ browser }) => {
  const employeeContext = await browser.newContext();
  const engineerContext = await browser.newContext();
  const employee = await employeeContext.newPage();
  const engineer = await engineerContext.newPage();
  try {
    await login(employee, "Сотрудник отделения");
    await expect(employee.getByRole("article", { name: "Выбранное отделение" })).toBeVisible();
    expect((await (await employee.request.get(`${stack.origin}/api/v1/network-map?month=2025-12`)).json()).branch_count).toBe(1);
    await expect(employee.getByLabel("Поиск региона, города, ОПС или сети")).toHaveCount(0);
    await employee.getByText("Подробная сводка, аналитика и квитанции", { exact: true }).click();
    await expect(employee.getByText("Квитанция за месяц", { exact: true })).toBeVisible();
    await login(engineer, "Демо-инженер");
    await expect(engineer.getByText("Нет доступных рабочих вызовов", { exact: true })).toBeVisible();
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
  await expect(page.locator(".map-ranking-rows button").first()).toBeVisible();
  await page.getByRole("button", { name: "Приблизить карту", exact: true }).click();
  await expect.poll(() => Number(new URL(page.url()).searchParams.get("map_zoom"))).toBeGreaterThan(1);
  expect(remote).toEqual([]);
});
