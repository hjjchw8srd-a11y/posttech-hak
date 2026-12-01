import { changeTemporaryPassword, fillLogin } from "./support/login";
import { expect, test } from "../../frontend/node_modules/@playwright/test";
import { execFileSync, spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { join } from "node:path";

import { E2EStack, PYTHON_EXE, REPO_ROOT } from "./support/stack";
import { chooseSelect } from "./support/select";

const stackOptions = {
  dataset: true,
  backendPort: Number(process.env.RECEIPT_E2E_BACKEND_PORT ?? 8137),
  frontendPort: Number(process.env.RECEIPT_E2E_FRONTEND_PORT ?? 5197),
};

const tessdata = process.env.RECEIPT_TESSDATA;
const ocrProbe = spawnSync(process.env.RECEIPT_TESSERACT ?? "tesseract",
  ["--list-langs", ...(tessdata ? ["--tessdata-dir", tessdata] : [])], { encoding: "utf-8" });
const hasOcr = ocrProbe.status === 0 && /\brus\b/.test(ocrProbe.stdout) && /\beng\b/.test(ocrProbe.stdout);

for (const withOcr of [false, true]) test(withOcr
  ? "Квитанция распознаётся из PNG, повёрнутого JPEG и скана PDF"
  : "Квитанция заполняется из текстового PDF, Excel и CSV и сохраняется", async ({ page }) => {
  test.skip(withOcr && !hasOcr, "Нужен локальный Tesseract с языками rus и eng.");
  const stack = new E2EStack(stackOptions);
  const sample = (ext: string) => join(REPO_ROOT, "output", "pdf", `receipt-v1-900304-2025-12.${ext}`);
  try {
    await stack.start();
    const jpeg = join(stack.dataDir, "receipt-rotated.jpg");
    const scannedPdf = join(stack.dataDir, "receipt-scanned.pdf");
    if (withOcr) execFileSync(PYTHON_EXE, [
      "-c",
      "import sys; from PIL import Image; i=Image.open(sys.argv[1]).convert('RGB'); "
        + "i.rotate(90, expand=True).save(sys.argv[2]); i.save(sys.argv[3], resolution=220)",
      sample("png"), jpeg, scannedPdf,
    ]);
    await page.goto(`${stack.origin}/login`);
    await fillLogin(page, "Сотрудник отделения");
    await page.getByText("Квитанция за месяц", { exact: true }).click();
    const panel = page.locator("details").filter({ has: page.getByText("Квитанция за месяц", { exact: true }) }).first();
    const month = panel.getByLabel("Месяц квитанции");
    const quantity = panel.getByRole("textbox", { name: "Расход за месяц, кВт·ч" });
    const cost = panel.getByRole("textbox", { name: "Начислено, ₽" });
    const save = panel.getByRole("button", { name: "Подтвердить данные квитанции" });
    let writes = 0;
    let nextMonth = 0;
    page.on("request", (request) => {
      if (request.method() === "PUT" && request.url().includes("/receipts/")) writes++;
      if (request.url().includes("/receipt-forecast")) nextMonth++;
    });

    await panel.getByRole("button", { name: "Загрузить квитанцию" }).click();
    const document = panel.getByLabel("Файл квитанции (PDF, PNG или JPEG)");
    const documents = withOcr ? [[sample("png"), "ocr"], [jpeg, "ocr"], [scannedPdf, "ocr"]] : [[sample("pdf"), "pdf_text"]];
    for (const [file, method] of documents) {
      const preview = page.waitForResponse((response) => response.url().endsWith("/receipts/preview"));
      await document.setInputFiles(file);
      expect((await (await preview).json()).method).toBe(method);
      await expect(month).toHaveValue("2025-12");
      await expect(quantity).toHaveValue("1279.509");
      await expect(cost).toHaveValue("9276.44");
      await expect(panel.getByRole("img", { name: "Оригинал квитанции для сверки" })).toBeVisible();
      await panel.getByRole("button", { name: "Отменить импорт" }).click();
    }
    expect(writes).toBe(0);

    await panel.getByRole("button", { name: "Загрузить таблицу" }).click();
    const table = panel.getByLabel("Файл таблицы (Excel или CSV)");
    for (const extension of ["xlsx", "csv"]) {
      await table.setInputFiles(sample(extension));
      await expect(month).toHaveValue("2025-12");
      await expect(quantity).toHaveValue(extension === "xlsx" ? "1279.509" : "1279,509");
      await expect(cost).toHaveValue(extension === "xlsx" ? "9276.44" : "9276,44");
      await panel.getByRole("button", { name: "Отменить импорт" }).click();
    }
    expect(writes).toBe(0);

    await panel.getByRole("button", { name: "Загрузить квитанцию" }).click();
    await document.setInputFiles(sample(withOcr ? "png" : "pdf"));
    await expect(quantity).toHaveValue("1279.509");
    await quantity.fill("1280.509");
    const saved = page.waitForResponse((response) => response.request().method() === "PUT"
      && response.url().includes("/receipts/"));
    await save.click();
    const receipt = await (await saved).json();
    expect(receipt).toMatchObject({ month: "2025-12", quantity: "1280.509", cost_rub: "9276.44" });
    await expect(panel.getByRole("heading", { name: "Электроэнергия за 2025-12" })).toBeVisible();
    await expect(panel.getByText(/Перерасход за месяц/)).toBeVisible();
    await panel.getByRole("button", { name: "Ввести вручную" }).click();
    await expect(quantity).toHaveValue("1280.509");
    const repeated = page.waitForResponse((response) => response.request().method() === "PUT"
      && response.url().includes("/receipts/"));
    await save.click();
    expect((await (await repeated).json()).version).toBe(receipt.version);
    await expect(panel.getByText("Данные квитанции сохранены.")).toBeVisible();
    expect(writes).toBe(2);
    expect(nextMonth).toBe(0);
  } finally {
    await stack.stop();
  }
});

test("Первый расход нового ОПС сравнивается с аналогами из датасета", async ({ page }) => {
  page.setDefaultTimeout(20_000);
  const stack = new E2EStack(stackOptions);
  const confirmReceipt = async () => {
    const writing = page.waitForResponse((response) => response.request().method() === "PUT"
      && response.url().includes("/receipts/"), { timeout: 60_000 });
    await page.getByRole("button", { name: "Подтвердить данные квитанции" }).click();
    const written = await writing;
    expect(written.status(), await written.text()).toBe(200);
  };
  const login = async (label: string) => {
    await page.goto(`${stack.origin}/login`);
    await fillLogin(page, label);
    await expect(page.getByRole("button", { name: "Выйти", exact: true })).toBeVisible();
  };
  try {
    await stack.start();
    await login("Владелец сети ОПС");
    const branches = await page.request.get(`${stack.origin}/api/v1/branches?q=900304`);
    expect(branches.ok()).toBeTruthy();
    const { items: [peer] } = await branches.json();
    await page.goto(`${stack.origin}/branches`);
    await page.getByRole("button", { name: "Добавить отделение" }).click();
    const form = page.getByRole("region", { name: "Новое отделение" });
    const submit = form.getByRole("button", { name: "Создать отделение", exact: true });
    await submit.click();
    await expect(form.getByText(/Укажите отапливаемую площадь/)).toBeVisible();
    await expect(form.getByText("Выберите размещение отделения.")).toBeVisible();
    await chooseSelect(page, form.getByLabel("Регион *"), { label: "Вологодская область" });
    await chooseSelect(page, form.getByLabel("Населённый пункт *"), { value: peer.settlement_id });
    await chooseSelect(page, form.getByLabel("Тип отделения *"), { value: peer.branch_type_id });
    await form.getByLabel("Почтовый индекс *").fill("989981");
    await form.getByLabel("Адрес *").fill("Демонстрационный адрес нового отделения");
    await form.getByLabel("Площадь, м² *", { exact: true }).fill("130.1");
    await form.getByLabel("Отапливаемая площадь, м² *").fill("111.03");
    await chooseSelect(page, form.getByLabel("Размещение *"), { value: "embedded" });
    await form.getByLabel("Этажей *").fill("5");
    await chooseSelect(page, form.getByLabel("Отопление *"), { value: peer.heating_kind });
    await chooseSelect(page, form.getByLabel(/регулятор отопления/i), { value: "false" });
    const created = page.waitForResponse((response) => response.url().endsWith("/api/v1/branches")
      && response.request().method() === "POST");
    await submit.click();
    const branchResponse = await created;
    expect(branchResponse.status(), await branchResponse.text()).toBe(201);
    const { id: branchId } = await branchResponse.json();
    const employeeLogin = "new-ops-employee";
    const temporary = randomUUID();
    const newEmployee = await page.request.post(`${stack.origin}/api/v1/users`, {
      headers: { Origin: stack.origin, "Idempotency-Key": randomUUID() },
      data: { display_name: "Сотрудник нового отделения", login: employeeLogin,
        temporary_password: temporary, role_code: "employee", branch_ids: [branchId],
        region_ids: [], active: true },
    });
    expect(newEmployee.status(), await newEmployee.text()).toBe(201);
    await page.getByRole("button", { name: "Выйти", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Вход в систему" })).toBeVisible();
    await fillLogin(page, employeeLogin, temporary);
    await changeTemporaryPassword(page, temporary, randomUUID());
    await page.getByRole("link", { name: "Обзор", exact: true }).click();
    await page.getByText("Квитанция за месяц", { exact: true }).click();
    await page.getByLabel("Месяц квитанции").fill("2026-10");
    await page.getByRole("textbox", { name: "Расход за месяц, кВт·ч" }).fill("9999");
    await confirmReceipt();
    await expect(page.getByText(/Перерасход за месяц/)).toBeVisible();
    await expect(page.getByText(/Оценка по аналогам.*Период данных: 2025-10/)).toBeVisible();

    await chooseSelect(page, page.getByLabel("Ресурс квитанции"), { label: "Водоснабжение" });
    await page.getByRole("textbox", { name: "Расход за месяц, м³" }).fill("500");
    await confirmReceipt();
    await expect(page.getByText(/для оценки расхода воды укажите число посетителей/i)).toBeVisible();
    await page.getByRole("link", { name: "Внести посещаемость" }).click();
    await expect(page).toHaveURL(/\/readings\?tab=visitors&branch_id=[^&]+&month=2026-10$/);
    await page.getByRole("button", { name: "Добавить посещаемость" }).click();
    await expect(page.getByLabel("Месяц *", { exact: true })).toHaveValue("2026-10");
    await page.getByLabel("Количество посетителей *").fill("300");
    const recordingVisitors = page.waitForResponse((response) => response.request().method() === "POST"
      && response.url().endsWith("/api/v1/visitors"), { timeout: 60_000 });
    await page.getByRole("button", { name: "Сохранить посещаемость", exact: true }).click();
    const visitorsResponse = await recordingVisitors;
    expect(visitorsResponse.status(), await visitorsResponse.text()).toBe(201);
    await expect(page.getByRole("cell", { name: "300", exact: true })).toBeVisible();
    await page.goto(stack.origin);
    await page.getByText("Квитанция за месяц", { exact: true }).click();
    await page.getByLabel("Месяц квитанции").fill("2026-10");
    await chooseSelect(page, page.getByLabel("Ресурс квитанции"), { label: "Водоснабжение" });
    await expect(page.getByText(/Оценка по аналогам.*Период данных: 2025-10/)).toBeVisible();
  } finally {
    await stack.stop();
  }
});
