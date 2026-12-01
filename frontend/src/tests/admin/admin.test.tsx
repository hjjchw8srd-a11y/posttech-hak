import { chooseOption } from "../shared/chooseOption";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { RouterProvider } from "react-router";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import { AppProviders } from "../../app/providers";
import { createAppRouter } from "../../app/router";
import { AdminPage } from "../../features/admin/AdminPage";
import type { BranchSchema } from "../../features/branches/branchesApi";
import { createApiClient, type UserPayload } from "../../shared/api/client";
import { createAppQueryClient } from "../../shared/api/queries";

const server = setupServer(
  http.get("/api/v1/branches/:id/responsible-users", () => HttpResponse.json({ current: [], candidates: [] })),
);

const BRANCH_1: BranchSchema = {
  id: "55555555-5555-4555-8555-555555555501",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  postal_code: "170000",
  settlement_id: "22222222-2222-4222-8222-222222222201",
  branch_type_id: "33333333-3333-4333-8333-333333333301",
  address: "г. Тверь, ул. Советская, д. 10",
  area_m2: "120",
  floors: 2,
  weekly_open_hours: "54",
  timezone: "Europe/Moscow",
  schedule: [],
  responsible_user_ids: [],
  heating_kind: "central",
  photo_ids: [],
};

const ADMIN_USER: UserPayload = {
  id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  version: 1,
  created_at: "2026-11-25T09:00:00Z",
  updated_at: "2026-11-25T09:00:00Z",
  archived_at: null,
  display_name: "Демо-владелец сети ОПС",
  role_code: "network_owner",
  branch_ids: [],
  primary_branch_id: null,
  network_id: "11111111-1111-4111-8111-111111111111",
  region_ids: [],
  active: true,
};

const EMPLOYEE_USER: UserPayload = {
  ...ADMIN_USER,
  id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
  display_name: "Демо-сотрудник 01",
  role_code: "employee",
  branch_ids: [BRANCH_1.id],
  primary_branch_id: BRANCH_1.id,
  network_id: null,
  region_ids: [],
};

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
});

afterEach(() => {
  server.resetHandlers();
  cleanup();
});

afterAll(() => {
  server.close();
});

function renderAdminApp(initialEntries: string[]) {
  const apiClient = createApiClient({ retryDelaysMs: [0, 0] });
  const queryClient = createAppQueryClient();
  const router = createAppRouter({
    pages: {
      admin: <AdminPage />,
    },
    memoryInitialEntries: initialEntries,
  });
  return render(
    <AppProviders apiClient={apiClient} queryClient={queryClient}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
}

function useProfile(profile: UserPayload) {
  server.use(
    http.get("/api/v1/health", () => HttpResponse.json({ status: "ok", is_demo: true })),
    http.get("/api/v1/auth/me", () =>
      HttpResponse.json(profile, { headers: { ETag: '"1"' } }),
    ),
    http.get("/api/v1/notifications", () =>
      HttpResponse.json({ items: [], total: 0, limit: 20, offset: 0, revision: 1 }),
    ),
  );
}

describe("Управление сотрудниками своей сети", () => {
  it("закрывает раздел управления для сотрудника", async () => {
    useProfile(EMPLOYEE_USER);
    renderAdminApp(["/admin"]);
    expect(await screen.findByText("Доступ запрещён · 403")).toBeInTheDocument();
  });

  it.each([
    { role: "employee", branchIds: ["branch-100"] },
    { role: "engineer", branchIds: ["branch-0", "branch-100"] },
  ] as const)("сохраняет назначенные ОПС для роли $role из списка с пагинацией", async ({ role, branchIds }) => {
    useProfile(ADMIN_USER);
    const branchPages: number[] = [];
    const requests: unknown[] = [];
    const branches = Array.from({ length: 101 }, (_, index) => ({
      ...BRANCH_1,
      id: `branch-${index}`,
      postal_code: String(170000 + index),
    }));
    server.use(
      http.get("/api/v1/users", () =>
        HttpResponse.json({ items: [ADMIN_USER], total: 1, limit: 100, offset: 0, revision: 1 }),
      ),
      http.get("/api/v1/branches", ({ request }) => {
        const params = new URL(request.url).searchParams;
        const offset = Number(params.get("offset"));
        const limit = Number(params.get("limit"));
        expect(limit).toBe(100);
        branchPages.push(offset);
        return HttpResponse.json({
          items: branches.slice(offset, offset + limit),
          total: branches.length,
          limit,
          offset,
          revision: 1,
        });
      }),
      http.post("/api/v1/users", async ({ request }) => {
        requests.push(await request.json());
        return HttpResponse.json(EMPLOYEE_USER, { status: 201 });
      }),
    );
    const user = userEvent.setup();
    renderAdminApp(["/admin"]);
    expect(await screen.findByRole("heading", { name: "Управление сетью" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Добавить сотрудника" }));
    await user.type(screen.getByLabelText("Логин *"), "new-profile");
    await user.type(screen.getByLabelText("Временный пароль *"), "temporary local password");
    await user.type(screen.getByLabelText("Имя пользователя *"), "Новый пользователь");
    await waitFor(() => expect(branchPages).toEqual([0, 100]));
    if (role === "engineer") {
      await chooseOption(user, screen.getByLabelText("Роль"), "engineer");
      const branchesField = screen.getByRole("listbox", { name: "Назначенные отделения *" });
      for (const branchId of branchIds) {
        await user.selectOptions(branchesField, branchId);
      }
    } else {
      await chooseOption(user, screen.getByLabelText("Отделение *"), branchIds[0]);
    }
    await user.click(screen.getByRole("button", { name: "Создать пользователя" }));
    await waitFor(() => expect(requests).toEqual([{
      login: "new-profile",
      temporary_password: "temporary local password",
      display_name: "Новый пользователь",
      role_code: role,
      branch_ids: branchIds,
      region_ids: [],
      active: true,
    }]));
  });
});
