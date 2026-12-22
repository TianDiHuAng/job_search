import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

import "@fontsource/archivo-black/400.css";
import "@fontsource/jetbrains-mono/500.css";
import "@fontsource/manrope/400.css";
import "@fontsource/manrope/600.css";
import "@fontsource/newsreader/600.css";
import "@fontsource/sora/600.css";
import "@fontsource/sora/700.css";
import "@fontsource/space-grotesk/500.css";
import "@fontsource/space-grotesk/700.css";

import App from "./App";
import { AuthProvider } from "./auth/AuthContext";
import CursorGlow from "./fx/CursorGlow";
import CommandPalette from "./fx/CommandPalette";
import ScrollProgress from "./fx/ScrollProgress";
import { ThemeProvider } from "./theme/ThemeContext";
import ThemeSwitcher from "./theme/ThemeSwitcher";
import { ToastProvider } from "./ui/Toast";
import MobileTabBar from "./ui/MobileTabBar";
import KeyboardShortcuts from "./ui/KeyboardShortcuts";
import SkipLink from "./ui/SkipLink";
import "./index.css";

const root = document.getElementById("root");
if (!root) {
  throw new Error("找不到 #root 挂载节点");
}

ReactDOM.createRoot(root).render(
  <React.StrictMode>
    <ThemeProvider>
      <SkipLink />
      <ToastProvider>
        <BrowserRouter>
          <AuthProvider>
            <App />
          </AuthProvider>
          <CommandPalette />
          <KeyboardShortcuts />
          <MobileTabBar />
        </BrowserRouter>
        <CursorGlow />
        <ScrollProgress />
        <div className="jp-scanlines" aria-hidden />
        <ThemeSwitcher />
      </ToastProvider>
    </ThemeProvider>
  </React.StrictMode>,
);
