// Vitest setup: ensures a clean localStorage between tests.
// (The DOM environment is provided by the `jsdom` setting in vite.config.ts.)
import { beforeEach } from "vitest";

beforeEach(() => {
  localStorage.clear();
});
