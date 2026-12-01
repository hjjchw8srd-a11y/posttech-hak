import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type ChangeEvent } from "react";
import { Link, useParams } from "react-router";
import { invalidateAnalyticsQueries, scopedQueryKey } from "../../shared/api/queries";
import { ApiClientError } from "../../shared/api/client";
import { useApiClient } from "../../shared/lib/apiContext";
import { SelectField } from "../../shared/ui/SelectField";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { ServiceCostPanel } from "./ServiceCostPanel";
import { WorkflowStatus } from "./WorkflowStatus";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import { useAuth } from "../auth/authContext";
import { fetchBranchDetail, fetchBranchEquipment, fetchCustomFieldDefinitions } from "../branches/branchesApi";
import { DynamicCustomFieldInputs } from "../branches/DynamicCustomFieldsSection";
import { validateAndCollectCustomValues, type CustomFieldDraftMap } from "../branches/customFieldsHelpers";
import { fetchMaintenanceTypes } from "../maintenance/maintenanceApi";
import { formatWorkDate, PRIORITY_LABELS, REQUEST_LABELS, requestAction, requestDetail, requestList, requestPhoto, WORK_LABELS,
  type RequestAssignee, type RequestCommand, type ServiceRequest } from "./workflowApi";
import "./workflow.css";

export function RequestDetailPage({ work = false }: { work?: boolean }) {
  const { id = "" } = useParams();
  const { user } = useAuth();
  const client = useApiClient();
  const scope = { userId: user?.id ?? "", scopeRevision: user?.version ?? 0 };
  const detail = useQuery({ queryKey: scopedQueryKey(scope, "service-requests", { id }),
    queryFn: ({ signal }) => requestDetail(client, id, signal) });
  return <section className="workflow-page">
    <Link to={work ? user?.role_code === "network_owner" ? "/maintenance?view=list" : "/work-orders" : "/requests"} className="text-action">← {work ? "К работам" : "К заявкам"}</Link>
    {detail.isPending && <LoadingState title="Загружаем карточку" />}
    {detail.isError && <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />}
    {detail.data && <RequestCard key={id} item={detail.data} work={work} onReload={() => void detail.refetch()} />}
  </section>;
}

function RequestCard({ item, work, onReload }: { item: ServiceRequest; work: boolean; onReload: () => void }) {
  const { user } = useAuth();
  const client = useApiClient();
  const cache = useQueryClient();
  const scope = { userId: user?.id ?? "", scopeRevision: user?.version ?? 0 };
  const owner = user?.role_code === "network_owner";
  const executor = user?.role_code === "engineer" && item.data.assigned_user_id === user.id;
  const pending = ["submitted", "clarification"].includes(item.data.status);
  const data = item.data;
  const [note, setNote] = useState("");
  const [description, setDescription] = useState(data.description);
  const [customDraft, setCustomDraft] = useState<CustomFieldDraftMap>({});
  const [customErrors, setCustomErrors] = useState<Record<string, string>>({});
  const [assignee, setAssignee] = useState("");
  const [maintenanceType, setMaintenanceType] = useState("");
  const [due, setDue] = useState("");
  const [result, setResult] = useState(data.result ?? "");
  const [materials, setMaterials] = useState(data.materials ?? "");
  const [measurements, setMeasurements] = useState(data.measurements ?? "");
  const [minutes, setMinutes] = useState(data.minutes_spent?.toString() ?? "");
  const [commissioned, setCommissioned] = useState(data.commissioned_on ?? "");
  const [actualCost, setActualCost] = useState(data.actual_cost_rub?.toString() ?? "");
  const [resumeAt, setResumeAt] = useState("");
  const [stage, setStage] = useState<"before" | "after">("before");
  const [feedback, setFeedback] = useState("");
  const [photoError, setPhotoError] = useState<string | null>(null);
  const attempt = useRef({ body: "", key: "" });
  const photoAttempt = useRef({ body: "", key: "" });
  const branch = useQuery({ queryKey: scopedQueryKey(scope, "request-branch", item.branch_id),
    queryFn: ({ signal }) => fetchBranchDetail(client, item.branch_id, signal) });
  const equipment = useQuery({ queryKey: scopedQueryKey(scope, "request-equipment", item.branch_id),
    queryFn: ({ signal }) => fetchBranchEquipment(client, item.branch_id, signal), enabled: Boolean(item.equipment_id) });
  const equipmentHistory = useQuery({ queryKey: scopedQueryKey(scope, "equipment-work-history", item.equipment_id),
    queryFn: ({ signal }) => requestList(client, { equipment_id: item.equipment_id ?? undefined, limit: 20 }, signal), enabled: Boolean(item.equipment_id) });
  const types = useQuery({ queryKey: scopedQueryKey(scope, "maintenance-types", { all: true }),
    queryFn: ({ signal }) => fetchMaintenanceTypes(client, signal), enabled: owner && pending });
  const taskFields = useQuery({ queryKey: scopedQueryKey(scope, "custom-fields", { entity_type: "task" }),
    queryFn: ({ signal }) => fetchCustomFieldDefinitions(client, "task", signal), enabled: owner && pending });
  const activeFields = taskFields.data?.items.filter(field => field.active && !field.archived_at) ?? [];
  const assignees = useQuery({ queryKey: scopedQueryKey(scope, "request-assignees"),
    queryFn: ({ signal }) => client.request<RequestAssignee[]>({ method: "GET", path: "/service-requests/assignees", signal }), enabled: owner && pending });
  function updated(value: ServiceRequest) {
    cache.setQueryData(scopedQueryKey(scope, "service-requests", { id: item.id }), value);
    void cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "service-requests").slice(0, 3) });
    void cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "workflow-notifications").slice(0, 3) });
    void cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "engineer-summary").slice(0, 3) });
    void cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "resource-types").slice(0, 3) });
    void cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "tasks").slice(0, 3) });
    void invalidateAnalyticsQueries(cache, scope);
    if (value.data.engineering_plan_id) {
      void cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "engineering-plans").slice(0, 3) });
      void cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "engineering-verified").slice(0, 3) });
    }
    setNote("");
    setFeedback("Изменения сохранены");
  }
  const action = useMutation({ mutationFn: (body: RequestCommand) => {
    const signature = JSON.stringify([item.version, body]);
    if (attempt.current.body !== signature) attempt.current = { body: signature, key: crypto.randomUUID() };
    return requestAction(client, item, body, attempt.current.key);
  }, onSuccess: updated });
  const upload = useMutation({ mutationFn: (file: File) => {
    const signature = JSON.stringify([item.version, file.name, file.size, file.lastModified, stage]);
    if (photoAttempt.current.body !== signature) photoAttempt.current = { body: signature, key: crypto.randomUUID() };
    return requestPhoto(client, item, file, stage, photoAttempt.current.key);
  }, onSuccess: updated });
  const busy = action.isPending || upload.isPending;
  const editableWork = executor && ["in_progress", "waiting"].includes(data.work_status ?? "");
  const status = data.work_status === "completed" ? "Завершена" : work && data.work_status ? WORK_LABELS[data.work_status] : REQUEST_LABELS[data.status];
  const selectedEquipment = equipment.data?.items.find(value => value.id === item.equipment_id);
  function perform(command: RequestCommand) { setFeedback(""); action.mutate(command); }
  function saveWork(kind: "save" | "submit") {
    perform({ action: kind, result, materials, measurements, minutes_spent: minutes === "" ? null : Number(minutes),
      ...(data.engineering_plan_id ? { commissioned_on: commissioned || null, actual_cost_rub: actualCost || null } : {}) });
  }
  function selectFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    setPhotoError(null);
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) { setPhotoError("Выберите фотографию до 5 МБ."); return; }
    upload.mutate(file);
  }
  const canPhoto = data.status !== "rejected" && !["review", "completed"].includes(data.work_status ?? "")
    && (owner || executor || (item.author_id === user?.id && !data.task_id));
  return <>
    <header className="feature-header"><div><h1 className="page-title">{item.title}</h1>
      <p className="page-subtitle">ОПС {branch.data?.branch.postal_code ?? "…"} · {formatWorkDate(work ? data.due_at : item.created_at)}</p>
    </div><WorkflowStatus status={work ? data.work_status ?? data.status : data.work_status === "completed" ? "completed" : data.status}>{status}</WorkflowStatus></header>
    {feedback && <p className="alert-box alert-success action-feedback" role="status">{feedback}</p>}
    {action.isError && <ErrorState error={action.error} onRetry={action.error instanceof ApiClientError && action.error.kind === "precondition" ? onReload : undefined} />}
    <article className="surface-card workflow-card" aria-busy={busy}>
      <div className="badge-row"><StatusBadge tone={data.priority === "emergency" ? "danger" : data.priority === "urgent" ? "warning" : "neutral"}>{PRIORITY_LABELS[data.priority]}</StatusBadge>
        {data.task_id && data.origin !== "direct" && <Link to={work ? `/requests/${item.id}` : owner ? `/maintenance/work/${item.id}` : `/work-orders/${item.id}`} className="text-action">{work ? "Исходная заявка →" : "Связанная работа →"}</Link>}
      </div>
      <p className="workflow-description">{data.description}</p>
      {data.engineering_plan_id && <Link className="text-action" to={`/engineering/${item.branch_id}?tab=plans`}>План улучшений ОПС</Link>}
      {data.urgency_reason && <p className="meta-note">Причина срочности — {data.urgency_reason}</p>}
      {item.equipment_id && <p className="meta-note">Оборудование — {selectedEquipment?.name ?? "Загружаем…"}</p>}
      {data.assigned_user_name && <p className="meta-note">Исполнитель — {data.assigned_user_name}</p>}
      {data.work_status && <ol className={`workflow-progress workflow-progress-${data.work_status}`} aria-label="Этапы работы">
        {(["assigned", "in_progress", "review", "completed"] as const).map(step => <li key={step} aria-current={data.work_status === step ? "step" : undefined}>{WORK_LABELS[step]}</li>)}
      </ol>}
      {!work && owner && pending && <fieldset disabled={busy} className="workflow-fieldset">
        <h2 className="card-title">Рассмотрение заявки</h2>
        <form onSubmit={event => { event.preventDefault(); const custom = validateAndCollectCustomValues(activeFields, customDraft); setCustomErrors(custom.errors); if (Object.keys(custom.errors).length) return; perform({ action: "accept", custom_values: custom.values, assigned_user_id: assignee, maintenance_type_id: maintenanceType, due_at: new Date(due).toISOString() }); }}>
          <div className="form-grid">
            <label className="field-group"><span className="field-label">Инженер</span><SelectField aria-label="Инженер" required value={assignee} onChange={event => setAssignee(event.target.value)}>
              <option value="">Выберите исполнителя</option>{assignees.data?.filter(value => value.branch_ids.includes(item.branch_id)).map(value => <option key={value.id} value={value.id}>{value.display_name}</option>)}
            </SelectField></label>
            <label className="field-group"><span className="field-label">Вид работы</span><SelectField aria-label="Вид работы" required value={maintenanceType} onChange={event => setMaintenanceType(event.target.value)}>
              <option value="">Выберите вид</option>{types.data?.items.filter(value => value.active).map(value => <option key={value.id} value={value.id}>{value.name}</option>)}
            </SelectField></label>
            <label className="field-group"><span className="field-label">Срок выполнения</span><input className="field-input" type="datetime-local" required value={due} onChange={event => setDue(event.target.value)} /></label>
          </div>
          <DynamicCustomFieldInputs definitions={activeFields} draft={customDraft} fieldErrors={customErrors}
            onChange={(id, value) => setCustomDraft(previous => ({ ...previous, [id]: value }))} />
          {taskFields.isError && <ErrorState error={taskFields.error} onRetry={() => void taskFields.refetch()} />}
          <button className="action-button" disabled={busy || !assignee || !maintenanceType || !due || taskFields.isPending || taskFields.isError}>Принять и назначить работу</button>
        </form>
        {assignees.isError && <ErrorState error={assignees.error} onRetry={() => void assignees.refetch()} />}
        {types.isError && <ErrorState error={types.error} onRetry={() => void types.refetch()} />}
        <label className="field-group"><span className="field-label">Комментарий для уточнения или отказа</span><textarea className="field-input" maxLength={1800} rows={2} value={note} onChange={event => setNote(event.target.value)} /></label>
        <div className="button-row"><button className="secondary-button" disabled={!note.trim() || busy} onClick={() => perform({ action: "clarify", note })}>Запросить уточнение</button>
          <button className="danger-button" disabled={!note.trim() || busy} onClick={() => perform({ action: "reject", note })}>Отклонить заявку</button></div>
      </fieldset>}
      {!work && data.status === "clarification" && item.author_id === user?.id && <fieldset disabled={busy} className="workflow-fieldset">
        <label className="field-group"><span className="field-label">Дополните описание заявки</span><textarea className="field-input" maxLength={2000} rows={4} value={description} onChange={event => setDescription(event.target.value)} /></label>
        <button className="action-button" disabled={!description.trim()} onClick={() => perform({ action: "resubmit", description })}>Отправить повторно</button>
      </fieldset>}
      {work && executor && data.work_status === "assigned" && <button className="action-button" disabled={busy} onClick={() => perform({ action: "start" })}>Начать работу</button>}
      {work && data.work_status === "waiting" && <div className="alert-box alert-warning"><p>{data.wait_reason}</p><p>Ожидаемое продолжение — {formatWorkDate(data.resume_at)}</p>
        {executor && <button className="action-button" disabled={busy} onClick={() => perform({ action: "resume" })}>Возобновить работу</button>}</div>}
      {work && editableWork && <fieldset className="workflow-fieldset" disabled={busy}>
        <label className="field-group"><span className="field-label">Что выполнено</span><textarea className="field-input" rows={4} maxLength={2000} value={result} onChange={event => setResult(event.target.value)} /></label>
        {data.engineering_plan_id && <div className="form-grid">
          <label className="field-group"><span className="field-label">Фактическая дата выполнения</span>
            <input className="field-input" type="date" value={commissioned} onChange={event => setCommissioned(event.target.value)} /></label>
          <label className="field-group"><span className="field-label">Фактические расходы, ₽</span>
            <input className="field-input" type="number" step="0.01" min={0} value={actualCost} onChange={event => setActualCost(event.target.value)} /></label>
        </div>}
        <details className="details-block"><summary className="details-summary">Замеры, материалы и время</summary>
          <div className="form-grid"><label className="field-group"><span className="field-label">Материалы</span><textarea className="field-input" rows={2} maxLength={2000} value={materials} onChange={event => setMaterials(event.target.value)} /></label>
            <label className="field-group"><span className="field-label">Замеры и наблюдения</span><textarea className="field-input" rows={2} maxLength={2000} value={measurements} onChange={event => setMeasurements(event.target.value)} /></label>
            <label className="field-group"><span className="field-label">Затрачено минут</span><input className="field-input" type="number" min={0} max={100000} step={1} value={minutes} onChange={event => setMinutes(event.target.value)} /></label></div>
        </details>
        <div className="button-row workflow-actions"><button className="secondary-button" onClick={() => saveWork("save")}>Сохранить результат</button>
          {data.work_status === "in_progress" && <button className="action-button"
            disabled={!result.trim() || Boolean(data.engineering_plan_id && (!commissioned || actualCost === "" || Number(actualCost) < 0))}
            onClick={() => saveWork("submit")}>Отправить на проверку</button>}</div>
        {data.work_status === "in_progress" && <details className="details-block"><summary className="details-summary">Работу приходится отложить</summary>
          <label className="field-group"><span className="field-label">Причина ожидания</span><textarea className="field-input" maxLength={1800} rows={2} value={note} onChange={event => setNote(event.target.value)} /></label>
          <label className="field-group"><span className="field-label">Ожидаемая дата продолжения</span><input className="field-input" type="datetime-local" value={resumeAt} onChange={event => setResumeAt(event.target.value)} /></label>
          <button className="secondary-button" disabled={!note.trim() || !resumeAt} onClick={() => perform({ action: "wait", note, resume_at: new Date(resumeAt).toISOString(), result, materials, measurements, minutes_spent: minutes === "" ? null : Number(minutes) })}>Указать ожидание</button>
        </details>}
      </fieldset>}
      {data.result && !editableWork && <section className="workflow-result"><h2 className="card-title">Результат работы</h2><p>{data.result}</p>
        {data.materials && <p>Материалы — {data.materials}</p>}{data.measurements && <p>Замеры — {data.measurements}</p>}
        {data.minutes_spent != null && <p>Затрачено {data.minutes_spent} мин.</p>}
        {data.commissioned_on && <p>Дата выполнения {data.commissioned_on}</p>}
        {data.actual_cost_rub != null && <p>Фактические расходы {Number(data.actual_cost_rub).toLocaleString("ru-RU")} ₽</p>}
      </section>}
      {work && owner && data.work_status === "review" && <fieldset className="workflow-fieldset" disabled={busy}>
        <label className="field-group"><span className="field-label">Замечание при возврате на доработку</span><textarea className="field-input" rows={2} maxLength={1800} value={note} onChange={event => setNote(event.target.value)} /></label>
        <div className="button-row"><button className="secondary-button" disabled={!note.trim()} onClick={() => perform({ action: "return", note })}>Вернуть на доработку</button>
          <button className="action-button" onClick={() => perform({ action: "finish" })}>Принять результат</button></div>
      </fieldset>}
      {work && data.task_id && <ServiceCostPanel item={item} owner={owner} executor={executor} busy={busy} onCommand={perform} />}
      <details className="details-block"><summary className="details-summary">Фото до и после · {data.photos?.length ?? 0}</summary>
        <div className="workflow-photos">{data.photos?.map(photo => <figure key={photo.id}><a href={`/api/v1/service-requests/${item.id}/photos/${photo.id}`} target="_blank" rel="noreferrer">
          <img src={`/api/v1/service-requests/${item.id}/photos/${photo.id}`} alt={photo.stage === "before" ? "До выполнения работы" : "После выполнения работы"} loading="lazy" /></a>
          <figcaption>{photo.stage === "before" ? "До работы" : "После работы"}</figcaption></figure>)}</div>
        {canPhoto && <div className="form-grid"><label className="field-group"><span className="field-label">Этап фотографии</span><SelectField aria-label="Этап фотографии" value={stage} onChange={event => setStage(event.target.value as typeof stage)}>
          <option value="before">До работы</option><option value="after">После работы</option></SelectField></label>
          <label className="field-group"><span className="field-label">Фото JPEG или PNG до 5 МБ · максимум 8</span><input className="field-input receipt-file-input" type="file" accept=".jpg,.jpeg,.png" disabled={busy || (data.photos?.length ?? 0) >= 8} onChange={selectFile} /></label></div>}
        {photoError && <p role="alert">{photoError}</p>}{upload.isPending && <p role="status">Загружаем фотографию…</p>}
        {upload.isError && <ErrorState error={upload.error} onRetry={onReload} />}
      </details>
      <details className="details-block"><summary className="details-summary">{data.origin === "direct" ? "История работы" : "История заявки и работы"}</summary>
        <ol className="workflow-history">{data.events?.map(event => <li key={event.id}><time dateTime={event.at}>{formatWorkDate(event.at)}</time> · {event.actor_name}<p>{event.text}</p></li>)}</ol>
      </details>
      {item.equipment_id && <details className="details-block"><summary className="details-summary">История оборудования</summary>
        {equipmentHistory.isPending && <p role="status">Загружаем историю…</p>}
        {equipmentHistory.isError && <ErrorState error={equipmentHistory.error} onRetry={() => void equipmentHistory.refetch()} />}
        {equipmentHistory.data?.items.filter(value => value.id !== item.id).map(value => <p key={value.id}><Link className="text-action" to={`${value.data.task_id ? "/work-orders" : "/requests"}/${value.id}`}>{value.title}</Link> · {value.data.work_status ? WORK_LABELS[value.data.work_status] : REQUEST_LABELS[value.data.status]}</p>)}
        {equipmentHistory.data?.items.every(value => value.id === item.id) && <p className="meta-note">Предыдущих обращений по этому оборудованию нет.</p>}
      </details>}
      {item.equipment_id && <Link className="text-action" to={`/branches/${item.branch_id}?tab=equipment`}>Оборудование отделения →</Link>}
    </article>
  </>;
}
