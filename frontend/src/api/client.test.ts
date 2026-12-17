import { expect, test } from "vitest";

import { attachToken } from "./client";

test("attachToken adds Bearer header", () => {
  localStorage.setItem("token", "abc");
  const h = attachToken({ headers: {} } as any);
  expect(h.headers.Authorization).toBe("Bearer abc");
});

test("attachToken leaves headers untouched when no token", () => {
  const h = attachToken({ headers: {} } as any);
  expect(h.headers.Authorization).toBeUndefined();
});
