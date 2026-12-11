export const DEFAULT_TARGET_URL = "http://127.0.0.1:5173/";

export function normalizeTargetUrl(value = DEFAULT_TARGET_URL) {
  if (typeof value !== "string" || !value.trim() || value.length > 2048) {
    throw new Error("Enter a valid HTTP or HTTPS website URL.");
  }

  let url;
  try {
    url = new URL(value.trim());
  } catch {
    throw new Error("Enter a valid HTTP or HTTPS website URL.");
  }

  if (!["http:", "https:"].includes(url.protocol) || !url.hostname || url.username || url.password) {
    throw new Error("Enter a valid HTTP or HTTPS website URL without credentials.");
  }

  url.hash = "";
  return url.toString();
}

export function isDemoTarget(value) {
  const url = new URL(value);
  return ["127.0.0.1", "localhost"].includes(url.hostname) && url.port === "5173";
}

export function getBrowserStartUrl(targetUrl = DEFAULT_TARGET_URL, variant = "original") {
  const url = new URL(normalizeTargetUrl(targetUrl));
  if (isDemoTarget(url.toString())) {
    if (variant === "original") url.searchParams.delete("variant");
    else url.searchParams.set("variant", variant);
  }
  return url.toString();
}
