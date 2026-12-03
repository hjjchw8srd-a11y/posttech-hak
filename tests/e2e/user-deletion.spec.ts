import { expect, test } from "../../frontend/node_modules/@playwright/test";
import { readFileSync } from "node:fs";

import { fillLogin } from "./support/login";
import { E2EStack } from "./support/stack";

test("Владелец удаляет сотрудника после подтверждения и отзывает его сессию", async ({ browser }) => {
  const stack = new E2EStack({ backendPort: 8166, frontendPort: 5216 });
  const owner = await browser.newPage();
  const employee = await browser.newPage();
  try {
    await stack.start();
    await employee.goto(stack.origin + "/login");
    await fillLogin(employee, "Сотрудник отделения");
    await expect(employee.getByRole("button", { name: "Профиль", exact: true })).toBeVisible();
    const me = await employee.request.get(stack.origin + "/api/v1/auth/me");
    expect(me.ok()).toBeTruthy();
    const profile = await me.json();
    const path = stack.origin + "/api/v1/users/" + profile.id;

    await owner.goto(stack.origin + "/login");
    await fillLogin(owner, "Владелец сети ОПС");
    await owner.getByRole("link", { name: "Управление", exact: true }).click();
    const deleteAction = owner.getByRole("button", { name: "Удалить " + profile.display_name, exact: true });
    const dialog = owner.getByRole("dialog");
    const confirm = dialog.getByRole("button", { name: "Подтвердить удаление", exact: true });
    await deleteAction.click();
    const cancel = dialog.getByRole("button", { name: "Отмена", exact: true });
    await expect(cancel).toBeFocused();
    await cancel.click();
    await expect(dialog).toHaveCount(0);
    await expect(deleteAction).toBeFocused();
    expect((await employee.request.get(stack.origin + "/api/v1/auth/me")).ok()).toBeTruthy();

    await deleteAction.click();
    const latest = await owner.request.get(path);
    const renamed = "Сотрудник с обновлённым именем";
    const update = await owner.request.patch(path, {
      headers: { Origin: stack.origin, "If-Match": latest.headers().etag },
      data: { display_name: renamed },
    });
    expect(update.ok()).toBeTruthy();
    await confirm.click();
    await expect(dialog.getByRole("alert")).toContainText("Учётная запись изменилась");
    await expect(confirm).toBeDisabled();
    expect((await employee.request.get(stack.origin + "/api/v1/auth/me")).ok()).toBeTruthy();

    await cancel.click();
    await owner.getByRole("button", { name: "Удалить " + renamed, exact: true }).click();
    await expect(dialog).toContainText(renamed);
    await confirm.click();
    await expect(owner.getByRole("status").filter({ hasText: "Учётная запись" })).toContainText(renamed);
    await expect(owner.getByRole("row").filter({ hasText: renamed })).toHaveCount(0);
    expect((await employee.request.get(stack.origin + "/api/v1/auth/me")).status()).toBe(401);
    expect((await owner.request.get(path)).status()).toBe(404);
    const snapshot = JSON.parse(readFileSync(stack.stateFile, "utf8"));
    expect(snapshot.collections.users).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: profile.id, archived_at: expect.any(String) }),
    ]));
    expect(snapshot.collections.audit_logs).toEqual(expect.arrayContaining([
      expect.objectContaining({ action: "user.archive", entity_id: profile.id }),
    ]));
    await employee.goto(stack.origin + "/login");
    await fillLogin(employee, "Сотрудник отделения");
    await expect(employee.getByRole("alert")).toHaveText("Неверный логин или пароль.");
  } finally {
    await owner.close();
    await employee.close();
    await stack.stop();
  }
});
