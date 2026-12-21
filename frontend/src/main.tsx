import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

import App from "./App";
import { AuthProvider } from "./auth/AuthContext";
import CursorGlow from "./fx/CursorGlow";
import CommandPalette from "./fx/CommandPalette";
import ScrollProgress from "./fx/ScrollProgress";
import { ThemeProvider } from "./theme/ThemeContext";
import ThemeSwitcher from "./theme/ThemeSwitcher";
import "./index.css";

const root = document.getElementById("root");
if (!root) {
  throw new Error("找不到 #root 挂载节点");
}

ReactDOM.createRoot(root).render(
  <React.StrictMode>
    <ThemeProvider>
      <BrowserRouter>
        <AuthProvider>
          <App />
        </AuthProvider>
        <CommandPalette />
      </BrowserRouter>
      <CursorGlow />
      <ScrollProgress />
      <div className="jp-scanlines" aria-hidden />
      <ThemeSwitcher />
    </ThemeProvider>
  </React.StrictMode>,
);
