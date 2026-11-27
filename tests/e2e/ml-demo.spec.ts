import { expect, test } from "../../frontend/node_modules/@playwright/test";

import { E2EStack } from "./support/stack";

test.use({ actionTimeout: 15_000 });

test("unified registry serves historic rankings, source data and persisted forecasts", async ({ page }) => {
  const stack = new E2EStack();
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  const serverErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error" && !message.text().includes("status of 401")) {
      consoleErrors.push(message.text());
    }
  });
  page.on("response", (response) => {
    if (response.status() >= 500) serverErrors.push(response.url());
  });

  try {
    await stack.startPrimary("data/synthetic/data.zip");
    await page.goto("/login");
    await page.locator("label.demo-user-option").filter({ hasText: "Руководитель сети" }).click();
    await page.getByRole("button", { name: "Войти в систему" }).click();
    const navigation = page.getByRole("navigation", { name: "Основная навигация" });

    await expect(page.getByRole("heading", { name: "Обзор сети" })).toBeVisible();
    await page.getByLabel("Период").selectOption("2025-03");
    await expect(page.getByRole("img", { name: "График динамики потребления" })
      .getByRole("application")).toBeVisible();
    await expect(page.getByRole("img", { name: "График динамики известных начислений" })).toBeVisible();
    await expect(page.getByText("Отделения в выборке")).toBeVisible();

    await navigation.getByRole("link", { name: "Отделения", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Найдено отделений: 2000" })).toBeVisible();
    await expect(page.getByText("Показано 1–25 из 2000")).toBeVisible();
    await page.getByRole("button", { name: "Вперёд" }).click();
    await expect(page.getByText("Показано 26–50 из 2000")).toBeVisible();
    await page.getByLabel("Регион", { exact: true }).selectOption({ label: "Пермский край" });
    await expect(page.getByRole("heading", { name: "Найдено отделений: 2000" })).toHaveCount(0);
    await page.getByLabel("Населённый пункт").selectOption({ label: "Пермь" });
    await expect(page.getByRole("table").getByRole("cell", { name: /^Пермь/ }).first()).toBeVisible();
    await expect(page.getByText("Синтетические паспорта. Только чтение.")).toBeVisible();
    await expect(page.getByRole("button", { name: /Добавить|Редактировать|Сохранить/ })).toHaveCount(0);

    await navigation.getByRole("link", { name: "Рейтинг", exact: true }).click();
    await page.getByRole("button", { name: "Прогноз LightGBM" }).click();
    await page.getByLabel("Период").selectOption("2025-03");
    const rankedBranch = page.getByRole("row").filter({ hasText: "OPS-1285" });
    await expect(rankedBranch.getByRole("cell", { name: /6\s207,97\s₽/u })).toBeVisible();
    const savedForecast = page.waitForResponse((response) => {
      const url = new URL(response.url());
      return response.ok() && url.pathname.endsWith("/resource-forecasts")
        && url.searchParams.get("from") === "2025-03-01" && url.searchParams.get("resource") === "heat";
    }, { timeout: 15_000 });
    await rankedBranch.getByRole("link", { name: "OPS-1285" }).click();
    const api = await (await savedForecast).json();
    expect(api.items).toHaveLength(1);
    expect(api.items[0].actual).toBe("3.852");
    expect(Number(api.items[0].forecast)).toBeCloseTo(1.30352, 5);
    expect(api.items[0].excess_cost).toBe("6207.97");
    await expect(page.getByRole("heading", { name: "OPS-1285", exact: true })).toBeVisible();
    await expect(page.getByText("Погодозависимая автоматика", { exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "3,852 Гкал", exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "1,30352 Гкал", exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "1,38697 Гкал", exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: /6\s207,97\s₽/u })).toBeVisible();
    await expect(page.getByText("Выше порога")).toBeVisible();
    await page.getByRole("link", { name: "Показания и тарифы" }).click();
    await expect(page.getByRole("heading", { name: "Исходные показания" })).toBeVisible();
    await expect(page.getByRole("cell", { name: "Индивидуальный учёт" })).toBeVisible();
    await expect(page.getByRole("img", { name: "График динамики потребления" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "История тарифов" })).toBeVisible();
    await expect(page.getByRole("cell", { name: /2\s435,95/u }).first()).toBeVisible();
    await page.getByRole("link", { name: "Оценка тепла", exact: true }).click();

    for (const resource of ["electricity", "water", "gas"]) {
      await page.getByLabel("Ресурс").selectOption(resource);
      await expect(page.getByText("Для этого ресурса ML-модель недоступна")).toBeVisible();
      await expect(page.getByRole("table")).toHaveCount(0);
    }
    const registry = await (await page.request.get("/api/v1/branches?limit=100")).json();
    const electricOnly = registry.items.find(
      (branch: { heating_type: string | null }) => branch.heating_type === "electric_only",
    );
    expect(electricOnly).toBeTruthy();
    await page.goto(`/branches/${electricOnly.id}?month=2025-03&resource=heat`);
    await expect(page.getByText("Прогноз неприменим")).toBeVisible();
    await expect(page.getByRole("table")).toHaveCount(0);
    await page.goto("/analytics?month=2025-03");
    await expect(page.getByText("Известная стоимость превышений порога")).toBeVisible();
    await page.getByLabel("Регион", { exact: true }).selectOption({ label: "Пермский край" });
    await page.getByLabel("Населённый пункт").selectOption({ label: "Пермь" });
    await page.getByLabel("Найти ОПС для фильтра").fill("OPS-1285");
    await page.getByRole("button", { name: "Найти ОПС", exact: true }).click();
    await page.getByLabel("Отделение", { exact: true }).selectOption(api.items[0].branch_id);
    const observed = page.getByRole("row").filter({ hasText: "OPS-1285" });
    await expect(observed.getByRole("cell", { name: "3,852", exact: true })).toBeVisible();
    await expect(observed.getByRole("cell", { name: /9\s383,28\s₽/u })).toBeVisible();
    await page.getByRole("button", { name: "Аномалии", exact: true }).click();
    await expect(observed.getByText("Выше порога")).toBeVisible();
    await page.getByRole("button", { name: "Рекомендации", exact: true }).click();
    await expect(observed.getByText(/Проверить/)).toBeVisible();
    await page.getByRole("button", { name: "Потребление", exact: true }).click();
    await page.getByLabel("Период").selectOption("2024-03");
    await expect(observed.getByRole("cell", { name: "3,852", exact: true })).toHaveCount(0);
    await expect(observed.getByText("За выбранный период прогнозов нет")).toBeVisible();
    await page.getByLabel("Ресурс").selectOption("electricity");
    await expect(page.getByRole("heading", { name: "Фактические данные недоступны" })).toBeVisible();
    await expect(page.getByRole("img", { name: "График динамики потребления" })).toHaveCount(0);
    await navigation.getByRole("link", { name: "Ресурсы и показания", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Ресурсы и показания" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Найдено отделений: 2000" })).toBeVisible();
    await page.goto("/rating?metric=peers&month=2025-03");
    await expect(
      page.getByRole("columnheader", { name: "К уровню аналогов, %" }),
    ).toBeVisible({ timeout: 30_000 });
    await page.getByLabel("Группировка").selectOption("region");
    await expect(page.getByRole("columnheader", { name: "ОПС в расчёте" })).toBeVisible();
    await expect(page.getByRole("cell", { name: "Пермский край" })).toBeVisible();
    await page.getByLabel("Группировка").selectOption("settlement");
    await page.getByLabel("Регион", { exact: true }).selectOption({ label: "Пермский край" });
    await expect(page.getByRole("cell", { name: "Пермь", exact: true })).toBeVisible();
    await page.goto("/reports?month=2025-03");
    const download = page.waitForEvent("download");
    await page.getByRole("link", { name: "Скачать CSV" }).click();
    expect((await download).suggestedFilename()).toBe("heat-excess-2025-03.csv");
    const analyticsDownload = page.waitForEvent("download");
    await page.getByRole("link", { name: "Потребление XLSX" }).click();
    expect((await analyticsDownload).suggestedFilename()).toBe("source-consumption-2025-03.xlsx");
    await expect(page.getByRole("link", { name: "Отделения CSV" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Показания XLSX" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Аналоги XLSX" })).toBeVisible();
    await page.goto("/maintenance");
    await expect(page.getByRole("heading", { name: "Журнал работ недоступен" })).toBeVisible();
    await page.getByRole("button", { name: "Выйти", exact: true }).click();
    await page.locator("label.demo-user-option").filter({ hasText: "Администратор" }).click();
    await page.getByRole("button", { name: "Войти в систему" }).click();
    await page.getByRole("navigation", { name: "Основная навигация" })
      .getByRole("link", { name: "Управление", exact: true }).click();
    await expect(page.getByRole("table").getByRole("row")).toHaveCount(6);
    await page.getByRole("button", { name: "Справочники и роли" }).click();
    await expect(page.getByText("Пермский край")).toBeVisible();
    await page.getByRole("button", { name: "Аудит", exact: true }).click();
    await expect(page.getByRole("columnheader", { name: "Действие" })).toBeVisible();
    await page.getByRole("button", { name: "Выйти", exact: true }).click();
    await page.locator("label.demo-user-option").filter({ hasText: "Региональный менеджер" }).click();
    await page.getByRole("button", { name: "Войти в систему" }).click();
    await page.getByRole("navigation", { name: "Основная навигация" })
      .getByRole("link", { name: "Аналитика", exact: true }).click();
    await expect(page.getByLabel("Регион", { exact: true }).locator("option")).toHaveText([
      "Все доступные регионы", "Пермский край",
    ]);
    await expect(page.getByRole("navigation", { name: "Основная навигация" })
      .getByRole("link", { name: "Управление", exact: true })).toHaveCount(0);
    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
    expect(serverErrors).toEqual([]);
  } finally {
    await stack.stop();
  }
});
