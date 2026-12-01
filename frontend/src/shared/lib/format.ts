export function formatRuDateTime(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return new Intl.DateTimeFormat("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(parsed);
}

export function formatRuDate(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return new Intl.DateTimeFormat("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  }).format(parsed);
}

export function sanitizeRedirectTarget(rawTarget: unknown): string {
  if (typeof rawTarget !== "string" || !rawTarget.startsWith("/")) {
    return "/";
  }
  if (rawTarget.startsWith("//") || rawTarget.startsWith("/login")) {
    return "/";
  }
  return rawTarget;
}

function formatMonth(month: Date) {
  return `${month.getFullYear()}-${String(month.getMonth() + 1).padStart(2, "0")}`;
}

export function currentMonth() {
  return formatMonth(new Date());
}

export function previousMonth() {
  const now = new Date();
  return formatMonth(new Date(now.getFullYear(), now.getMonth() - 1, 1));
}
