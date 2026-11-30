import { workflowHandlers } from "./shared/workflowHandlers";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HttpResponse, http } from "msw";
import { setupServer } from "msw/node";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import { BootstrapApp } from "../app/bootstrap";

const server = setupServer(...workflowHandlers);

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

describe("BootstrapApp", () => {
  it("transitions from loading to ready when health succeeds", async () => {
    server.use(
      http.get("/api/v1/health", () => {
        return HttpResponse.json({ status: "ok", is_demo: true });
      }),
    );

    render(<BootstrapApp />);

    expect(
      screen.getByText("Проверка подключения к локальному серверу…"),
    ).toBeInTheDocument();

    expect(
      await screen.findByText("Сервер работает · статус: ok"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Демонстрационный локальный режим \(DEMO_MODE=true\)/),
    ).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("ДЕМО-РЕЖИМ");
  });

  it("shows error state on failure and retries successfully", async () => {
    let attempts = 0;
    server.use(
      http.get("/api/v1/health", () => {
        attempts += 1;
        if (attempts === 1) {
          return HttpResponse.json(
            {
              error: {
                code: "STORAGE_BUSY",
                message: "Сервер временно недоступен.",
                details: [],
                request_id: "00000000-0000-0000-0000-000000000001",
              },
            },
            { status: 503 },
          );
        }
        return HttpResponse.json({ status: "ok", is_demo: true });
      }),
    );

    const user = userEvent.setup();
    render(<BootstrapApp />);

    expect(
      await screen.findByText("Нет подключения к API"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Сервер вернул код состояния 503."),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: "Повторить проверку" }),
    );

    await waitFor(() => {
      expect(
        screen.getByText("Сервер работает · статус: ok"),
      ).toBeInTheDocument();
    });
    expect(attempts).toBe(2);
  });
});
