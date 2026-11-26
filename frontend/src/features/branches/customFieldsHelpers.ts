import type { CustomFieldSchema, CustomValueSchema } from "./branchesApi";

export type CustomFieldDraftValue = string | boolean | null;
export type CustomFieldDraftMap = Record<string, CustomFieldDraftValue>;

export function buildCustomFieldDraftMap(
  definitions: readonly CustomFieldSchema[],
  initialValues: readonly CustomValueSchema[] = [],
): CustomFieldDraftMap {
  const byId = new Map(initialValues.map((item) => [item.definition_id, item.value]));
  const result: CustomFieldDraftMap = {};
  for (const def of definitions) {
    result[def.id] = byId.get(def.id) ?? null;
  }
  return result;
}

export function validateCustomFieldValue(
  def: CustomFieldSchema,
  rawValue: CustomFieldDraftValue,
): string | null {
  const isEmpty =
    rawValue === null ||
    rawValue === undefined ||
    (typeof rawValue === "string" && rawValue.trim() === "");

  if (def.required && isEmpty) {
    return "Обязательное поле.";
  }
  if (isEmpty) {
    return null;
  }
  if (def.value_type === "number") {
    const normalized = String(rawValue).trim().replace(",", ".");
    if (!Number.isFinite(Number(normalized))) {
      return "Введите корректное число.";
    }
  }
  if (def.value_type === "date") {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(String(rawValue).trim())) {
      return "Укажите дату в формате ГГГГ-ММ-ДД.";
    }
  }
  if (def.value_type === "boolean" && typeof rawValue !== "boolean") {
    return "Выберите «Да» или «Нет».";
  }
  return null;
}

export function validateAndCollectCustomValues(
  definitions: readonly CustomFieldSchema[],
  draft: CustomFieldDraftMap,
): { errors: Record<string, string>; values: CustomValueSchema[] } {
  const errors: Record<string, string> = {};
  const values: CustomValueSchema[] = [];

  for (const def of definitions) {
    const raw = draft[def.id] ?? null;
    const validationMessage = validateCustomFieldValue(def, raw);
    if (validationMessage) {
      errors[def.id] = validationMessage;
      continue;
    }
    let normalized: CustomFieldDraftValue = raw;
    if (def.value_type === "number" && typeof raw === "string") {
      normalized = raw.trim() === "" ? null : raw.trim().replace(",", ".");
    } else if (
      (def.value_type === "text" || def.value_type === "date") &&
      typeof raw === "string"
    ) {
      normalized = raw.trim() === "" ? null : raw.trim();
    }
    if (normalized !== null) {
      values.push({ definition_id: def.id, value: normalized });
    }
  }

  return { errors, values };
}

export function formatCustomFieldReadValue(
  def: CustomFieldSchema,
  rawValue: CustomFieldDraftValue,
): string {
  if (rawValue === null || rawValue === undefined || rawValue === "") {
    return "Не указано";
  }
  if (def.value_type === "boolean") {
    return rawValue === true ? "Да" : "Нет";
  }
  return String(rawValue);
}
