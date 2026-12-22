/**
 * Local notification preferences for the JobPilot notification centre.
 *
 * Preferences are purely client-side and live in `localStorage` under
 * {@link NOTIFICATION_PREFS_STORAGE_KEY}. Every read validates the stored shape
 * field-by-field, so malformed JSON, a missing key, or an unavailable storage
 * backend all degrade to {@link DEFAULT_NOTIFICATION_PREFS} instead of throwing.
 */

/** The three kinds of actionable notification the bell aggregates. */
export type NotificationType = "session" | "task" | "followup";

/** Persisted notification preferences (times are "HH:MM" strings). */
export interface NotificationPrefs {
  sessions: boolean;
  tasks: boolean;
  followups: boolean;
  quietHoursEnabled: boolean;
  quietStart: string;
  quietEnd: string;
}

/** localStorage key holding the notification preferences JSON object. */
export const NOTIFICATION_PREFS_STORAGE_KEY = "jobpilot.notificationPrefs";

/** Defaults: every type enabled, quiet hours off, 22:00–08:00. */
export const DEFAULT_NOTIFICATION_PREFS: Readonly<NotificationPrefs> = Object.freeze({
  sessions: true,
  tasks: true,
  followups: true,
  quietHoursEnabled: false,
  quietStart: "22:00",
  quietEnd: "08:00",
});

/** True when `value` is a 24-hour "HH:MM" string. */
export function isTimeString(value: unknown): value is string {
  return typeof value === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(value);
}

/** True when `value` is a boolean. */
function isBoolean(value: unknown): value is boolean {
  return typeof value === "boolean";
}

/** Convert a validated "HH:MM" string to minutes since midnight. */
function timeToMinutes(value: string): number {
  const [hours, minutes] = value.split(":").map((part) => Number(part));
  return hours * 60 + minutes;
}

/** A fresh copy of the defaults, so callers never share the frozen object. */
export function defaultNotificationPrefs(): NotificationPrefs {
  return { ...DEFAULT_NOTIFICATION_PREFS };
}

/**
 * Read preferences from localStorage, validating every field. Any field that is
 * missing or the wrong type falls back to its default, and a wholly invalid
 * payload (bad JSON, non-object) yields the defaults.
 */
export function readNotificationPrefs(): NotificationPrefs {
  const prefs = defaultNotificationPrefs();
  try {
    if (typeof localStorage === "undefined") return prefs;
    const raw = localStorage.getItem(NOTIFICATION_PREFS_STORAGE_KEY);
    if (!raw) return prefs;
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return prefs;
    }
    const record = parsed as Record<string, unknown>;
    if (isBoolean(record.sessions)) prefs.sessions = record.sessions;
    if (isBoolean(record.tasks)) prefs.tasks = record.tasks;
    if (isBoolean(record.followups)) prefs.followups = record.followups;
    if (isBoolean(record.quietHoursEnabled)) {
      prefs.quietHoursEnabled = record.quietHoursEnabled;
    }
    if (isTimeString(record.quietStart)) prefs.quietStart = record.quietStart;
    if (isTimeString(record.quietEnd)) prefs.quietEnd = record.quietEnd;
    return prefs;
  } catch {
    return prefs;
  }
}

/**
 * Persist preferences, sanitising each field so corrupt values never reach
 * storage. Never throws (private mode / full quota is ignored).
 */
export function writeNotificationPrefs(prefs: NotificationPrefs): void {
  try {
    if (typeof localStorage === "undefined") return;
    const safe: NotificationPrefs = {
      sessions: isBoolean(prefs.sessions) ? prefs.sessions : DEFAULT_NOTIFICATION_PREFS.sessions,
      tasks: isBoolean(prefs.tasks) ? prefs.tasks : DEFAULT_NOTIFICATION_PREFS.tasks,
      followups: isBoolean(prefs.followups)
        ? prefs.followups
        : DEFAULT_NOTIFICATION_PREFS.followups,
      quietHoursEnabled: isBoolean(prefs.quietHoursEnabled)
        ? prefs.quietHoursEnabled
        : DEFAULT_NOTIFICATION_PREFS.quietHoursEnabled,
      quietStart: isTimeString(prefs.quietStart)
        ? prefs.quietStart
        : DEFAULT_NOTIFICATION_PREFS.quietStart,
      quietEnd: isTimeString(prefs.quietEnd)
        ? prefs.quietEnd
        : DEFAULT_NOTIFICATION_PREFS.quietEnd,
    };
    localStorage.setItem(NOTIFICATION_PREFS_STORAGE_KEY, JSON.stringify(safe));
  } catch {
    // Storage may be unavailable; preferences simply do not persist.
  }
}

/** Map a notification type to the preference flag that controls it. */
export function isTypeEnabled(prefs: NotificationPrefs, type: NotificationType): boolean {
  if (type === "session") return prefs.sessions;
  if (type === "task") return prefs.tasks;
  return prefs.followups;
}

/**
 * Whether `date` falls inside the configured quiet-hours window.
 *
 * Handles overnight ranges where the start is later than the end (the default
 * 22:00–08:00 spans midnight): the window is then `>= start || < end`. A
 * same-start/end window is treated as empty so it never silences notifications.
 */
export function isQuietHours(
  prefs: NotificationPrefs,
  date: Date = new Date(),
): boolean {
  if (!prefs.quietHoursEnabled) return false;
  if (!isTimeString(prefs.quietStart) || !isTimeString(prefs.quietEnd)) return false;
  const start = timeToMinutes(prefs.quietStart);
  const end = timeToMinutes(prefs.quietEnd);
  if (start === end) return false;
  const now = date.getHours() * 60 + date.getMinutes();
  if (start < end) return now >= start && now < end;
  return now >= start || now < end;
}
