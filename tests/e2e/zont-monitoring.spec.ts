import { expect, test } from "../../frontend/node_modules/@playwright/test";
import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { fillLogin } from "./support/login";
import { chooseSelect } from "./support/select";
import { E2EStack, REPO_ROOT } from "./support/stack";

test("ZONT: телеметрия, аномалии, заявка, восстановление и мобильный кабинет", async ({ page }) => {
  test.setTimeout(240000);
  const stack = new E2EStack({ backendPort: 18201, frontendPort: 15201 });
  const errors: string[] = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("response", r => { if (r.status() >= 500) errors.push(`${r.status()} ${r.url()}`); });
  const output = join(REPO_ROOT, "outputs", "zont-monitoring");
  mkdirSync(output, { recursive: true });
  try {
    await stack.start();
    await page.goto(`${stack.origin}/login`);
    await fillLogin(page, "Демо-инженер");
    await expect(page.getByRole("button", { name: "Профиль", exact: true })).toBeVisible({ timeout: 60000 });
    await page.goto(`${stack.origin}/monitoring`);
    await expect(page.getByRole("heading", { name: "Мониторинг оборудования", exact: true })).toBeVisible();
    await expect(page.getByLabel("Разделы интеграции ZONT")).toBeVisible();
    await expect(page.getByLabel("ZONT", { exact: true })).toBeVisible();
    await expect(page.getByText("Демонстрационный режим", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Нормальная работа", exact: true }).click();
    await expect(page.locator(".zont-device")).toHaveCount(2);
    const postalCode = (await page.locator(".zont-device").first().innerText()).match(/ОПС (\d{6})/u)?.[1];
    expect(postalCode).toBeTruthy();
    const branchFilter = page.getByRole("combobox", { name: "Отделение", exact: true });
    await branchFilter.fill(postalCode!);
    await expect(page.getByRole("option", { name: new RegExp(`ОПС ${postalCode}`) })).toBeVisible();
    await branchFilter.press("Enter");
    await expect(branchFilter).toHaveValue(new RegExp(`ОПС ${postalCode}`));
    await expect(page.locator(".zont-device")).toHaveCount(2);
    await page.locator(".zont-device").first().click();
    await expect(page.getByText("Накопительный счётчик газа", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Симулировать повышенный расход", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Повышенный суточный расход газа", exact: true }).first()).toBeVisible();
    await expect(page.getByText(/Отклонение: 100%/).first()).toBeVisible();
    const before = await page.request.get(`${stack.origin}/api/v1/service-requests`);
    const requestCount = (await before.json()).total;
    await page.getByRole("button", { name: "Запустить анализ сейчас", exact: true }).click();
    await expect(page.getByRole("button", { name: "Запустить анализ сейчас", exact: true })).toBeEnabled();
    const after = await page.request.get(`${stack.origin}/api/v1/service-requests`);
    expect((await after.json()).total).toBe(requestCount);
    await chooseSelect(page, page.getByRole("combobox", { name: "Параметр графика" }), { label: "Газ: суточный расход" });
    await expect(page.getByRole("img", { name: "Фактические и ожидаемые показания с допустимым диапазоном" })).toBeVisible();
    const requestLink = page.getByRole("link", { name: "Открыть рабочую заявку" }).first();
    const requestPath = await requestLink.getAttribute("href");
    await requestLink.click();
    await expect(page.getByRole("button", { name: /Принять в работу|Начать работу/ })).toBeVisible();
    await page.getByRole("button", { name: /Принять в работу|Начать работу/ }).click();
    await expect(page.getByText("В работе", { exact: true }).first()).toBeVisible();
    expect(requestPath).toMatch(/^\/work-orders\//);
    await page.goto(`${stack.origin}/monitoring`);
    await page.getByRole("button", { name: "Симулировать падение температуры", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Падение температуры помещения", exact: true }).first()).toBeVisible();
    await page.getByRole("button", { name: "Симулировать потерю связи", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Нет свежих показаний контроллера", exact: true }).first()).toBeVisible();
    await page.getByRole("button", { name: "Восстановить нормальную работу", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Центр аномалий · 0 активных", exact: true })).toBeVisible();
    await page.locator(".zont-device").first().click();
    for (const width of [1440, 768, 360]) {
      await page.setViewportSize({ width, height: 1000 });
      await expect(page.getByRole("heading", { name: "Мониторинг оборудования", exact: true })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBeTruthy();
      await page.screenshot({ path: join(output, `monitoring-${width}.png`), fullPage: true });
    }
    await page.reload();
    await expect(page.locator(".zont-device")).toHaveCount(2);
    await page.getByRole("searchbox", { name: "Поиск оборудования" }).fill("отопление");
    await expect(page.locator(".zont-device")).toHaveCount(1);
    await page.getByRole("checkbox", { name: "С аномалиями", exact: true }).check();
    await page.getByRole("button", { name: "Показать все устройства", exact: true }).click();
    await expect(page.getByRole("searchbox", { name: "Поиск оборудования" })).toHaveValue("");
    await expect(page.getByRole("searchbox", { name: "Поиск оборудования" })).toBeFocused();
    await expect(page.getByRole("checkbox", { name: "С аномалиями", exact: true })).not.toBeChecked();
    await expect(page.locator(".zont-device")).toHaveCount(2);
    expect(new URL(page.url()).searchParams.has("device")).toBe(false);
    await expect(page.getByRole("heading", { name: "Доступное оборудование", exact: true })).toBeInViewport();
    expect(errors).toEqual([]);
  } finally {
    await stack.stop();
  }
});
