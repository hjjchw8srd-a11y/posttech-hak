import { useCallback, useEffect, useState } from "react";
import { RouterProvider } from "react-router";

import type { paths } from "../shared/api/schema";
import { AppProviders } from "./providers";
import { createAppRouter } from "./router";

type HealthPayload = paths["/health"]["get"]["responses"]["200"]["content"]["application/json"];

export function App() {
  const [router] = useState(() => createAppRouter({ useFeatureRoutes: true }));
  return (
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>
  );
}

type HealthState =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; payload: HealthPayload };

export function BootstrapApp() {
  const [healthState, setHealthState] = useState<HealthState>({ kind: "loading" });
  const [reloadToken, setReloadToken] = useState(0);

  const handleRetry = useCallback(() => {
    setHealthState({ kind: "loading" });
    setReloadToken((current) => current + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();

    async function loadHealth() {
      try {
        const response = await fetch("/api/v1/health", {
          method: "GET",
          headers: { Accept: "application/json" },
          signal: controller.signal,
        });

        if (!response.ok) {
          throw new Error(`Сервер вернул код состояния ${response.status}.`);
        }

        const payload = (await response.json()) as HealthPayload;
        if (!controller.signal.aborted) {
          setHealthState({ kind: "ready", payload });
        }
      } catch (error) {
        if (controller.signal.aborted) {
          return;
        }
        const message =
          error instanceof Error
            ? error.message
            : "Не удалось получить статус локального сервера.";
        setHealthState({ kind: "error", message });
      }
    }

    void loadHealth();

    return () => {
      controller.abort();
    };
  }, [reloadToken]);

  return (
    <div>
      <header className="app-header">
        <div>
          <p className="app-header-title">Почта. Энергоконтроль</p>
          <p className="app-header-subtitle">Управление эксплуатацией сети</p>
        </div>
      </header>
      <div className="demo-banner" role="note">
        ДЕМО-РЕЖИМ · Демонстрационные данные · Не является официальным сервисом Почты России
      </div>
      <main className="main-container">
        <h1 className="page-title">Подготовка рабочего пространства</h1>
        <p className="page-subtitle">
          Базовая инфраструктура проекта инициализирована. Функциональные разделы будут подключены на следующих этапах.
        </p>

        <section className="surface-card" aria-labelledby="health-heading">
          <h2 id="health-heading" className="card-title">
            Состояние локального API
          </h2>
          {healthState.kind === "loading" && (
            <div role="status" aria-live="polite">
              <div className="skeleton-line" aria-hidden="true" />
              <p>Проверка подключения к локальному серверу…</p>
            </div>
          )}
          {healthState.kind === "error" && (
            <div role="alert">
              <span className="status-badge status-danger">Нет подключения к API</span>
              <p>{healthState.message}</p>
              <button type="button" className="action-button" onClick={handleRetry}>
                Повторить проверку
              </button>
            </div>
          )}
          {healthState.kind === "ready" && (
            <div role="status" aria-live="polite">
              <span className="status-badge status-success">
                Сервер работает · статус: {healthState.payload.status}
              </span>
              <p>
                Режим работы:{" "}
                {healthState.payload.is_demo
                  ? "Демонстрационный локальный режим (DEMO_MODE=true)"
                  : "Стандартный режим"}
              </p>
            </div>
          )}
        </section>

        <section className="surface-card" aria-labelledby="empty-workspace-heading">
          <h2 id="empty-workspace-heading" className="card-title">
            Рабочие модули
          </h2>
          <span className="status-badge status-warning">Этап INT-00 · Ожидает модулей</span>
          <p>
            Реестр отделений, учёт ресурсов, эксплуатация, аналитика, рейтинги и справочники будут добавлены в задачах FE-01–FE-04 и BE-01–BE-07.
          </p>
        </section>
      </main>
    </div>
  );
}
