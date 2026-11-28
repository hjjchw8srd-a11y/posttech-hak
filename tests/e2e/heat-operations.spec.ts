import { readFile } from "node:fs/promises";
import { expect as playwrightExpect, test, type Page } from "../../frontend/node_modules/@playwright/test";
import { E2EStack } from "./support/stack";

const expect = playwrightExpect.configure({ timeout: 45_000 });

async function signIn(page: Page, role: string) {
  await page.goto("/login");
  await page.locator("label.demo-user-option").filter({ hasText: role }).click();
  await page.getByRole("button", { name: "Войти в систему" }).click();
  await expect(page.getByRole("navigation", { name: "Основная навигация" })).toBeVisible();
}

async function openBranch(page: Page, sourceId: string) {
  await page.getByRole("navigation", { name: "Основная навигация" })
    .getByRole("link", { name: "Отделения", exact: true }).click();
  await page.getByRole("textbox", { name: "Поиск ОПС" }).fill(sourceId);
  await page.getByRole("button", { name: "Найти", exact: true }).click();
  await page.getByRole("link", { name: sourceId, exact: true }).click();
  await expect(page.getByRole("heading", { name: sourceId, exact: true })).toBeVisible();
}

test("employee correction, peer review, engineering task and fixed-rent claims share the live archive", async ({ browser }) => {
  test.setTimeout(300_000);
  const stack = new E2EStack();
  const baseURL = `http://127.0.0.1:${process.env.E2E_FRONTEND_PORT ?? "5173"}`;
  const employee = await browser.newPage({ baseURL, acceptDownloads: true });
  const manager = await browser.newPage({ baseURL });
  const engineer = await browser.newPage({ baseURL });
  for (const page of [employee, manager, engineer]) page.setDefaultTimeout(35_000);
  try {
    await stack.startPrimary();
    await signIn(employee, "Сотрудник отделения");
    await openBranch(employee, "OPS-0061");
    const variablePath = new URL(employee.url()).pathname;
    await employee.getByRole("link", { name: "Показания и тарифы" }).click();
    const reading = employee.getByRole("row").filter({ hasText: "2025-03-01" }).filter({ hasText: "MTR-0048" });
    await reading.getByRole("button", { name: "Исправить" }).click();
    await employee.getByLabel("Показание, Гкал").fill("529,523");
    await reading.getByRole("button", { name: "Сохранить" }).click();
    await expect(employee.getByRole("status").filter({ hasText: "Расчёт актуален" })).toBeVisible();
    await employee.getByLabel("Загрузить строку CSV").setInputFiles({
      name: "reading.csv", mimeType: "text/csv", buffer: Buffer.from("meter,date,value\nMTR-0048,2025-03-01,529.523\n"),
    });
    await expect(employee.getByRole("status").filter({ hasText: "Расчёт актуален" })).toBeVisible();
    await expect(reading).toContainText("Уточнено · версия 1");

    await employee.goto("/reports?month=2025-02");
    const download = employee.waitForEvent("download");
    await employee.getByRole("link", { name: "Потребление CSV" }).click();
    const file = await download;
    expect(await readFile(await file.path(), "utf8")).toContain("8.814");
    await employee.goto("/reports?month=2025-03");
    const marchDownload = employee.waitForEvent("download");
    await employee.getByRole("link", { name: "Потребление CSV" }).click();
    expect(await readFile(await (await marchDownload).path(), "utf8")).toContain("7.391");

    await signIn(manager, "Руководитель сети");
    await manager.goto("/analytics?month=2025-02&view=recommendations&q=OPS-0061");
    const queueRow = manager.getByRole("row").filter({ hasText: "OPS-0061" });
    await expect(queueRow).toContainText("Проверить утепление");
    await queueRow.getByRole("link", { name: "OPS-0061" }).click();
    expect(new URL(manager.url()).pathname).toBe(variablePath);
    await expect(manager.getByText("8,814 Гкал", { exact: true })).toBeVisible();
    await expect(manager.getByText("Перерасход по аналогам", { exact: true })).toBeVisible();
    await manager.getByRole("button", { name: /Назначить инженеру.*регулировки/ }).click();
    await expect(manager.getByText(/Назначена · Демо/)).toBeVisible();

    await signIn(engineer, "Служба эксплуатации");
    await engineer.getByRole("navigation", { name: "Основная навигация" })
      .getByRole("link", { name: "Эксплуатация", exact: true }).click();
    const work = engineer.getByRole("row").filter({ hasText: "OPS-0061" });
    await work.getByRole("button", { name: "Записать результат" }).click();
    await work.getByLabel("Результат проверки").fill("Сверен режим подачи. Проверены настройки регулировки.");
    await work.getByRole("button", { name: "Завершить проверку" }).click();
    await expect(work).toContainText("Проверка завершена");
    await work.getByRole("link", { name: "OPS-0061" }).click();
    expect(new URL(engineer.url()).pathname).toBe(variablePath);
    await expect(engineer.getByText("Сверен режим подачи. Проверены настройки регулировки.")).toBeVisible();

    await openBranch(manager, "OPS-0383");
    const fixedPath = new URL(manager.url()).pathname;
    const quality = manager.getByRole("heading", { name: "Качество подачи", exact: true }).locator("..");
    await expect(quality).toContainText("6 ч");
    await expect(quality).toContainText(/300,00\s₽\/ч/u);
    await expect(quality.getByText("К предъявлению", { exact: true }).locator(".."))
      .toContainText(/1\s800,00\s₽/u);
    await expect(quality.getByText("Получено", { exact: true }).locator("..")).toContainText(/0,00\s₽/u);
    await expect(manager.getByText("Эффект от сокращения Гкал", { exact: true }).locator("..")).toContainText(/0,00\s₽/u);
    await quality.getByText("Черновик обращения и замеры").click();
    await expect(quality.getByText(/В приложенных измерениях подтверждено 6 ч/)).toBeVisible();

    await openBranch(manager, "OPS-0579");
    await expect(manager.getByText("Нужны интервальные замеры на вводе")).toBeVisible();
    await manager.getByRole("button", { name: /Назначить инженеру.*Измерить температуру/ }).click();
    await expect(manager.getByText(/Назначена · Демо/)).toBeVisible();

    await manager.goto("/analytics?month=2025-02");
    const finance = manager.getByRole("heading", { name: "Перерасчёт за качество теплоснабжения" }).locator("..");
    await expect(finance.getByText("Расчётные требования").locator("..")).toContainText(/1\s800,00\s₽/u);
    await expect(finance.getByText("Полученный перерасчёт").locator("..")).toContainText(/0,00\s₽/u);

    await manager.goto(`${fixedPath}?month=2025-02`);
    await manager.getByRole("button", { name: "Отметить подтверждение контрагента" }).click();
    await manager.getByLabel("Фактически получено, ₽").fill("600");
    await manager.getByRole("button", { name: "Записать получение" }).click();
    await expect(manager.getByText("Перерасчёт получен", { exact: true })).toBeVisible();
    await manager.goto("/analytics?month=2025-02");
    await expect(finance.getByText("Расчётные требования").locator("..")).toContainText(/1\s800,00\s₽/u);
    await expect(finance.getByText("Полученный перерасчёт").locator("..")).toContainText(/600,00\s₽/u);
  } finally {
    try {
      await Promise.all([employee.close(), manager.close(), engineer.close()]);
    } finally {
      await stack.stop();
    }
  }
});
