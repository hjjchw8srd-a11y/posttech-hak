import { expect, test, type Browser, type Page } from "../../frontend/node_modules/@playwright/test";
import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { E2EStack, REPO_ROOT } from "./support/stack";

const ASSETS_DIR = join(REPO_ROOT, "tasks", "reports", "assets");
const DEMO_STATE_IN_REPO = join(REPO_ROOT, "data", "demo-state.json");

interface RuntimeMonitors {
  pageErrors: string[];
  consoleErrors: string[];
  serverFailures: string[];
}

function attachMonitors(page: Page): RuntimeMonitors {
  const monitors: RuntimeMonitors = {
    pageErrors: [],
    consoleErrors: [],
    serverFailures: [],
  };
  page.on("pageerror", (error) => {
    monitors.pageErrors.push(error.message);
  });
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      const text = msg.text();
      if (!text.includes("status of 401") && !text.includes("status of 422")) {
        monitors.consoleErrors.push(text);
      }
    }
  });
  page.on("response", (response) => {
    if (response.status() >= 500) {
      monitors.serverFailures.push(`${response.status()} ${response.url()}`);
    }
  });
  return monitors;
}

async function loginByRole(page: Page, roleLabel: string): Promise<void> {
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: "Вход в систему" })).toBeVisible();
  const option = page.locator("label.demo-user-option").filter({ hasText: roleLabel }).first();
  await expect(option).toBeVisible();
  await option.click();
  await page.getByRole("button", { name: "Войти в систему" }).click();
  await expect(page.getByRole("button", { name: "Выйти", exact: true })).toBeVisible();
  await expect(page.getByRole("main")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Вход в систему", exact: true })).toHaveCount(0);
}

async function logoutUser(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Выйти" }).click();
  await expect(page.getByRole("heading", { name: "Вход в систему" })).toBeVisible();
}

async function captureResponsiveSnapshots(
  page: Page,
  namePrefix: string,
): Promise<void> {
  mkdirSync(ASSETS_DIR, { recursive: true });
  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 768, height: 1024 },
    { width: 360, height: 800 },
  ]) {
    await page.setViewportSize(viewport);
    await page.waitForTimeout(200);
    const hasOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 2,
    );
    expect(
      hasOverflow,
      `Horizontal overflow on ${namePrefix} at ${viewport.width}px`,
    ).toBe(false);
    await page.screenshot({
      path: join(ASSETS_DIR, `${namePrefix}-${viewport.width}.png`),
      fullPage: false,
    });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}

async function verifyZoomLayout(browser: Browser, urlPath: string): Promise<void> {
  for (const zoom of [
    { width: 1152, height: 720, scale: 1.25 },
    { width: 960, height: 600, scale: 1.5 },
  ]) {
    const context = await browser.newContext({
      baseURL: "http://127.0.0.1:5173",
      viewport: { width: zoom.width, height: zoom.height },
      deviceScaleFactor: zoom.scale,
    });
    const zoomPage = await context.newPage();
    await loginByRole(zoomPage, "Руководитель сети");
    await zoomPage.goto(urlPath);
    await expect(zoomPage.locator("h1.page-title")).toBeVisible();
    await expect(zoomPage.locator("table.data-table").first()).toBeVisible({ timeout: 15_000 });
    const overflow = await zoomPage.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 2,
    );
    expect(overflow, `Zoom overflow at scale ${zoom.scale}`).toBe(false);
    await context.close();
  }
}

test.describe("INT-02 real browser E2E acceptance", () => {
  const stack = new E2EStack();
  let repoDemoBeforeBytes: Buffer | null = null;

  test.beforeAll(async () => {
    repoDemoBeforeBytes = existsSync(DEMO_STATE_IN_REPO)
      ? readFileSync(DEMO_STATE_IN_REPO)
      : null;
    await stack.start();
  });

  test.afterAll(async () => {
    await stack.stop();
    if (repoDemoBeforeBytes === null) {
      expect(existsSync(DEMO_STATE_IN_REPO)).toBe(false);
    } else {
      expect(readFileSync(DEMO_STATE_IN_REPO).equals(repoDemoBeforeBytes)).toBe(true);
    }
  });

  test("complete user journeys, RBAC negatives, import, persistence, exports, responsive & accessibility", async ({
    page,
    browser,
  }) => {
    const monitors = attachMonitors(page);

    await page.goto("/");
    await expect(page).toHaveURL(/\/login/);

    await loginByRole(page, "Руководитель сети");
    await expect(page.getByRole("navigation", { name: "Основная навигация" })
      .getByRole("link", { name: "ML-реестр" })).toHaveCount(0);
    await expect(page.getByText(/Демо/i).first()).toBeVisible();
    await expect(page.locator("h1.page-title")).toBeVisible();
    await expect(page.locator(".chart-canvas-box svg").first()).toBeVisible({ timeout: 25_000 });

    await captureResponsiveSnapshots(page, "overview");

    await page.setViewportSize({ width: 360, height: 800 });
    const menuBtn = page.getByRole("button", { name: "Открыть меню навигации" });
    await menuBtn.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("button", { name: "Закрыть меню навигации" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("button", { name: "Открыть меню навигации" })).toBeFocused();
    await page.setViewportSize({ width: 1440, height: 900 });

    const notifBtn = page.getByRole("button", { name: /Уведомления/i });
    await notifBtn.click();
    await expect(page.locator("#notifications-popover")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator("#notifications-popover")).toBeHidden();
    await expect(notifBtn).toBeFocused();

    await page.getByRole("link", { name: "Отделения" }).click();
    await expect(page.getByRole("heading", { name: "Отделения" })).toBeVisible();
    await captureResponsiveSnapshots(page, "branches");

    const firstBranchLink = page.locator("table.data-table tbody tr a").first();
    await expect(firstBranchLink).toBeVisible();
    const firstBranchPostal = (await firstBranchLink.innerText()).trim();
    await firstBranchLink.click();
    await expect(page.locator("h1.page-title")).toContainText(firstBranchPostal);
    await captureResponsiveSnapshots(page, "branch-detail");

    await page.getByRole("link", { name: "Ресурсы и показания" }).click();
    await expect(page.getByRole("heading", { name: "Ресурсы и показания" })).toBeVisible();
    const firstBranchOption = await page
      .locator("#resources-branch-filter option")
      .nth(1)
      .getAttribute("value");
    if (firstBranchOption) {
      await page.locator("#resources-branch-filter").selectOption(firstBranchOption);
    }
    await page.locator("#reading-filter-month").fill("2026-11");
    await page.getByRole("button", { name: "Ввести показание" }).click();
    await page.locator("#reading-measured-at").fill("2026-11-24T12:00");
    await page.locator("#reading-value").fill("1");
    await page.getByRole("button", { name: "Сохранить показание" }).click();
    await expect(page.locator(".alert-danger[role='alert']")).toBeVisible();

    await page.locator("#reading-value").fill("987654.5");
    await page.getByRole("button", { name: "Сохранить показание" }).click();
    await expect(page.getByText("987654.5").first()).toBeVisible();

    await page.getByRole("tab", { name: "Тарифы" }).click();
    await expect(page.getByRole("button", { name: "Добавить тариф" })).toBeVisible();
    await page.getByRole("tab", { name: "Посещаемость" }).click();
    await expect(page.locator("table.data-table").first()).toBeVisible();

    await page.getByRole("link", { name: "Эксплуатация" }).click();
    await expect(page.getByRole("heading", { name: "Эксплуатация" })).toBeVisible();
await page.getByRole("button", { name: "Создать работу" }).click();
// select branch
const branchSelect = page.locator("#task-branch");
await expect(branchSelect).toBeVisible();
const branchOpts = await branchSelect.locator("option").all();
let branchValue = "";
for (const opt of branchOpts) {
  const val = await opt.getAttribute("value");
  if (val && val.trim() !== "") { branchValue = val; break; }
}
if (branchValue) await branchSelect.selectOption(branchValue);
// select type
const typeSelect = page.locator("#task-type");
await expect(typeSelect).toBeVisible();
const typeOpts = await typeSelect.locator("option").all();
let typeValue = "";
for (const opt of typeOpts) {
  const val = await opt.getAttribute("value");
  if (val && val.trim() !== "") { typeValue = val; break; }
}
if (typeValue) await typeSelect.selectOption(typeValue);
const taskTitle = "Проверка щитовой E2E";
await page.locator("#task-title").fill(taskTitle);
const powerSelect = page.getByLabel("Требуется отключение питания");
await expect(powerSelect).toBeVisible();
await powerSelect.selectOption("false");
await expect(powerSelect).toHaveValue("false");
const [response] = await Promise.all([
  page.waitForResponse(r => r.url().includes("/api/v1/tasks") && r.request().method() === "POST"),
  page.getByRole("button", { name: "Сохранить работу" }).click()
]);
expect(await response.status(), await response.text()).toBe(201);
await page.locator("#maint-filter-branch").selectOption(branchValue);
await page.locator("#maint-filter-status").selectOption("planned");
const taskRow = page.locator('table.data-table tbody tr').filter({ hasText: taskTitle }).first();
await expect(taskRow).toBeVisible({ timeout: 15000 });
await taskRow.getByRole("button", { name: "Открыть карточку" }).click();
    await page.locator("#complete-outcome").fill("Проверено без замечаний");
    await page.locator("#complete-note").fill("E2E подтверждение регламентного осмотра");
    await page.getByRole("button", { name: "Завершить работу" }).click();
    await page.locator("#maint-filter-status").selectOption("completed");
    await expect(
      page.locator("table.data-table tbody tr").filter({ hasText: taskTitle }).first(),
    ).toContainText("Выполнена");

    await page.getByRole("link", { name: "Рейтинг" }).click();
    await expect(page.locator("h1.page-title")).toBeVisible();
    await expect(page.locator("table.data-table").first()).toBeVisible();
    await captureResponsiveSnapshots(page, "leaderboard");

    const regionSelect = page.locator("#lb-region-full");
    const levels = page.getByRole("group", { name: "Уровень рейтинга" });
    await levels.getByRole("button", { name: "Регион", exact: true }).click();
    await expect(regionSelect).toBeVisible();
    await levels.getByRole("button", { name: "Населённый пункт", exact: true }).click();
    await expect(page.locator("#lb-settlement-full")).toBeVisible();
    const regionOptions = regionSelect.locator("option");
    if (await regionOptions.count() > 2) {
      const secondVal = await regionOptions.nth(2).getAttribute("value");
      if (secondVal) {
        await regionSelect.selectOption(secondVal);
        await expect(regionSelect).toHaveValue(secondVal);
      }
    }
    await levels.getByRole("button", { name: "Россия (доступная сеть)", exact: true }).click();
    await expect(regionSelect).toBeHidden();
    await expect(page.locator("#lb-settlement-full")).toBeHidden();

    const lbCsvDownloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: "Экспорт рейтинга (CSV)" }).click();
    const lbCsvDownload = await lbCsvDownloadPromise;
    const lbCsvPath = await lbCsvDownload.path();
    expect(lbCsvPath).not.toBeNull();
    expect(statSync(lbCsvPath as string).size).toBeGreaterThan(20);

    const lbXlsxDownloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: "Экспорт рейтинга (XLSX)" }).click();
    const lbXlsxDownload = await lbXlsxDownloadPromise;
    const lbXlsxPath = await lbXlsxDownload.path();
    expect(lbXlsxPath).not.toBeNull();
    expect(statSync(lbXlsxPath as string).size).toBeGreaterThan(100);

    await page.getByRole("link", { name: "Отчёты" }).click();
    await expect(page.getByRole("heading", { name: "Отчёты и выгрузка данных" })).toBeVisible();
    const reportDownloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: /Скачать/i }).click();
    const reportDownload = await reportDownloadPromise;
    const reportPath = await reportDownload.path();
    expect(reportPath).not.toBeNull();
    expect(statSync(reportPath as string).size).toBeGreaterThan(20);

    await logoutUser(page);

    await loginByRole(page, "Администратор");
    await page.getByRole("link", { name: "Управление" }).click();
    await expect(page.getByRole("heading", { name: "Управление" })).toBeVisible();
    await page.getByRole("tab", { name: "Конструктор полей" }).click();
    await page.getByRole("button", { name: "Добавить поле" }).click();
    await page.locator("#cf-key").fill("e2e_backup_gen");
    await page.locator("#cf-label").fill("Резервный генератор E2E");
    await page.getByRole("button", { name: "Создать поле" }).click();
    await expect(page.getByText("Резервный генератор E2E")).toBeVisible();

    await page.getByRole("link", { name: "Отделения" }).click();
    await page.locator("table.data-table tbody tr a").first().click();
    await expect(page.getByText("Резервный генератор E2E")).toBeVisible();

    await page.getByRole("link", { name: "Отделения" }).click();
    await page.getByRole("button", { name: "Добавить отделение" }).click();
    const regionVal = await page.locator("#create-region option").nth(1).getAttribute("value");
    if (regionVal) {
      await page.locator("#create-region").selectOption(regionVal);
    }
    await expect(page.locator("#create-settlement")).toBeEnabled();
    await expect(page.locator("#create-settlement option").nth(1)).toBeAttached();
    const settlementVal = await page
      .locator("#create-settlement option")
      .nth(1)
      .getAttribute("value");
    if (settlementVal) {
      await page.locator("#create-settlement").selectOption(settlementVal);
    }
    const branchTypeVal = await page
      .locator("#create-branch-type option")
      .nth(1)
      .getAttribute("value");
    if (branchTypeVal) {
      await page.locator("#create-branch-type").selectOption(branchTypeVal);
    }
    await page.locator("#create-postal-code").fill("887766");
    await page.locator("#create-address").fill("ул. Перезапуска, 88");
    await page.locator("#create-area").fill("140");
    const branchForm = page.locator("section[aria-labelledby='create-branch-heading']");
    const thermostatSelect = branchForm.getByLabel("Установлен регулятор отопления", { exact: false });
    await expect(thermostatSelect).toBeVisible();
    await thermostatSelect.selectOption("false");
    await expect(thermostatSelect).toHaveValue("false");
    const [branchResponse] = await Promise.all([
      page.waitForResponse((response) =>
        new URL(response.url()).pathname === "/api/v1/branches" &&
        response.request().method() === "POST",
      ),
      branchForm.getByRole("button", { name: "Создать отделение", exact: true }).click(),
    ]);
    expect(branchResponse.status(), await branchResponse.text()).toBe(201);
    await expect(page.locator("#create-postal-code")).toBeHidden();
    await page.locator("#filter-q").fill("887766");
    await page.getByRole("button", { name: "Применить" }).click();
    await expect(page.getByText("887766")).toBeVisible();

    await stack.restartBackend();
    await page.reload();
    await expect(page.getByRole("heading", { name: "Отделения" })).toBeVisible();
    await expect(page.getByText("887766")).toBeVisible();

    await logoutUser(page);

    await loginByRole(page, "Сотрудник отделения");
    await expect(page.locator("#primary-navigation").getByRole("link", { name: "Управление" })).toHaveCount(0);
    await page.goto("/admin");
    const forbiddenAdmin = page.getByRole("main").getByRole("alert");
    await expect(forbiddenAdmin.getByRole("heading", { name: "Недостаточно прав для раздела", exact: true })).toBeVisible();
    await expect(forbiddenAdmin).toContainText("Доступ запрещён · 403");
    await expect(forbiddenAdmin).toContainText("Этот раздел доступен только администратору системы.");

    await page.getByRole("link", { name: "Ресурсы и показания" }).click();
    await expect(page.getByRole("button", { name: "Добавить прибор" })).toHaveCount(0);
    await page.getByRole("tab", { name: "Импорт показаний" }).click();

    const badImportPath = join(stack.dataDir, "bad_import.csv");
    writeFileSync(
      badImportPath,
      "meter_id,measured_at,value\n00000000-0000-0000-0000-000000000001,2026-11-24T10:00:00Z,10\n",
      "utf-8",
    );
    await page.locator("#import-file-input").setInputFiles(badImportPath);
    await page.getByRole("button", { name: "Проверить файл" }).click();
    await expect(page.getByRole("heading", { name: /Результат проверки файла/ })).toBeVisible();
    await expect(page.getByRole("button", { name: "Подтвердить импорт" })).toBeDisabled();

    const empMetersResp = await page.evaluate(async () => {
      const r = await fetch("/api/v1/meters?limit=5&offset=0", { credentials: "include" });
      return r.json();
    });
    const ownMeterId = empMetersResp.items[0].id as string;
    const empReadingsResp = await page.evaluate(async (mId: string) => {
      const r = await fetch(
        `/api/v1/readings?meter_id=${mId}&sort=-measured_at&limit=5&offset=0`,
        { credentials: "include" },
      );
      return r.json();
    }, ownMeterId);
    const nextImportVal = Number(empReadingsResp.items[0].value) + 12;

    const goodImportPath = join(stack.dataDir, "good_import.csv");
    writeFileSync(
      goodImportPath,
      `meter_id,measured_at,value\n${ownMeterId},2026-11-25T10:00:00Z,${nextImportVal}\n`,
      "utf-8",
    );
    await page.locator("#import-file-input").setInputFiles(goodImportPath);
    await page.getByRole("button", { name: "Проверить файл" }).click();
    const commitBtn = page.getByRole("button", { name: "Подтвердить импорт" });
    await expect(commitBtn).toBeEnabled();
    await commitBtn.click();
    await expect(page.getByText(/Импорт завершён/)).toBeVisible();

    await verifyZoomLayout(browser, "/branches");

    expect(monitors.pageErrors).toEqual([]);
    expect(monitors.consoleErrors).toEqual([]);
    expect(monitors.serverFailures).toEqual([]);
  });
});
