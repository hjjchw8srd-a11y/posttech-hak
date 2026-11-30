import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";

import { createMutationAttempt, normalizeEtag } from "../../shared/api/client";
import { scopedQueryKey, type QueryScopeContext } from "../../shared/api/queries";
import type { components } from "../../shared/api/schema";
import { useApiClient } from "../../shared/lib/apiContext";
import { SelectField } from "../../shared/ui/SelectField";
import { ErrorState } from "../../shared/ui/StateViews";
import { createEquipment, updateEquipment, type EquipmentSchema, type EquipmentTypeSchema } from "./branchesApi";

type Energy = components["schemas"]["EnergyProfile-Input"];
type Overview = components["schemas"]["EquipmentMonthDTO"];

const ELECTRIC_TYPES = new Set([
  "electrical_appliance", "computer", "printer", "air_conditioner", "ventilation",
  "water_heater", "refrigerator", "terminal", "pump", "lighting", "electric_heater", "air_curtain",
]);

const FEATURE_LABELS: Record<string, string> = {
  installed_equipment_kw: "Оборудование",
  lighting_kw: "Освещение",
  electric_heater_power_kw: "Электрообогреватели",
  curtain_power_kw: "Тепловые завесы",
};

const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 4 });
const weekdays = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

export function EquipmentPower({ overview }: { overview: Overview }) {
  return (
    <>
      <p>Изменение расхода за {overview.month} · {number.format(Number(overview.equipment_kwh))} кВт·ч</p>
      <p className="meta-note">Мощность на конец месяца</p>
      <ul>
        {Object.entries(FEATURE_LABELS).map(([key, label]) => {
          const total = overview.power_kw[key];
          const delta = Number(overview.power_change_kw[key] ?? 0);
          return <li key={key}>{label} · {total == null ? "исходная мощность неизвестна" : number.format(Number(total)) + " кВт"}
            {delta !== 0 ? ` (${delta > 0 ? "+" : ""}${number.format(delta)} кВт)` : ""}</li>;
        })}
      </ul>
      {overview.led_share_needs_review ? <p>Уточните долю LED после изменения состава освещения.</p> : null}
    </>
  );
}

export function ElectricEquipmentForm({ branchId, scope, types, equipment, editing, onClose }: {
  branchId: string;
  scope: QueryScopeContext;
  types: readonly EquipmentTypeSchema[];
  equipment: readonly EquipmentSchema[];
  editing?: EquipmentSchema;
  onClose: () => void;
}) {
  const client = useApiClient();
  const cache = useQueryClient();
  const initial = editing?.energy_history?.at(-1)?.profile;
  const attempt = useRef(createMutationAttempt());
  const form = useRef<HTMLFormElement>(null);
  const [name, setName] = useState(editing?.name ?? "");
  const [type, setType] = useState(editing?.equipment_type_id ?? "");
  const [serial, setSerial] = useState(editing?.serial_number ?? "");
  const [replacement, setReplacement] = useState("");
  const [profile, setProfile] = useState<Energy>({
    effective_on: initial ? "" : editing?.installed_on ?? "",
    power_w: initial?.power_w ?? "",
    quantity: initial?.quantity ?? 1,
    load_percent: initial?.load_percent ?? "",
    schedule_mode: initial?.schedule_mode ?? "branch",
    weekdays: initial?.weekdays ?? [],
    hours_per_day: initial?.hours_per_day ?? null,
    included_in_baseline: initial?.included_in_baseline ?? false,
    retired_on: initial?.retired_on ?? null,
    model: initial?.model ?? null,
    inventory_number: initial?.inventory_number ?? null,
  });
  const [previewMonth, setPreviewMonth] = useState("");

  const save = useMutation({
    mutationFn: () => editing
      ? updateEquipment(client, editing.id, normalizeEtag(editing.version), {
        name: name.trim(), equipment_type_id: type, serial_number: serial.trim() || null, energy: profile,
      })
      : createEquipment(client, {
        branch_id: branchId, name: name.trim(), equipment_type_id: type,
        serial_number: serial.trim() || null, installed_on: profile.effective_on,
        energy: profile, replaces_equipment_id: replacement || null,
      }, attempt.current.key),
    onSuccess: async () => {
      await cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "branch-equipment", { branchId }) });
      onClose();
    },
  });
  const preview = useMutation({
    mutationFn: () => client.request<Overview>({
      method: "POST",
      path: `/branches/${branchId}/equipment-preview`,
      query: {
        month: previewMonth || profile.effective_on.slice(0, 7),
        equipment_type_id: type,
        replaces_equipment_id: replacement || undefined,
      },
      body: profile,
    }),
  });

  function update<K extends keyof Energy>(key: K, value: Energy[K]) {
    setProfile((previous) => ({ ...previous, [key]: value }));
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save.mutate();
  }

  const selectedTypes = types.filter((item) => ELECTRIC_TYPES.has(item.code) || item.id === editing?.equipment_type_id);
  return (
    <form ref={form} onSubmit={submit} onChange={() => { attempt.current.reset(); preview.reset(); }}>
      <div className="form-grid">
        <label className="field-label">Наименование
          <input className="field-input" required maxLength={250} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <div className="field-group">
          <label htmlFor="electric-equipment-type" className="field-label">Тип оборудования</label>
          <SelectField id="electric-equipment-type" className="field-select" required value={type}
            disabled={Boolean(initial)} onChange={(event) => setType(event.target.value)}>
            <option value="">Выберите тип</option>
            {selectedTypes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </SelectField>
        </div>
        <label className="field-label">{initial ? "Дата действия изменений" : "Дата начала эксплуатации"}
          <input className="field-input" type="date" required min={initial ? editing?.installed_on ?? undefined : undefined} value={profile.effective_on}
            onChange={(e) => update("effective_on", e.target.value)} />
        </label>
        <label className="field-label">Мощность одной единицы, Вт
          <input className="field-input" type="number" required min="0.001" max="1000000" step="0.001"
            value={profile.power_w} onChange={(e) => update("power_w", e.target.value)} />
        </label>
        <label className="field-label">Количество
          <input className="field-input" type="number" required min={1} max={serial.trim() ? 1 : 10000}
            value={profile.quantity} onChange={(e) => update("quantity", Number(e.target.value))} />
        </label>
        <label className="field-label">Средняя нагрузка, %
          <input className="field-input" type="number" required min="0" max="100" step="0.01" placeholder="100 для постоянной нагрузки"
            value={profile.load_percent} onChange={(e) => update("load_percent", e.target.value)} />
        </label>
        <div className="field-group">
          <label htmlFor="electric-equipment-schedule" className="field-label">График</label>
          <SelectField id="electric-equipment-schedule" className="field-select" value={profile.schedule_mode}
            onChange={(event) => setProfile((old) => ({
              ...old, schedule_mode: event.target.value as Energy["schedule_mode"], weekdays: [], hours_per_day: null,
            }))}>
            <option value="branch">По графику ОПС</option>
            <option value="continuous">Круглосуточно</option>
            <option value="custom">Свой график</option>
          </SelectField>
        </div>
        {profile.schedule_mode === "custom" ? <>
          <fieldset>
            <legend>Дни работы</legend>
            {weekdays.map((label, index) => <label key={label} className="field-checkbox-row">
              <input type="checkbox" checked={profile.weekdays?.includes(index + 1) ?? false}
                onChange={(e) => {
                  const days = profile.weekdays ?? [];
                  update("weekdays", e.target.checked ? [...days, index + 1] : days.filter((day) => day !== index + 1));
                }} /> {label}
            </label>)}
          </fieldset>
          <label className="field-label">Часов работы в день
            <input className="field-input" type="number" required min="0.01" max="24" step="0.01"
              value={profile.hours_per_day ?? ""} onChange={(e) => update("hours_per_day", e.target.value || null)} />
          </label>
        </> : null}
        <div className="field-group">
          <label htmlFor="electric-equipment-baseline" className="field-label">Исходная мощность</label>
          <SelectField id="electric-equipment-baseline" className="field-select"
            disabled={Boolean(initial) || Boolean(replacement)} value={profile.included_in_baseline ? "included" : "new"}
            onChange={(event) => update("included_in_baseline", event.target.value === "included")}>
            <option value="new">Новая установка</option>
            <option value="included">Уже учтено в исходной мощности</option>
          </SelectField>
        </div>
        {!editing ? <div className="field-group">
          <label htmlFor="electric-equipment-replacement" className="field-label">Заменяет прибор</label>
          <SelectField id="electric-equipment-replacement" className="field-select" value={replacement}
            onChange={(event) => {
              setReplacement(event.target.value);
              if (event.target.value) update("included_in_baseline", false);
            }}>
            <option value="">Без замены</option>
            {equipment.filter((item) => item.energy_history?.length).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </SelectField>
        </div> : null}
        <label className="field-label">Дата вывода из эксплуатации
          <input className="field-input" type="date" min={profile.effective_on}
            value={profile.retired_on ?? ""} onChange={(e) => update("retired_on", e.target.value || null)} />
        </label>
        <label className="field-label">Модель
          <input className="field-input" maxLength={250} value={profile.model ?? ""} onChange={(e) => update("model", e.target.value || null)} />
        </label>
        <label className="field-label">Серийный номер
          <input className="field-input" maxLength={250} value={serial} onChange={(e) => setSerial(e.target.value)} />
        </label>
        <label className="field-label">Инвентарный номер
          <input className="field-input" maxLength={250} value={profile.inventory_number ?? ""}
            onChange={(e) => update("inventory_number", e.target.value || null)} />
        </label>
        {!editing ? <label className="field-label">Месяц предварительного расчёта
          <input className="field-input" type="month" value={previewMonth || profile.effective_on.slice(0, 7)} onChange={(e) => setPreviewMonth(e.target.value)} />
        </label> : null}
      </div>
      <div className="button-row">
        <button className="action-button" disabled={save.isPending}>Сохранить оборудование</button>
        {!editing ? <button className="secondary-button" type="button" disabled={preview.isPending}
          onClick={() => { if (form.current?.reportValidity()) preview.mutate(); }}>Предварительный расчёт</button> : null}
        <button className="secondary-button" type="button" onClick={onClose}>Отмена</button>
      </div>
      {preview.data ? <EquipmentPower overview={preview.data} /> : null}
      {preview.isError ? <ErrorState error={preview.error} /> : null}
      {save.isError ? <ErrorState error={save.error} /> : null}
    </form>
  );
}
