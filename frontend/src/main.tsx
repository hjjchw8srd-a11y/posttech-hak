import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./app/bootstrap";

const rootElement = document.getElementById("root");
if (!rootElement) {
  throw new Error("Корневой элемент приложения не найден.");
}

createRoot(rootElement).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
