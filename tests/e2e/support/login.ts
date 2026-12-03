import { expect, type Page } from "../../../frontend/node_modules/@playwright/test";

import { TEST_PASSWORD } from "./stack";

const roleLogins: Record<string, string> = {
  "Владелец сети ОПС": "e2e-network_owner-1",
  "Сотрудник отделения": "e2e-employee-1",
  "Демо-инженер": "e2e-engineer-1",
};

export async function fillLogin(page: Page, loginOrRole: string, password = TEST_PASSWORD) {
  const accountLogin = page.getByRole("button", { name: "Войти по логину" });
  const login = page.getByLabel("Логин", { exact: true });
  await expect(accountLogin.or(login)).toBeVisible();
  if (await accountLogin.isVisible()) await accountLogin.click();
  await login.fill(roleLogins[loginOrRole] ?? loginOrRole);
  await page.getByLabel("Пароль", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Войти в систему" }).click();
}

export async function changeTemporaryPassword(page: Page, temporary: string, password: string) {
  await expect(page.getByRole("heading", { name: "Смените временный пароль" })).toBeVisible();
  await page.getByLabel("Временный пароль", { exact: true }).fill(temporary);
  await page.getByLabel("Новый пароль", { exact: true }).fill(password);
  await page.getByLabel("Повторите новый пароль", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Сохранить пароль" }).click();
  await expect(page.getByRole("button", { name: "Профиль", exact: true })).toBeVisible();
}

export async function logoutFromProfile(page: Page) {
  await page.getByRole("button", { name: "Профиль", exact: true }).click();
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Вход в систему" })).toBeVisible();
}
