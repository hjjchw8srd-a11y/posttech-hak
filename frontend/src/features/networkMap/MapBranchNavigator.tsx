import { ArrowLeft, ArrowRight, X } from "lucide-react";
import { STATUS_COLORS, STATUS_LABELS, type MapNode } from "./mapGeometry";

interface Props {
  branches: MapNode[];
  activeId: string | null;
  loading: boolean;
  failed: boolean;
  onRetry: () => void;
  onChange: (node: MapNode | null) => void;
  onOpen: (node: MapNode) => void;
}

export function MapBranchNavigator({ branches, activeId, loading, failed, onRetry, onChange, onOpen }: Props) {
  const index = branches.findIndex(node => node.id === activeId);
  const active = branches[index];
  const controlsDisabled = loading || failed || branches.length === 0 || (branches.length === 1 && index >= 0);
  const step = (direction: number) => {
    const next = index < 0 ? (direction > 0 ? 0 : branches.length - 1) : (index + direction + branches.length) % branches.length;
    if (branches[next]) onChange(branches[next]);
  };
  return <section className="map-branch-navigator" aria-label="Переключение отделений" aria-busy={loading}>
    {active ? <article className="map-preview" aria-label="Отделение на карте">
      <div className="map-preview-heading"><strong>ОПС № {active.name}</strong><button type="button" aria-label="Закрыть просмотр отделения" onClick={() => onChange(null)}><X size={16} aria-hidden="true" /></button></div>
      <span className="map-preview-status"><i style={{ background: STATUS_COLORS[active.status] }} />{STATUS_LABELS[active.status]}</span>
      <p>{active.settlement_name} · {active.address}</p>
      {active.assessment_note ? <small>{active.assessment_note}</small> : null}
      {active.problems.length ? <p className="map-preview-reasons">{active.problems.join(" · ")}</p> : null}
      {!active.coordinate ? <small>Координат нет — доступна карточка отделения.</small> : active.coordinate.precision === "city_centroid" ? <small>Показан центр населённого пункта.</small> : null}
      <button type="button" className="map-preview-open" onClick={() => onOpen(active)}>Открыть отделение</button>
    </article> : null}
    {failed ? <div className="map-navigation-message" role="alert">Не удалось загрузить отделения. <button type="button" onClick={onRetry}>Повторить</button></div> : null}
    <div className="map-navigation-controls">
      <button type="button" aria-label="Предыдущее отделение" disabled={controlsDisabled} onClick={() => step(-1)}><ArrowLeft size={19} aria-hidden="true" /></button>
      <div role="status" aria-live="polite"><strong>{loading ? "Загружаем…" : active ? `${index + 1} из ${branches.length}` : `Отделения: ${branches.length}`}</strong><small>{active ? active.name : "Переключайте стрелками"}</small></div>
      <button type="button" aria-label="Следующее отделение" disabled={controlsDisabled} onClick={() => step(1)}><ArrowRight size={19} aria-hidden="true" /></button>
    </div>
  </section>;
}
