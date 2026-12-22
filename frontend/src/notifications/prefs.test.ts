/**
 * Notification preference storage and quiet-hours logic. Covers the defaults,
 * graceful fallback from corrupt storage, overnight quiet windows, and the
 * type-to-flag mapping that the bell uses to filter items.
 */

import { beforeEach, describe, expect, it } from "vitest";

import {
  DEFAULT_NOTIFICATION_PREFS,
  NOTIFICATION_PREFS_STORAGE_KEY,
  isQuietHours,
  isTypeEnabled,
  readNotificationPrefs,
  writeNotificationPrefs,
  type NotificationPrefs,
} from "./prefs";

function prefs(overrides: Partial<NotificationPrefs> = {}): NotificationPrefs {
  return { ...DEFAULT_NOTIFICATION_PREFS, ...overrides };
}

beforeEach(() => {
  localStorage.clear();
});

describe("notification prefs defaults", () => {
  it("returns all-enabled, quiet-disabled 22:00–08:00 defaults when empty", () => {
    expect(readNotificationPrefs()).toEqual({
      sessions: true,
      tasks: true,
      followups: true,
      quietHoursEnabled: false,
      quietStart: "22:00",
      quietEnd: "08:00",
    });
  });
});

describe("readNotificationPrefs fallback", () => {
  it("falls back to defaults on invalid JSON", () => {
    localStorage.setItem(NOTIFICATION_PREFS_STORAGE_KEY, "{ not json");
    expect(readNotificationPrefs()).toEqual(DEFAULT_NOTIFICATION_PREFS);
  });

  it("falls back to defaults when the payload is not an object", () => {
    localStorage.setItem(NOTIFICATION_PREFS_STORAGE_KEY, JSON.stringify(["nope"]));
    expect(readNotificationPrefs()).toEqual(DEFAULT_NOTIFICATION_PREFS);
  });

  it("keeps valid fields but replaces invalid types/times with defaults", () => {
    localStorage.setItem(
      NOTIFICATION_PREFS_STORAGE_KEY,
      JSON.stringify({
        sessions: false,
        tasks: "yes",
        quietHoursEnabled: true,
        quietStart: "25:99",
        quietEnd: "07:30",
      }),
    );
    expect(readNotificationPrefs()).toEqual({
      sessions: false,
      tasks: true,
      followups: true,
      quietHoursEnabled: true,
      quietStart: "22:00",
      quietEnd: "07:30",
    });
  });
});

describe("writeNotificationPrefs", () => {
  it("round-trips a written value", () => {
    writeNotificationPrefs(prefs({ followups: false, quietHoursEnabled: true, quietStart: "23:00" }));
    expect(readNotificationPrefs().followups).toBe(false);
    expect(readNotificationPrefs().quietHoursEnabled).toBe(true);
    expect(readNotificationPrefs().quietStart).toBe("23:00");
  });
});

describe("isQuietHours", () => {
  it("handles an overnight 22:00–08:00 window", () => {
    const value = prefs({ quietHoursEnabled: true });
    expect(isQuietHours(value, new Date(2024, 0, 1, 23, 0, 0))).toBe(true);
    expect(isQuietHours(value, new Date(2024, 0, 1, 2, 0, 0))).toBe(true);
    expect(isQuietHours(value, new Date(2024, 0, 1, 7, 59, 0))).toBe(true);
    expect(isQuietHours(value, new Date(2024, 0, 1, 12, 0, 0))).toBe(false);
    expect(isQuietHours(value, new Date(2024, 0, 1, 8, 0, 0))).toBe(false);
  });

  it("handles a same-day window", () => {
    const value = prefs({ quietHoursEnabled: true, quietStart: "09:00", quietEnd: "17:00" });
    expect(isQuietHours(value, new Date(2024, 0, 1, 12, 0, 0))).toBe(true);
    expect(isQuietHours(value, new Date(2024, 0, 1, 18, 0, 0))).toBe(false);
  });

  it("is never quiet when disabled", () => {
    expect(
      isQuietHours(prefs({ quietHoursEnabled: false }), new Date(2024, 0, 1, 23, 0, 0)),
    ).toBe(false);
  });
});

describe("isTypeEnabled", () => {
  it("maps each notification type to its flag", () => {
    const value = prefs({ sessions: false, tasks: true, followups: false });
    expect(isTypeEnabled(value, "session")).toBe(false);
    expect(isTypeEnabled(value, "task")).toBe(true);
    expect(isTypeEnabled(value, "followup")).toBe(false);
  });
});
