// Pure helper shared with the admin web app (admin/, through the @shared alias):
// no React Native or Expo imports here.

// The server stores times in UTC, but MySQL hands them back without a zone, so they
// arrive as "2026-12-08T23:17:41". JavaScript would read that as local time; mark
// zone-less timestamps as UTC once, here, so every screen shows the right time.
const NAIVE_TIMESTAMP = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$/;

export function markTimestampsUtc<T>(value: T): T {
  if (typeof value === 'string') {
    return (NAIVE_TIMESTAMP.test(value) ? `${value}Z` : value) as T;
  }
  if (Array.isArray(value)) {
    for (let i = 0; i < value.length; i++) value[i] = markTimestampsUtc(value[i]);
    return value;
  }
  if (value && typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    for (const key of Object.keys(obj)) obj[key] = markTimestampsUtc(obj[key]);
  }
  return value;
}
