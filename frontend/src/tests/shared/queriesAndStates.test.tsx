import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiClientError } from "../../shared/api/client";
import { notificationKeys, scopedQueryKey } from "../../shared/api/queries";
import {
  formatUserScopeSummary,
  getAccessibleNavItems,
  getRoleLabel,
} from "../../shared/lib/roles";
import { EmptyState, ErrorState, LoadingState } from "../../shared/ui/StateViews";

afterEach(() => {
  cleanup();
});

describe("Scoped query keys and role access helpers", () => {
  it("isolates query keys by userId, scopeRevision, resource, and filters", () => {
    const employeeScopeV1 = { userId: "u-emp", scopeRevision: 1 };
    const employeeScopeV2 = { userId: "u-emp", scopeRevision: 2 };
    const managerScopeV1 = { userId: "u-mgr", scopeRevision: 1 };

    const key1 = notificationKeys.list(employeeScopeV1, { limit: 20, offset: 0 });
    const key2 = notificationKeys.list(employeeScopeV2, { limit: 20, offset: 0 });
    const key3 = notificationKeys.list(managerScopeV1, { limit: 20, offset: 0 });
    const key4 = scopedQueryKey(managerScopeV1, "branches", { page: 1 });

    expect(key1).toEqual(["u-emp", 1, "notifications", { limit: 20, offset: 0 }]);
    expect(key2).not.toEqual(key1);
    expect(key3).not.toEqual(key1);
    expect(key4).toEqual(["u-mgr", 1, "branches", { page: 1 }]);
  });

  it("builds role-based navigation and localized scope summaries", () => {
    const adminItems = getAccessibleNavItems("network_owner").map((item) => item.key);
    const employeeItems = getAccessibleNavItems("employee").map((item) => item.key);

    expect(adminItems).toContain("admin");
    expect(adminItems).not.toContain("maintenance");
    expect(employeeItems).not.toContain("admin");
    expect(employeeItems).toContain("maintenance");
    expect(getAccessibleNavItems("engineer").find(item => item.key === "maintenance")?.path).toBe("/work-orders");
    expect(getRoleLabel("network_owner")).toBe("Владелец сети ОПС");

    expect(
      formatUserScopeSummary({
        id: "1",
        version: 1,
        created_at: "2026-11-25T09:00:00Z",
        updated_at: "2026-11-25T09:00:00Z",
        archived_at: null,
        display_name: "Демо",
        role_code: "employee",
        branch_ids: ["b-1"],
        primary_branch_id: "b-1",
        network_id: null,
        region_ids: [],
        active: true,
      }),
    ).toBe("Назначенное отделение");

    expect(
      formatUserScopeSummary({
        id: "2",
        version: 1,
        created_at: "2026-11-25T09:00:00Z",
        updated_at: "2026-11-25T09:00:00Z",
        archived_at: null,
        display_name: "Руководитель",
        role_code: "network_owner",
        branch_ids: [],
        primary_branch_id: null,
        network_id: "11111111-1111-4111-8111-111111111111",
        region_ids: [],
        active: true,
      }),
    ).toBe("Своя сеть ОПС");
  });
});

describe("Shared StateViews", () => {
  it("renders LoadingState and EmptyState honestly without fake numbers", () => {
    render(
      <MemoryRouter>
        <LoadingState title="Загрузка отчёта" description="Подождите…" />
        <EmptyState
          title="Записей пока нет"
          description="Выберите другой период или создайте новую запись."
          actionTo="/"
          actionLabel="На главную"
        />
      </MemoryRouter>,
    );

    expect(screen.getByRole("status")).toHaveTextContent("Загрузка отчёта");
    expect(screen.getByText("Записей пока нет")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "На главную" })).toHaveAttribute("href", "/");
  });

  it("renders friendly 403, 404, 412 states and invokes retry handler", async () => {
    const onRetry = vi.fn();
    const user = userEvent.setup();

    const { rerender } = render(
      <MemoryRouter>
        <ErrorState
          error={
            new ApiClientError({
              status: 403,
              kind: "forbidden",
              code: "FORBIDDEN",
              message: "Раздел доступен только администратору.",
            })
          }
        />
      </MemoryRouter>,
    );
    expect(screen.getByText("Доступ запрещён · 403")).toBeInTheDocument();

    rerender(
      <MemoryRouter>
        <ErrorState
          error={
            new ApiClientError({
              status: 404,
              kind: "not_found",
              code: "NOT_FOUND",
              message: "Отделение не найдено.",
            })
          }
        />
      </MemoryRouter>,
    );
    expect(screen.getByText("Не найдено · 404")).toBeInTheDocument();

    rerender(
      <MemoryRouter>
        <ErrorState
          error={
            new ApiClientError({
              status: 412,
              kind: "precondition",
              code: "STALE_VERSION",
              message: "Запись изменена другим пользователем.",
              requestId: "req-123",
            })
          }
          onRetry={onRetry}
        />
      </MemoryRouter>,
    );

    expect(screen.getByText("Данные были изменены")).toBeInTheDocument();
    expect(screen.getByText("Идентификатор запроса: req-123")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Обновить данные" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
