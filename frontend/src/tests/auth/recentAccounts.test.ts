import { beforeEach, describe, expect, it } from "vitest";

import {
  RECENT_ACCOUNTS_KEY,
  clearRecentAccounts,
  readRecentAccounts,
  rememberRecentAccount,
} from "../../features/auth/recentAccounts";

const employee = {
  id: "employee-1",
  display_name: "Демо-сотрудник",
  login: "ops-employee",
  role_code: "employee" as const,
};

describe("Недавние входы", () => {
  beforeEach(() => localStorage.clear());

  it("оставляет пять уникальных профилей и перемещает повторный вход наверх", () => {
    for (let index = 1; index <= 6; index++) {
      rememberRecentAccount({ ...employee, id: `user-${index}`, login: `user-${index}` });
    }

    expect(readRecentAccounts().map((account) => account.login))
      .toEqual(["user-6", "user-5", "user-4", "user-3", "user-2"]);
    rememberRecentAccount({ ...employee, id: "user-4", login: "user-4", role_code: "engineer" });
    expect(readRecentAccounts().map((account) => account.login))
      .toEqual(["user-4", "user-6", "user-5", "user-3", "user-2"]);
    expect(readRecentAccounts()[0]?.role).toBe("engineer");
  });

  it("сохраняет только поля списка, обрабатывает повреждённую запись и очищает историю", () => {
    localStorage.setItem(RECENT_ACCOUNTS_KEY, "{");
    expect(readRecentAccounts()).toEqual([]);
    const model = { ...employee, password: "example-secret", token: "example-token" };
    rememberRecentAccount(model);
    expect(JSON.parse(localStorage.getItem(RECENT_ACCOUNTS_KEY)!)).toEqual([
      { id: employee.id, login: employee.login, name: employee.display_name, role: "employee" },
    ]);
    clearRecentAccounts();
    expect(readRecentAccounts()).toEqual([]);
  });
});
