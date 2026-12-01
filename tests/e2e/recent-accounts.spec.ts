import { expect, test } from "../../frontend/node_modules/@playwright/test";

import { fillLogin, logoutFromProfile } from "./support/login";
import { E2EStack } from "./support/stack";

test("Профиль трёх ролей на 360 px и недавние аккаунты после выхода", async ({ browser }) => {
  const stack = new E2EStack({ backendPort: 8167, frontendPort: 5217 });
  const page = await browser.newPage({ viewport: { width: 360, height: 800 } });
  try {
    await stack.start();
    await page.goto(stack.origin + "/login");
    const recent = page.getByRole("region", { name: "Недавние входы" });
    await expect(recent).toHaveCount(0);
    for (const role of ["Владелец сети ОПС", "Сотрудник отделения", "Демо-инженер"]) {
      await fillLogin(page, role);
      const profile = page.getByRole("button", { name: "Профиль", exact: true });
      await profile.focus();
      await page.keyboard.press("Enter");
      const actions = page.getByRole("group", { name: "Действия профиля" });
      await expect(actions.getByRole("link", { name: "Пароль" })).toBeInViewport();
      await expect(actions.getByRole("button", { name: "Выйти" })).toBeInViewport();
      const notifications = actions.getByRole("button", { name: /Уведомления/ });
      await page.keyboard.press("Tab");
      await expect(notifications).toBeFocused();
      await page.keyboard.press("Enter");
      await expect(page.getByRole("region", { name: "Уведомления эксплуатации" })).toBeInViewport();
      await page.keyboard.press("Escape");
      await expect(actions).toBeHidden();
      await expect(profile).toBeFocused();

      await profile.click();
      await page.locator(".topbar-brand-group").click();
      await expect(actions).toBeHidden();
      await profile.click();
      await actions.getByRole("link", { name: "Пароль" }).click();
      await expect(page.getByRole("heading", { name: "Смена пароля" })).toBeVisible();
      await logoutFromProfile(page);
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
