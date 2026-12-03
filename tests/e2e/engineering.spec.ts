import { fillLogin } from "./support/login";
import { expect, test, type Page } from "../../frontend/node_modules/@playwright/test";

import { chooseSelect, readOptions } from "./support/select";
import { E2EStack } from "./support/stack";

async function login(page: Page, origin: string, label: string) {
  await page.goto(`${origin}/login`);
  await fillLogin(page, label);
  await expect(page.getByRole("button", { name: "Профиль", exact: true })).toBeVisible();
}

test("engineer inspects an OPS, prepares a quote, completes work and handles a boiler incident", async ({ browser }, testInfo) => {
  const stack = new E2EStack();
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const ownerContext = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  const owner = await ownerContext.newPage();
  page.setDefaultTimeout(12000);
  owner.setDefaultTimeout(12000);
  const pageErrors: string[] = [];
  for (const active of [page, owner]) {
    active.on("pageerror", error => pageErrors.push(error.message));
  }
  try {
    await stack.start();
    await login(page, stack.origin, "Демо-инженер");
    await page.getByRole("navigation", { name: "Основная навигация" }).getByRole("link", { name: "Техническое состояние" }).click();
    const branch = page.getByRole("navigation", { name: "Выбрать ОПС" }).getByRole("link").first();
    await branch.click();
    await page.waitForLoadState("networkidle");
    const workspace = page.url();
    await expect(page.getByRole("heading", { name: "Приоритет осмотра" })).toBeVisible();
    await page.getByRole("button", { name: "Улучшение ОПС", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Рекомендации по перерасходу" })).toBeVisible();
    await page.getByRole("button", { name: "Диагностика", exact: true }).click();
    await page.getByRole("button", { name: "Записать осмотр" }).click();
    await page.getByLabel("Наблюдения", { exact: true }).fill("Проверили освещённость зала");
    await page.getByLabel(/Фото осмотра/).setInputFiles({
      name: "inspection.png", mimeType: "image/png",
      buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a+F8AAAAASUVORK5CYII=", "base64"),
    });
    await page.getByRole("button", { name: "Сохранить осмотр" }).click();
    await expect(page.getByText("Проверили освещённость зала", { exact: true })).toBeVisible();
    const imagePath = await page.getByRole("link", { name: "Фото осмотра" }).getAttribute("href");
    expect(imagePath).toBeTruthy();
    expect((await page.request.get(`${stack.origin}${imagePath}`)).headers()["content-type"]).toBe("image/jpeg");

    await page.getByRole("button", { name: "Каталог и расчёт", exact: true }).click();
    await expect(page.getByText("50 позиций", { exact: true })).toBeVisible();
    await page.getByRole("searchbox", { name: "Поиск по каталогу" }).fill("LED-панель");
    await page.getByRole("button", { name: /Добавить LED-панель/ }).click();
    await page.getByLabel("Название плана").fill("Свет в клиентском зале");
    await page.getByLabel("Количество", { exact: true }).fill("10");
    await page.getByLabel(/Мощность в текущем/).fill("72");
    await page.getByLabel(/Мощность после меры/).fill("36");
    await page.getByLabel(/Часы работы за год до меры/).fill("3000");
    await page.getByLabel(/Оборудование на единицу/).fill("1700");
    await page.getByLabel(/Монтаж на единицу/).fill("800");
    await page.getByLabel(/Дополнительное обслуживание всего узла/).fill("0");
    await page.getByLabel("Обоснование для владельца").fill("В зале подтверждена равная освещённость.");
    await page.getByText("Тарифы и договорные условия расчёта", { exact: true }).click();
    await page.getByLabel(/Ставка, ₽\/кВт/).fill("8");
    await page.getByRole("button", { name: "Рассчитать экономию" }).click();
    await expect(page.getByRole("heading", { name: "Оценка экономии" })).toBeVisible();
    await expect(page.getByText(/35 мес\./).first()).toBeVisible();
    await expect(page.getByText(/8\s640 ₽/).first()).toBeVisible();
    await page.getByRole("button", { name: "Сохранить черновик" }).click();
    await expect(page.getByRole("heading", { name: "Свет в клиентском зале" })).toBeVisible();
    await page.getByRole("button", { name: "Отправить владельцу" }).click();
    const request = page.getByRole("link", { name: /LED-панель/ });
    await expect(request).toBeVisible();
    const requestPath = await request.getAttribute("href");
    expect(requestPath).toMatch(/^\/requests\//);

    await login(owner, stack.origin, "Владелец сети ОПС");
    await owner.goto(`${stack.origin}${requestPath}`);
    const assignee = owner.getByRole("combobox", { name: "Инженер" });
    await chooseSelect(owner, assignee, { label: "Демо-инженер" });
    const kind = owner.getByRole("combobox", { name: "Вид работы" });
    await expect.poll(async () => (await readOptions(kind)).find(o => o.value)).toBeDefined();
    const choice = (await readOptions(kind)).find(o => o.value);
    await chooseSelect(owner, kind, { value: choice!.value });
    await owner.getByLabel("Срок выполнения").fill("2026-12-10T12:00");
    await owner.getByRole("button", { name: "Принять и назначить работу" }).click();
    const related = owner.getByRole("link", { name: /Связанная работа/ });
    await expect(related).toBeVisible();
    const workPath = await related.getAttribute("href");
    await page.goto(`${stack.origin}${workPath}`);
    await page.getByRole("button", { name: "Начать работу" }).click();
    await page.getByLabel("Что выполнено").fill("Установили светильники с равной освещённостью");
    await page.getByLabel("Фактическая дата выполнения").fill("2026-11-15");
    await page.getByLabel("Фактические расходы, ₽").fill("24800");
    await page.getByRole("button", { name: "Отправить на проверку" }).click();
    await expect(page.getByText("Дата выполнения 2026-11-15")).toBeVisible();
    await owner.goto(`${stack.origin}${workPath}`);
    await owner.getByRole("button", { name: "Принять результат" }).click();
    await expect(owner.getByText("Завершена", { exact: true }).first()).toBeVisible();

    const branchPath = new URL(workspace).pathname.replace("/engineering/", "/branches/");
    await owner.goto(`${stack.origin}${branchPath}?month=2026-10`);
    await owner.getByRole("tab", { name: "Аналитика", exact: true }).click();
    await owner.getByText("Сравнить варианты обслуживания", { exact: true }).click();
    await owner.getByRole("button", { name: "Проверить наличие данных" }).click();
    await expect(owner.getByText(/Подтверждённые месяцы.*из 12/)).toBeVisible();

    await page.goto(`${workspace}?tab=plans`);
    await page.getByRole("button", { name: "Открыть расчёт" }).click();
    await expect(page.getByRole("heading", { name: "Эффект после выполнения" })).toBeVisible();
    await expect(page.getByText(/24\s800 ₽/).first()).toBeVisible();

    await page.getByRole("button", { name: "Мониторинг" }).click();
    await page.getByRole("button", { name: "Имитировать блокировку котла" }).click();
    await expect(page.getByRole("heading", { name: /Аварийная блокировка котла/ })).toBeVisible();
    await page.getByRole("button", { name: "Создать заявку", exact: true }).click();
    await expect(page.getByRole("link", { name: "Открыть заявку", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Профиль", exact: true }).click();
    await page.getByRole("button", { name: /Уведомления/ }).click();
    await page.getByRole("link", { name: /Аварийная блокировка котла/ }).click();
    await expect(page.getByRole("heading", { name: /Аварийная блокировка котла/ })).toBeVisible();
    await expect(page.getByRole("button", { name: "Показания и время" }).first()).toHaveAttribute("aria-expanded", "true");
    await page.getByRole("button", { name: "Имитировать восстановление" }).click();
    await expect(page.getByText("Восстановлено", { exact: true }).first()).toBeVisible();

    for (const width of [1440, 768, 360]) {
      await page.setViewportSize({ width, height: 900 });
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 2);
    }
    await page.screenshot({ path: testInfo.outputPath("engineering-mobile.png"), fullPage: false });
    expect(pageErrors).toEqual([]);
  } finally {
    await stack.stop();
    await context.close();
    await ownerContext.close();
  }
});
