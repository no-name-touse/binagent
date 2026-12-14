export function canonicalEntry(href: string): string | null {
  const url = new URL(href);
  if (url.protocol !== "http:" || url.hostname !== "zzuabin.com") return null;
  url.protocol = "https:";
  url.port = "";
  return url.href;
}
