import { expect, test } from "../../frontend/node_modules/@playwright/test";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { changeTemporaryPassword, fillLogin, logoutFromProfile } from "./support/login";
import { chooseSelect } from "./support/select";
import { E2EStack, REPO_ROOT } from "./support/stack";

const demo = process.env.POSTCODE_RECEIPT_DEMO_DIR;
test.skip(!demo, "Подготовьте демо и укажите POSTCODE_RECEIPT_DEMO_DIR.");

test("Декабрьская квитанция в разделе сотрудника на компьютере и на 360 px", async ({ browser }) => {
  test.setTimeout(300_000);
  const stack = new E2EStack({ dataset: true, backendPort: 8165, frontendPort: 5215, receiptDemo: demo });
  const owner = await browser.newPage();
  const employee = await browser.newPage({ viewport: { width: 360, height: 800 } });
  const uploadAction = employee.getByRole("region", { name: "Квитанция за месяц" })
    .getByRole("button", { name: "Загрузить квитанцию", exact: true });
  const login = "ops-demo-900304";
  const temporary = randomUUID();
  const personal = randomUUID();
  const manifest = JSON.parse(readFileSync(join(demo!, "ready.json"), "utf8"));
  const simulation = manifest.receipt_fixture === "simulation";
  const examples = simulation ? join(demo!, "simulation", "receipts")
    : join(REPO_ROOT, "examples", "receipts", "2025-12");
  const format = simulation ? "pdf" : "png";
  const path = (index: number, resource: string, type: string = format) =>
    join(examples, `${simulation ? "simulation" : "receipt"}-${index}-2025-12-${resource}.${type}`);
  const [gasQuantity, gasCharge] = simulation ? ["1183.903", "9589.61"] : ["1186.135", "9607.69"];
  const [heatQuantity, heatCharge] = simulation ? ["21.468", "44693.60"] : ["23.304", "48223.62"];
  const [waterQuantity, waterCharge] = simulation ? ["8.535", "457.48"] : ["9.188", "492.48"];
  try {
    await stack.start();
    await owner.goto(`${stack.origin}/login`);
    await fillLogin(owner, "Владелец сети ОПС");
    await owner.getByRole("link", { name: "Аналитика", exact: true }).click();
    await expect(owner.getByRole("heading", { name: "Аналитика потребления и отклонений" })).toBeVisible();
    await expect(owner.getByRole("link", { name: "Квитанции", exact: true })).toHaveCount(0);
    await owner.getByRole("link", { name: "Управление", exact: true }).click();
    await owner.getByRole("button", { name: "Добавить сотрудника" }).click();
    await owner.getByLabel("Имя пользователя *").fill("Сотрудник для показа квитанции");
    await owner.getByLabel("Логин *").fill(login);
    await owner.getByLabel("Временный пароль *").fill(temporary);
    await chooseSelect(owner, owner.getByLabel("Отделение *"), { labelIncludes: "900304" });
    const newProfile = owner.waitForResponse((response) =>
      response.url().endsWith("/api/v1/users") && response.request().method() === "POST");
    await owner.getByRole("button", { name: "Создать пользователя" }).click();
    const created = await newProfile;
    expect(created.status()).toBe(201);
    const { primary_branch_id: branchId } = await created.json();

    await employee.goto(`${stack.origin}/login`);
    await fillLogin(employee, login, temporary);
    await expect(employee.getByRole("heading", { name: "Смените временный пароль" })).toBeVisible();
    expect((await employee.request.get(`${stack.origin}/api/v1/branches`)).status()).toBe(403);
    await employee.reload();
    await changeTemporaryPassword(employee, temporary, personal);
    await expect(employee.getByRole("heading", { name: "Моё отделение на карте" })).toBeVisible();
    await expect(employee.getByRole("region", { name: "Квитанция за месяц" })).toHaveCount(0);
    const input = employee.getByLabel("Файл квитанции (PDF, PNG или JPEG)", { exact: true });

    await employee.goto(`${stack.origin}/?month=2025-12`);
    await expect(employee.getByRole("article", { name: "Выбранное отделение" }))
      .toContainText("За выбранный месяц нет фактических показаний.");
    await employee.locator("#map-month").fill("2025-11");
    const comparison = employee.getByRole("link", { name: "Потребление и ориентир моего ОПС" });
    await expect(comparison).toHaveAttribute("href", /month=2025-11/);
    await comparison.click();
    await expect(employee.getByText(/обезличенный ориентир отделений вашей сети/)).toBeVisible();
    const rows = employee.getByRole("table").locator("tbody tr");
    await expect(rows).toHaveCount(4);
    await expect(rows.getByRole("link", { name: "900304" })).toHaveCount(4);
    const november = await employee.request.get(`${stack.origin}/api/v1/analytics/consumption?month=2025-11`);
    expect(november.ok()).toBeTruthy();
    const novemberRows = (await november.json()).items;
    expect(novemberRows).toHaveLength(4);
    for (const row of novemberRows) {
      expect(row).toMatchObject({
        branch_id: branchId, month: "2025-11", quantity: expect.any(String),
        expected: expect.any(String), deviation_pct: expect.any(String),
      });
    }

    await employee.locator("#analytics-month").fill("2025-12");
    await expect(rows.getByRole("cell", { name: "Отсутствуют граничные показания периода" })).toHaveCount(4);
    await expect(employee.getByRole("button", { name: "Загрузить квитанцию", exact: true })).toHaveCount(0);
    await employee.getByRole("button", { name: "Открыть меню навигации" }).click();
    await employee.getByRole("link", { name: "Квитанции", exact: true }).click();
    await expect(employee).toHaveURL(/\/receipts/);
    await uploadAction.press("Enter");
    await expect(input).toBeVisible();
    await expect(input).toHaveAttribute("accept", ".pdf,.png,.jpg,.jpeg");
    const month = employee.getByLabel("Месяц квитанции");
    await month.fill("2025-12");
    await expect(employee).toHaveURL(/\/receipts\?month=2025-12$/);
    await expect(month).toHaveValue("2025-12");
    expect(await employee.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    await chooseSelect(employee, employee.getByLabel("Ресурс квитанции"), { label: "Природный газ" });
    const snapshot = await employee.request.get(`${stack.origin}/api/v1/catalogs/resource-types?limit=100`);
    expect(snapshot.ok()).toBeTruthy();
    const resources = (await snapshot.json()).items as { id: string; code: string }[];
    const resourceId = resources.find(item => item.code === "gas")!.id;
    const forecastRoute = `${stack.origin}/api/v1/branches/${branchId}/receipt-expectation?month=2025-12&resource_type_id=${resourceId}`;
    const receiptsRoute = `${stack.origin}/api/v1/branches/${branchId}/receipts?month=2025-12`;
    const before = await (await employee.request.get(forecastRoute)).json();
    expect(before).toMatchObject({
      month: "2025-12", source: "model", is_frozen: true,
      actual_quantity: null, calculated_on: "2025-12-01",
    });
    expect(Number(before.quantity)).toBeCloseTo(1172.064382, 5);
    const live = await employee.request.get(`${stack.origin}/api/v1/branches/${branchId}/receipt-forecast?month=2025-11&resource_type_id=${resourceId}`);
    expect(live.ok()).toBeTruthy();
    const computed = await live.json();
    expect(computed).toMatchObject({ month: "2025-12", reason: null, calculated_on: "2025-12-01" });
    expect(Number(computed.quantity)).toBeCloseTo(Number(before.quantity), 5);
    await expect(employee.getByText("Зафиксированный прогноз модели", { exact: true })).toBeVisible();
    expect(await (await employee.request.get(receiptsRoute)).json()).toEqual([]);

    for (const [resource, value, total, unit] of [
      ["electricity", "1279.509", "9276.44", "кВт·ч"],
      ["water", waterQuantity, waterCharge, "м³"],
      ["gas", gasQuantity, gasCharge, "м³"],
    ]) {
      const parsing = employee.waitForResponse(response => response.url().endsWith("/receipts/preview"));
      await input.setInputFiles(path(900304, resource));
      const parsed = await parsing;
      expect(parsed.ok()).toBeTruthy();
      expect(await parsed.json()).toMatchObject({ method: simulation ? "pdf_text" : "ocr", fields: {
        postal_code: { value: "900304" }, month: { value: "2025-12" },
        resource: { value: resource }, unit: { value: unit },
        quantity: { value }, cost_rub: { value: total },
      } });
      await employee.getByRole("button", { name: "Отменить импорт" }).click();
    }

    const foreign = employee.waitForResponse(response => response.url().endsWith("/receipts/preview"));
    await input.setInputFiles(path(900001, "heat"));
    expect((await (await foreign).json()).error.code).toBe("RECEIPT_BRANCH_MISMATCH");
    expect(await (await employee.request.get(receiptsRoute)).json()).toEqual([]);

    const parsing = employee.waitForResponse(response => response.url().endsWith("/receipts/preview"));
    await input.setInputFiles(path(900304, "gas"));
    await parsing;
    const confirmation = employee.waitForResponse(response => response.request().method() === "PUT"
      && response.url().includes("/receipts/"));
    await employee.getByRole("button", { name: "Подтвердить данные квитанции" }).click();
    expect((await confirmation).status()).toBe(200);
    await expect(employee.getByText(/Перерасход за месяц/)).toBeVisible();
    await stack.restartBackend();
    const receipts = await (await employee.request.get(receiptsRoute)).json();
    expect(receipts).toHaveLength(1);
    expect(receipts[0]).toMatchObject({ month: "2025-12", quantity: gasQuantity, cost_rub: gasCharge });
    const after = await (await employee.request.get(forecastRoute)).json();
    expect(after.quantity).toBe(before.quantity);
    expect(after.actual_quantity).toBe(gasQuantity);
    await employee.reload();
    await uploadAction.click();
    await expect(month).toHaveValue("2025-12");
    await chooseSelect(employee, employee.getByLabel("Ресурс квитанции"), { label: "Природный газ" });
    await expect(employee.getByLabel(/Расход за месяц, м³/)).toHaveValue(gasQuantity);
    await expect(employee.getByLabel("Начислено, ₽")).toHaveValue(gasCharge);

    const heatLogin = "ops-demo-900001";
    await owner.getByRole("button", { name: "Добавить сотрудника" }).click();
    await owner.getByLabel("Имя пользователя *").fill("Сотрудник другого ОПС");
    await owner.getByLabel("Логин *").fill(heatLogin);
    await owner.getByLabel("Временный пароль *").fill(temporary);
    await chooseSelect(owner, owner.getByLabel("Отделение *"), { labelIncludes: "900001" });
    const otherProfile = owner.waitForResponse((response) =>
      response.url().endsWith("/api/v1/users") && response.request().method() === "POST");
    await owner.getByRole("button", { name: "Создать пользователя" }).click();
    const heatEmployee = await otherProfile;
    expect(heatEmployee.status()).toBe(201);
    const { primary_branch_id: heatBranchId } = await heatEmployee.json();
    expect((await employee.request.get(`${stack.origin}/api/v1/branches/${heatBranchId}`)).status()).toBe(404);
    expect((await employee.request.get(
      `${stack.origin}/api/v1/analytics/consumption?month=2025-11&branch_id=${heatBranchId}`,
    )).status()).toBe(404);
    await logoutFromProfile(employee);
    await fillLogin(employee, heatLogin, temporary);
    await changeTemporaryPassword(employee, temporary, personal);
    await employee.setViewportSize({ width: 1440, height: 900 });
    await employee.getByRole("link", { name: "Квитанции", exact: true }).click();
    await uploadAction.click();
    await expect(input).toBeVisible();
    await month.fill("2025-12");
    await expect(month).toHaveValue("2025-12");
    for (const [format, method] of simulation ? [["pdf", "pdf_text"]] : [["png", "ocr"], ["pdf", "pdf_text"]]) {
      const scanned = employee.waitForResponse(response => response.url().endsWith("/receipts/preview"));
      await input.setInputFiles(path(900001, "heat", format));
      expect(await (await scanned).json()).toMatchObject({ method, fields: {
        postal_code: { value: "900001" }, month: { value: "2025-12" },
        resource: { value: "heat" }, unit: { value: "Гкал" },
        quantity: { value: heatQuantity }, cost_rub: { value: heatCharge },
      } });
      if (format === "png") await employee.getByRole("button", { name: "Отменить импорт" }).click();
    }
    await employee.getByRole("button", { name: "Подтвердить данные квитанции" }).click();
    await expect(employee.getByText("Данные квитанции сохранены.")).toBeVisible();
    await employee.reload();
    await uploadAction.click();
    await chooseSelect(employee, employee.getByLabel("Ресурс квитанции"), {
      value: resources.find(item => item.code === "heat")!.id,
    });
    await expect(month).toHaveValue("2025-12");
    await expect(employee.getByLabel(/Расход за месяц, Гкал/)).toHaveValue(heatQuantity);
    await expect(employee.getByLabel("Начислено, ₽")).toHaveValue(String(Number(heatCharge)));
  } finally {
    await owner.close();
    await employee.close();
    await stack.stop();
  }
});
