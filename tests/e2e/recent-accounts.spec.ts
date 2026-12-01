import { expect, test } from "../../frontend/node_modules/@playwright/test";

import { fillLogin } from "./support/login";
import { E2EStack } from "./support/stack";

test("На экране входа доступны последние аккаунты с ролями и подстановкой логина", async ({ browser }) => {
  const stack = new E2EStack({ backendPort: 8167, frontendPort: 5217 });
  const page = await browser.newPage({ viewport: { width: 360, height: 800 } });
  try {
    await stack.start();
    await page.goto(stack.origin + "/login");
    const recent = page.getByRole("region", { name: "Недавние входы" });
    await expect(recent).toHaveCount(0);
    for (const role of ["Владелец сети ОПС", "Сотрудник отделения", "Демо-инженер"]) {
      await fillLogin(page, role);
      const logout = page.getByRole("button", { name: "Выйти", exact: true });
      await expect(logout).toBeVisible();
      await logout.click();
      await expect(page.getByRole("heading", { name: "Вход в систему" })).toBeVisible();
    }
    // Reopen the page to verify the entries really belong to this browser.
    await page.reload();
    const lastAccounts = recent.getByRole("listitem");
    await expect(lastAccounts).toHaveCount(3);
    await expect(lastAccounts.nth(0)).toContainText("e2e-engineer-1");
    await expect(lastAccounts.nth(0)).toContainText("Инженер");
    await expect(lastAccounts.nth(1)).toContainText("Сотрудник отделения");
    await expect(lastAccounts.nth(2)).toContainText("Владелец сети ОПС");
    const password = page.getByLabel("Пароль", { exact: true });
    await password.fill("пароль, который нужно убрать");
    await lastAccounts.nth(1).getByRole("button").click();
    await expect(page.getByLabel("Логин", { exact: true })).toHaveValue("e2e-employee-1");
    await expect(password).toHaveValue("");
    await expect(password).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    await page.getByRole("button", { name: "Очистить историю входов" }).click();
    await page.reload();
    await expect(recent).toHaveCount(0);
  } finally {
    await page.close();
    await stack.stop();
  }
});
