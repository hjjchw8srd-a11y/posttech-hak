import { useState } from "react";
import { WorkflowStatus } from "./WorkflowStatus";
import { formatWorkDate, type RequestCommand, type ServiceRequest } from "./workflowApi";

const money = new Intl.NumberFormat("ru-RU", { style: "currency", currency: "RUB" });
const labels = { none: "Стоимость не предложена", proposed: "На согласовании", approved: "Стоимость согласована", rejected: "Предложение отклонено" };

export function ServiceCostPanel({ item, owner, executor, busy, onCommand }: {
  item: ServiceRequest; owner: boolean; executor: boolean; busy: boolean; onCommand: (command: RequestCommand) => void;
}) {
  const data = item.data;
  const [amount, setAmount] = useState(data.quote_amount_rub ?? "");
  const [note, setNote] = useState("");
  const [document, setDocument] = useState("");
  const [paidOn, setPaidOn] = useState(() => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10));
  const status = data.quote_status ?? "none";
  const [expanded, setExpanded] = useState(owner && (status === "proposed" || status === "approved" && data.work_status === "completed"));
  const formatted = data.quote_amount_rub != null ? money.format(Number(data.quote_amount_rub)) : null;
  const normalizedAmount = amount.trim().replace(",", ".");
  const validAmount = /^(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,2})?$/.test(normalizedAmount);
  return <details className="details-block service-cost-panel" open={expanded} onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary className="details-summary">Стоимость услуги{formatted ? ` · ${formatted}` : ""}</summary>
    <div className="service-cost-content">
      <WorkflowStatus status={data.expense ? "completed" : status === "proposed" ? "review" : status === "approved" ? "accepted" : status}>{data.expense ? "Учтено в расходах" : labels[status]}</WorkflowStatus>
      {data.quote_note && <p className="workflow-description">{data.quote_note}</p>}
      {data.quote_decision_note && <p className="meta-note">Комментарий руководителя — {data.quote_decision_note}</p>}
      {data.expense ? <div className="workflow-result">
        <strong>{money.format(Number(data.expense.amount_rub))}</strong>
        <p>Квитанция № {data.expense.document_number} от {new Intl.DateTimeFormat("ru-RU").format(new Date(data.expense.paid_on+"T12:00:00"))}</p>
        <p className="meta-note">Расход учтён в категории «Услуги по работам» за {data.expense.paid_on.slice(0, 7)}.</p>
      </div> : <>
        {executor && <fieldset className="workflow-fieldset" disabled={busy}>
          <div className="form-grid">
            <label className="field-group"><span className="field-label">Предлагаемая стоимость, ₽</span><input className="field-input" inputMode="decimal" value={amount} maxLength={12} onChange={event => setAmount(event.target.value)} placeholder="Например, 1500,00" /></label>
            <label className="field-group"><span className="field-label">Что входит в стоимость</span><textarea className="field-input" rows={2} maxLength={1800} value={note} onChange={event => setNote(event.target.value)} /></label>
          </div>
          <button className="action-button" disabled={!validAmount} onClick={() => onCommand({ action: "propose_cost", amount_rub: normalizedAmount, note })}>{status === "none" ? "Предложить стоимость" : "Отправить новое предложение"}</button>
          {status === "approved" && <p className="meta-note">Новое предложение потребуется согласовать повторно.</p>}
        </fieldset>}
        {owner && status === "proposed" && <fieldset className="workflow-fieldset" disabled={busy}>
          <label className="field-group"><span className="field-label">Комментарий к решению</span><textarea className="field-input" rows={2} maxLength={1800} value={note} onChange={event => setNote(event.target.value)} /></label>
          <div className="button-row"><button className="secondary-button" disabled={!note.trim()} onClick={() => onCommand({ action: "reject_cost", note })}>Отклонить стоимость</button>
            <button className="action-button" onClick={() => onCommand({ action: "approve_cost", note })}>Согласовать {formatted}</button></div>
        </fieldset>}
        {owner && status === "approved" && data.work_status === "completed" && <fieldset className="workflow-fieldset" disabled={busy}>
          <h3 className="card-title">Учёт оплаченной квитанции</h3>
          <div className="form-grid"><label className="field-group"><span className="field-label">Номер квитанции за услугу</span><input className="field-input" value={document} maxLength={100} onChange={event => setDocument(event.target.value)} /></label>
            <label className="field-group"><span className="field-label">Дата оплаты услуги</span><input className="field-input" type="date" value={paidOn} onChange={event => setPaidOn(event.target.value)} /></label></div>
          <p className="meta-note">В расходы войдёт согласованная сумма {formatted} за месяц оплаты.</p>
          <button className="action-button" disabled={!document.trim() || !paidOn} onClick={() => onCommand({ action: "record_payment", document_number: document.trim(), paid_on: paidOn })}>Учесть квитанцию в расходах</button>
        </fieldset>}
        {status === "approved" && data.work_status !== "completed" && <p className="meta-note">Квитанцию можно учесть после приёмки выполненной работы.</p>}
      </>}
      {data.quote_approved_at && <p className="meta-note">Согласовано {formatWorkDate(data.quote_approved_at)}</p>}
    </div>
  </details>;
}
