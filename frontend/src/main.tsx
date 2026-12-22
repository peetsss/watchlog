import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./fonts.css";
import "./styles.css";
import { App } from "./App";
import { queryClient } from "./lib/query";
import { startRoutePrefetch } from "./lib/startup";

const rootElement = document.getElementById("root");
if (!rootElement) {
  throw new Error("Root element #root not found");
}

startRoutePrefetch(queryClient, window.location.pathname);

createRoot(rootElement).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
