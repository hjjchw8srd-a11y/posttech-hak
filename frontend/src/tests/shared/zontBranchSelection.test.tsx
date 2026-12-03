import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { MemoryRouter } from "react-router";
import { afterAll, afterEach, beforeAll, expect, it, vi } from "vitest";

import { AuthContext, type AuthContextValue } from "../../features/auth/authContext";
import { ZontMonitoringPage } from "../../features/engineering/ZontMonitoringPage";
import { createApiClient, type UserPayload } from "../../shared/api/client";
import { createAppQueryClient } from "../../shared/api/queries";
import { ApiClientContext } from "../../shared/lib/apiContext";
import { chooseOption } from "./chooseOption";

const server = setupServer();
const account: UserPayload = {
  id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", version: 1,
  created_at: "2026-12-01T12:00:00Z", updated_at: "2026-12-01T12:00:00Z", archived_at: null,
  display_name: "Инженер", role_code: "engineer", branch_ids: [], region_ids: [],
  primary_branch_id: null, network_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", active: true,
};
const overview = { devices: [], statistics: { devices: 0, branches: 4019 }, runs: [],
  demo_enabled: true, mode: "demo", sync_seconds: 900, analysis_seconds: 86400 };

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => { cleanup(); server.resetHandlers(); });
afterAll(() => server.close());

it("находит ОПС за пределами первой страницы и передаёт выбранное отделение в ZONT", async () => {
  const user = userEvent.setup();
  const searches: string[] = [];
  const commands: unknown[] = [];
  const branchId = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";
  server.use(
    http.get("*/api/v1/monitoring", () => HttpResponse.json(overview)),
    http.get("*/api/v1/monitoring/incidents", () => HttpResponse.json({ items: [], total: 0 })),
    http.get("*/api/v1/engineering/branches", ({ request }) => {
      const q = new URL(request.url).searchParams.get("q") ?? "";
      searches.push(q);
      return HttpResponse.json({ total: q === "900133" ? 1 : 4019, items: q === "900133" ? [{
        id: branchId, postal_code: "900133", address: "Санкт-Петербург, отделение с газовым котлом",
        latest_month: "2025-12", work_count: 0, overdue_count: 0, declining: [],
      }] : [] });
    }),
    http.post("*/api/v1/monitoring/demo", async ({ request }) => {
      commands.push(await request.json());
      return HttpResponse.json(overview);
    }),
  );
  const auth: AuthContextValue = {
    status: "authenticated", user: account, etag: '"1"', sessionExpiresAt: null,
    noticeMessage: null, isDemoMode: true, login: vi.fn(), loginAsRole: vi.fn(), changePassword: vi.fn(),
    logout: vi.fn(), refreshUser: vi.fn(), handleSessionExpired: vi.fn(), clearNotice: vi.fn(),
  };
  render(<ApiClientContext.Provider value={createApiClient()}>
    <QueryClientProvider client={createAppQueryClient()}><AuthContext.Provider value={auth}>
      <MemoryRouter><ZontMonitoringPage /></MemoryRouter>
    </AuthContext.Provider></QueryClientProvider>
  </ApiClientContext.Provider>);
  await user.type(await screen.findByLabelText("Найти ОПС для ZONT"), "900133");
  await chooseOption(user, screen.getByRole("combobox", { name: "Демонстрационное ОПС" }), branchId);
  await user.click(screen.getByRole("button", { name: "Нормальная работа" }));
  await waitFor(() => expect(commands).toEqual([{ scenario: "normal", branch_id: branchId }]));
  expect(searches).toContain("900133");
});
