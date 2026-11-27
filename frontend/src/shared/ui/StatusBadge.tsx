import type { ReactNode } from "react";

export type BadgeTone = "neutral" | "info" | "success" | "warning" | "danger";

interface StatusBadgeProps {
  tone?: BadgeTone;
  children: ReactNode;
}

const TONE_CLASS_MAP: Readonly<Record<BadgeTone, string>> = {
  neutral: "status-badge status-neutral",
  info: "status-badge status-info",
  success: "status-badge status-success",
  warning: "status-badge status-warning",
  danger: "status-badge status-danger",
};

export function StatusBadge({ tone = "neutral", children }: StatusBadgeProps) {
  return <span className={TONE_CLASS_MAP[tone]}>{children}</span>;
}
