import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { scopedQueryKey } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { SelectField } from "../../shared/ui/SelectField";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { useAuth } from "../auth/authContext";
import { fetchAllBranches, fetchBranchEquipment } from "../branches/branchesApi";
import { PRIORITY_LABELS, requestList, type RequestCreate, type ServiceRequest } from "./workflowApi";

export function RequestCreatePage() {
  const { user } = useAuth();
  const client = useApiClient();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const scope = { userId: user?.id ?? "", scopeRevision: user?.version ?? 0 };
  const [branchId, setBranchId] = useState("");
  const [equipmentId, setEquipmentId] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState<RequestCreate["priority"]>("normal");
  const [urgencyReason, setUrgencyReason] = useState("");
  const attempt = useRef({ body: "", key: "" });
  const branches = useQuery({ queryKey: scopedQueryKey(scope, "branches", { all: true }),
    queryFn: ({ signal }) => fetchAllBranches(client, signal) });
  const selectedBranch = branchId || branches.data?.items[0]?.id || "";
  const equipment = useQuery({ queryKey: scopedQueryKey(scope, "request-equipment", selectedBranch),
    queryFn: ({ signal }) => fetchBranchEquipment(client, selectedBranch, signal), enabled: Boolean(selectedBranch) });
  const openRequests = useQuery({ queryKey: scopedQueryKey(scope, "service-requests", { branch_id: selectedBranch, equipment_id: equipmentId }),
    queryFn: ({ signal }) => requestList(client, { branch_id: selectedBranch, equipment_id: equipmentId, limit: 100 }, signal), enabled: Boolean(equipmentId) });
  const duplicates = openRequests.data?.items.filter(item => item.equipment_id === equipmentId && item.data.status !== "rejected" && item.data.work_status !== "completed") ?? [];
  const create = useMutation({
    mutationFn: (body: RequestCreate) => {
      const serialized = JSON.stringify(body);
      if (attempt.current.body !== serialized) attempt.current = { body: serialized, key: crypto.randomUUID() };
      return client.request<ServiceRequest>({ method: "POST", path: "/service-requests", body,
        idempotencyKey: attempt.current.key, allowExplicitRetryWithSameKey: true });
    },
    onSuccess: item => {
      void cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "service-requests").slice(0, 3) });
      navigate(`/requests/${item.id}`, { replace: true });
    },
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate({ branch_id: selectedBranch, equipment_id: equipmentId || null, title, description,
      priority, urgency_reason: urgencyReason });
  }
  return <section className="workflow-page">
    <Link to="/requests" className="text-action">← К заявкам</Link>
    <h1 className="page-title">Новая заявка</h1>
    <p className="page-subtitle">Опишите неисправность. Руководитель рассмотрит заявку и назначит работу.</p>
    {branches.isPending && <LoadingState title="Загружаем доступные ОПС" />}
    {branches.isError && <ErrorState error={branches.error} onRetry={() => void branches.refetch()} />}
    <form className="surface-card workflow-form" onSubmit={submit} aria-busy={create.isPending}>
      <fieldset disabled={create.isPending} className="workflow-fieldset">
        <div className="form-grid">
          <label className="field-group"><span className="field-label">ОПС</span>
            <SelectField aria-label="ОПС" value={selectedBranch} required disabled={!branches.data?.items.length} onChange={event => { setBranchId(event.target.value); setEquipmentId(""); }}>
              {!branches.data?.items.length && <option value="">Нет назначенных ОПС</option>}
              {branches.data?.items.map(branch => <option key={branch.id} value={branch.id}>{branch.postal_code} · {branch.address}</option>)}
            </SelectField>
          </label>
          <label className="field-group"><span className="field-label">Оборудование</span>
            <SelectField aria-label="Оборудование" value={equipmentId} disabled={equipment.isPending} onChange={event => setEquipmentId(event.target.value)}>
              <option value="">Без привязки к оборудованию</option>
              {equipment.data?.items.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
            </SelectField>
          </label>
          <label className="field-group"><span className="field-label">Срочность</span>
            <SelectField aria-label="Срочность" value={priority} onChange={event => setPriority(event.target.value as RequestCreate["priority"])}>
              {Object.entries(PRIORITY_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </SelectField>
          </label>
        </div>
        {equipment.isError && <ErrorState error={equipment.error} onRetry={() => void equipment.refetch()} />}
        {duplicates.length > 0 && <div className="alert-box alert-warning">По этому оборудованию есть открытые обращения.
          {duplicates.slice(0, 3).map(item => <Link className="text-action" key={item.id} to={`/requests/${item.id}`}>{item.title} →</Link>)}
        </div>}
        <label className="field-group"><span className="field-label">Что случилось</span>
          <input className="field-input" value={title} maxLength={180} required onChange={event => setTitle(event.target.value)} placeholder="Например, не включается тепловая завеса" />
        </label>
        <label className="field-group"><span className="field-label">Описание</span>
          <textarea className="field-input" value={description} maxLength={2000} rows={4} required onChange={event => setDescription(event.target.value)} />
        </label>
        {priority === "emergency" && <label className="field-group"><span className="field-label">Почему заявка аварийная</span>
          <textarea className="field-input" value={urgencyReason} maxLength={2000} required rows={2} onChange={event => setUrgencyReason(event.target.value)} />
        </label>}
        <div className="button-row workflow-actions"><Link to="/requests" className="secondary-button">Отмена</Link>
          <button className="action-button" disabled={!selectedBranch || create.isPending}>{create.isPending ? "Отправляем…" : "Отправить заявку"}</button>
        </div>
      </fieldset>
      {create.isError && <ErrorState error={create.error} />}
    </form>
  </section>;
}
