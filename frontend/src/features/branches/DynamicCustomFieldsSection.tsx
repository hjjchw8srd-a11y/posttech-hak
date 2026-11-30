import { SelectField } from "../../shared/ui/SelectField";
import { useCallback, useEffect, useId, useMemo, useState, type FormEvent } from "react";

import { ApiClientError } from "../../shared/api/client";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import type { CustomFieldSchema, CustomValueSchema } from "./branchesApi";
import {
  buildCustomFieldDraftMap,
  formatCustomFieldReadValue,
  validateAndCollectCustomValues,
  type CustomFieldDraftMap,
  type CustomFieldDraftValue,
} from "./customFieldsHelpers";

interface DynamicCustomFieldInputsProps {
  definitions: readonly CustomFieldSchema[];
  draft: CustomFieldDraftMap;
  fieldErrors: Readonly<Record<string, string>>;
  idPrefix?: string;
  onChange: (definitionId: string, nextValue: CustomFieldDraftValue) => void;
}

export function DynamicCustomFieldInputs({
  definitions,
  draft,
  fieldErrors,
  idPrefix = "cf",
  onChange,
}: DynamicCustomFieldInputsProps) {
  if (definitions.length === 0) {
    return null;
  }

  return (
    <div className="form-grid">
      {definitions.map((def) => {
        const inputId = `${idPrefix}-${def.id}`;
        const currentValue = draft[def.id] ?? null;
        const errorText = fieldErrors[def.id];
        return (
          <div key={def.id} className="field-group">
            <label htmlFor={inputId} className="field-label">
              {def.label}
              {def.required ? " *" : ""}
            </label>
            {def.value_type === "boolean" ? (
              <SelectField
                id={inputId}
                className="field-select"
                value={
                  currentValue === true
                    ? "true"
                    : currentValue === false
                      ? "false"
                      : ""
                }
                onChange={(event) => {
                  const val = event.target.value;
                  onChange(def.id, val === "true" ? true : val === "false" ? false : null);
                }}
              >
                <option value="">Не выбрано</option>
                <option value="true">Да</option>
                <option value="false">Нет</option>
              </SelectField>
            ) : (
              <input
                id={inputId}
                className="field-input"
                type={def.value_type === "date" ? "date" : "text"}
                inputMode={def.value_type === "number" ? "decimal" : undefined}
                value={typeof currentValue === "string" ? currentValue : ""}
                onChange={(event) => {
                  onChange(def.id, event.target.value);
                }}
              />
            )}
            {errorText ? (
              <span className="field-error" role="alert">
                {errorText}
              </span>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

interface DynamicCustomFieldsSectionProps {
  title: string;
  definitions: readonly CustomFieldSchema[];
  initialValues: readonly CustomValueSchema[];
  canEdit: boolean;
  isSaving: boolean;
  onSave: (values: CustomValueSchema[]) => Promise<void>;
  onReload: () => Promise<void>;
}

export function DynamicCustomFieldsSection({
  title,
  definitions,
  initialValues,
  canEdit,
  isSaving,
  onSave,
  onReload,
}: DynamicCustomFieldsSectionProps) {
  const headingId = useId();
  const activeDefinitions = useMemo(
    () => definitions.filter((item) => item.active && item.archived_at === null),
    [definitions],
  );

  const [draft, setDraft] = useState<CustomFieldDraftMap>(() =>
    buildCustomFieldDraftMap(activeDefinitions, initialValues),
  );
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [staleConflict, setStaleConflict] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [isDirty, setIsDirty] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const serverSignature = useMemo(
    () =>
      JSON.stringify(
        activeDefinitions.map((d) => [
          d.id,
          initialValues.find((v) => v.definition_id === d.id)?.value ?? null,
        ]),
      ),
    [activeDefinitions, initialValues],
  );

  useEffect(() => {
    if (!isDirty && !staleConflict) {
      setDraft(buildCustomFieldDraftMap(activeDefinitions, initialValues));
    }
  }, [activeDefinitions, initialValues, isDirty, serverSignature, staleConflict]);

  const handleFieldChange = useCallback(
    (definitionId: string, nextValue: CustomFieldDraftValue) => {
      setDraft((prev) => ({ ...prev, [definitionId]: nextValue }));
      setIsDirty(true);
      setSaveSuccess(null);
    },
    [],
  );

  const handleSubmit = useCallback(
    async (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (!canEdit) {
        return;
      }

      const { errors, values } = validateAndCollectCustomValues(activeDefinitions, draft);
      setFieldErrors(errors);
      setSaveSuccess(null);
      if (Object.keys(errors).length > 0) {
        setSubmitError("Проверьте корректность заполнения дополнительных параметров.");
        return;
      }

      setSubmitError(null);
      setStaleConflict(false);
      setIsSubmitting(true);
      try {
        await onSave(values);
        setIsDirty(false);
        setSaveSuccess("Дополнительные параметры сохранены.");
      } catch (error) {
        if (error instanceof ApiClientError && error.kind === "precondition") {
          setStaleConflict(true);
          setSubmitError(
            "Версия объекта устарела (412). Ваш черновик сохранён: обновите данные и повторите сохранение.",
          );
          return;
        }
        setSubmitError(
          error instanceof ApiClientError
            ? error.message
            : "Не удалось сохранить дополнительные параметры.",
        );
      } finally {
        setIsSubmitting(false);
      }
    },
    [activeDefinitions, canEdit, draft, onSave],
  );

  const handleReload = useCallback(async () => {
    setStaleConflict(false);
    setSubmitError(null);
    setIsDirty(false);
    await onReload();
  }, [onReload]);

  return (
    <section className="surface-card" aria-labelledby={headingId}>
      <h2 id={headingId} className="card-title">
        {title}
      </h2>

      {activeDefinitions.length === 0 ? (
        <p className="page-subtitle">Активные пользовательские поля не настроены.</p>
      ) : !canEdit ? (
        <dl className="info-grid">
          {activeDefinitions.map((def) => (
            <div key={def.id} className="info-item">
              <dt>{def.label}</dt>
              <dd>{formatCustomFieldReadValue(def, draft[def.id] ?? null)}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <form onSubmit={handleSubmit} noValidate>
          <DynamicCustomFieldInputs
            definitions={activeDefinitions}
            draft={draft}
            fieldErrors={fieldErrors}
            idPrefix="cf"
            onChange={handleFieldChange}
          />

          {submitError ? (
            <div className="alert-box alert-danger" role="alert">
              <span>{submitError}</span>
              {staleConflict ? (
                <div className="state-actions">
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => {
                      void handleReload();
                    }}
                  >
                    Загрузить актуальную версию
                  </button>
                </div>
              ) : null}
            </div>
          ) : null}

          {saveSuccess ? (
            <div style={{ marginBottom: 12 }}>
              <StatusBadge tone="success">{saveSuccess}</StatusBadge>
            </div>
          ) : null}

          <button type="submit" className="action-button" disabled={isSaving || isSubmitting}>
            {isSaving || isSubmitting ? "Сохранение…" : "Сохранить параметры"}
          </button>
        </form>
      )}
    </section>
  );
}
