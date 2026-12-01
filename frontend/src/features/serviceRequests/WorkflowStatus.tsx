import type { ReactNode } from "react";

export function WorkflowStatus({ status, children }: { status: string; children: ReactNode }) {
  return <span className={`status-badge workflow-status workflow-status-${status}`}>{children}</span>;
}
