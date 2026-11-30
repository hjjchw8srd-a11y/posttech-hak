import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { scopedQueryKey } from "../../shared/api/queries";
import type { components } from "../../shared/api/schema";
import { useApiClient } from "../../shared/lib/apiContext";
import { useAuth } from "../auth/authContext";
import { formatWorkDate } from "./workflowApi";

export function EngineerSummary({ onNavigate }: { onNavigate: () => void }) {
  const { user } = useAuth();
  const client = useApiClient();
  const summary = useQuery({ queryKey: scopedQueryKey({ userId: user?.id ?? "", scopeRevision: user?.version ?? 0 }, "engineer-summary"),
    queryFn: ({ signal }) => client.request<components["schemas"]["ServiceSummaryDTO"]>({ method: "GET", path: "/service-requests/summary", signal }), refetchInterval: 30000 });
  if (!summary.data) return null;
  const data = summary.data;
  return <aside className="engineer-summary" aria-label="Моя загрузка">
    <h2>Моя загрузка</h2>
    <dl><div><dt>Закреплено ОПС</dt><dd>{data.branch_count}</dd></div><div><dt>Активных работ</dt><dd>{data.active_works}</dd></div>
      <div><dt>Заявки на рассмотрении</dt><dd>{data.pending_requests}</dd></div><div><dt>Стоимость на согласовании</dt><dd>{data.awaiting_cost}</dd></div></dl>
    {data.next_work ? <Link className="engineer-next-work" onClick={onNavigate} to={`/work-orders/${data.next_work.id}`}><span>Ближайшая работа</span><strong>{data.next_work.title}</strong><small>{formatWorkDate(data.next_work.data.due_at)}</small></Link> : <p className="meta-note">Назначенные работы появятся здесь.</p>}
  </aside>;
}
