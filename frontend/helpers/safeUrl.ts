/**
 * Image URLs come from the server, which already requires https; check again so
 * a bad value can never make the app load plain-http (or other scheme) content.
 */
export function httpsOnly(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  return /^https:\/\/[^\s/@]+\/?\S*$/i.test(trimmed) ? trimmed : null;
}

/** Drop a non-https icon_url from anything portfolio-shaped. */
export function withSafeIcon<T extends { icon_url?: string | null }>(item: T): T {
  return { ...item, icon_url: httpsOnly(item.icon_url) };
}
