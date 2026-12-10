import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/marcellus/400.css";
import "@fontsource-variable/manrope/index.css";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/shell.css";
import "./styles/today.css";
import "./styles/roster.css";
import "./styles/character.css";
import "./styles/teams.css";
import "./styles/log.css";
import "./styles/explore.css";
import App from "./App.tsx";

const rootEl = document.getElementById("root");
if (rootEl) {
  createRoot(rootEl).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}
