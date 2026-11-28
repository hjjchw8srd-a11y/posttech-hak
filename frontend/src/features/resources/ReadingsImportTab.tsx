import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import { useAuth } from "../auth/authContext";
import { ApiClientError, normalizeEtag } from "../../shared/api/client";
import { invalidateAnalyticsQueries, type QueryScopeContext } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { formatRuDateTime } from "../../shared/lib/format";
import { StatusBadge } from "../../shared/ui/StatusBadge";
import {
  commitReadingsImport,
  previewReadingsImport,
  READING_QUALITY_LABELS,
  type ImportPreviewSchema,
  type ImportResultSchema,
  type MeterSchema,
  type ResourceTypeSchema,
} from "./resourcesApi";

interface ReadingsImportTabProps {
  scope: QueryScopeContext;
  metersById: ReadonlyMap<string, MeterSchema>;
  resourceTypesById: ReadonlyMap<string, ResourceTypeSchema>;
}

interface PreviewState {
  preview: ImportPreviewSchema;
  etag: string | null;
  fileName: string;
  fileEpoch: number;
}

interface PreviewVariables {
  file: File;
  fileEpoch: number;
  idempotencyKey: string;
  signal: AbortSignal;
}

interface CommitOutcomeState {
  previewId: string;
  fileName: string;
  result: ImportResultSchema;
}

interface CommitFailureState {
  previewId: string;
  fileName: string;
  message: string;
}

export function ReadingsImportTab({
  scope,
  metersById,
  resourceTypesById,
}: ReadingsImportTabProps) {
  const client = useApiClient();
  const queryClient = useQueryClient();
  const { handleSessionExpired } = useAuth();

  const [selectedFileState, setSelectedFileState] = useState<{
    file: File;
    epoch: number;
  } | null>(null);
  const [previewState, setPreviewState] = useState<PreviewState | null>(null);
  const [commitOutcome, setCommitOutcome] = useState<CommitOutcomeState | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [commitFailure, setCommitFailure] = useState<CommitFailureState | null>(null);
  const [pendingPreviewEpoch, setPendingPreviewEpoch] = useState<number | null>(null);
  const [pendingCommitIds, setPendingCommitIds] = useState<ReadonlySet<string>>(() => new Set());

  const fileEpochRef = useRef(0);
  const previewAbortRef = useRef<AbortController | null>(null);
  const previewKeyRef = useRef<{ fileEpoch: number; key: string } | null>(null);
  const commitKeyRef = useRef<{ previewId: string; key: string } | null>(null);

  useEffect(() => {
    return () => {
      previewAbortRef.current?.abort();
    };
  }, []);

  const previewMutation = useMutation({
    mutationFn: (variables: PreviewVariables) =>
      previewReadingsImport({
        client,
        file: variables.file,
        idempotencyKey: variables.idempotencyKey,
        onUnauthorized: () => handleSessionExpired(),
        signal: variables.signal,
      }),
    onSuccess: (data, variables) => {
      if (previewAbortRef.current?.signal === variables.signal) {
        previewAbortRef.current = null;
      }
      setPendingPreviewEpoch((prev) => (prev === variables.fileEpoch ? null : prev));
      if (variables.fileEpoch !== fileEpochRef.current) {
        return;
      }
      if (previewKeyRef.current?.fileEpoch === variables.fileEpoch) {
        previewKeyRef.current = null;
      }
      if (commitKeyRef.current?.previewId !== data.preview.id) {
        commitKeyRef.current = null;
      }
      setPreviewState({
        preview: data.preview,
        etag: data.etag,
        fileName: variables.file.name,
        fileEpoch: variables.fileEpoch,
      });
      setCommitFailure(null);
      setImportError(null);
    },
    onError: (error, variables) => {
      if (previewAbortRef.current?.signal === variables.signal) {
        previewAbortRef.current = null;
      }
      setPendingPreviewEpoch((prev) => (prev === variables.fileEpoch ? null : prev));
      if (variables.fileEpoch !== fileEpochRef.current) {
        return;
      }
      if (error instanceof ApiClientError && error.kind === "aborted") {
        return;
      }
      setImportError(
        error instanceof ApiClientError
          ? error.message
          : "Не удалось выполнить предпросмотр файла импорта.",
      );
    },
  });

  const commitMutation = useMutation({
    mutationFn: (target: PreviewState & { idempotencyKey: string }) =>
      commitReadingsImport(
        client,
        target.preview.id,
        target.etag ?? normalizeEtag(target.preview.version),
        target.idempotencyKey,
      ),
    onMutate: (variables) => {
      setPendingCommitIds((prev) => {
        const next = new Set(prev);
        next.add(variables.preview.id);
        return next;
      });
    },
    onSuccess: async (result, variables) => {
      if (commitKeyRef.current?.previewId === variables.preview.id) {
        commitKeyRef.current = null;
      }
      setCommitOutcome({
        previewId: variables.preview.id,
        fileName: variables.fileName,
        result,
      });
      setCommitFailure(null);
      setImportError(null);
      setPreviewState((prev) =>
        prev && prev.preview.id === variables.preview.id
          ? { ...prev, preview: { ...prev.preview, state: "committed" } }
          : prev,
      );
      await invalidateAnalyticsQueries(queryClient, scope);
      await queryClient.invalidateQueries({
        queryKey: [scope.userId, scope.scopeRevision, "readings"],
      });
    },
    onError: (error, variables) => {
      const message =
        error instanceof ApiClientError
          ? error.status === 409 || error.status === 412
            ? `${error.message} Повторно загрузите файл для создания актуального предпросмотра.`
            : error.message
          : "Не удалось применить импорт показаний.";
      setCommitFailure({
        previewId: variables.preview.id,
        fileName: variables.fileName,
        message,
      });
    },
    onSettled: (_data, _error, variables) => {
      setPendingCommitIds((prev) => {
        if (!prev.has(variables.preview.id)) {
          return prev;
        }
        const next = new Set(prev);
        next.delete(variables.preview.id);
        return next;
      });
    },
  });

  const isPreviewPending = Boolean(
    selectedFileState && pendingPreviewEpoch === selectedFileState.epoch,
  );

  const handlePreviewClick = useCallback(() => {
    if (!selectedFileState || pendingPreviewEpoch === selectedFileState.epoch) {
      return;
    }
    previewAbortRef.current?.abort();
    const controller = new AbortController();
    previewAbortRef.current = controller;
    const idempotencyKey =
      previewKeyRef.current && previewKeyRef.current.fileEpoch === selectedFileState.epoch
        ? previewKeyRef.current.key
        : crypto.randomUUID();
    previewKeyRef.current = { fileEpoch: selectedFileState.epoch, key: idempotencyKey };
    setPendingPreviewEpoch(selectedFileState.epoch);
    setImportError(null);
    previewMutation.mutate({
      file: selectedFileState.file,
      fileEpoch: selectedFileState.epoch,
      idempotencyKey,
      signal: controller.signal,
    });
  }, [pendingPreviewEpoch, previewMutation, selectedFileState]);

  const handleCommitClick = useCallback(() => {
    if (
      !previewState ||
      previewState.fileEpoch !== fileEpochRef.current ||
      pendingCommitIds.has(previewState.preview.id)
    ) {
      return;
    }
    if (previewState.preview.errors.length > 0 || previewState.preview.valid_count === 0) {
      return;
    }
    const idempotencyKey =
      commitKeyRef.current && commitKeyRef.current.previewId === previewState.preview.id
        ? commitKeyRef.current.key
        : crypto.randomUUID();
    commitKeyRef.current = { previewId: previewState.preview.id, key: idempotencyKey };
    setCommitFailure(null);
    setImportError(null);
    commitMutation.mutate({
      ...previewState,
      idempotencyKey,
    });
  }, [commitMutation, pendingCommitIds, previewState]);

  const currentPreview =
    previewState && selectedFileState && previewState.fileEpoch === selectedFileState.epoch
      ? previewState.preview
      : null;
  const activePreviewState =
    previewState && selectedFileState && previewState.fileEpoch === selectedFileState.epoch
      ? previewState
      : null;
  const isCommitPendingForCurrent = Boolean(
    currentPreview && pendingCommitIds.has(currentPreview.id),
  );
  const hasValidationErrors = Boolean(currentPreview && currentPreview.errors.length > 0);
  const canCommit = Boolean(
    currentPreview &&
      currentPreview.state === "validated" &&
      currentPreview.errors.length === 0 &&
      currentPreview.valid_count > 0 &&
      !isCommitPendingForCurrent,
  );

  return (
    <div>
      <section className="surface-card" aria-labelledby="import-upload-heading">
        <h2 id="import-upload-heading" className="card-title">
          Импорт показаний из CSV / XLSX
        </h2>
        <p className="page-subtitle">
          Сначала выполняется проверка строк (preview). Импорт применяется только при полном отсутствии ошибок и после вашего подтверждения.
        </p>

        <div className="button-row">
          <label htmlFor="import-file-input" className="field-label">
            Файл показаний (.csv, .xlsx)
          </label>
          <input
            id="import-file-input"
            type="file"
            accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            onChange={(event) => {
              const file = event.target.files?.[0] ?? null;
              previewAbortRef.current?.abort();
              previewAbortRef.current = null;
              fileEpochRef.current += 1;
              const nextEpoch = fileEpochRef.current;
              previewKeyRef.current = null;
              setPendingPreviewEpoch(null);
              setSelectedFileState(file ? { file, epoch: nextEpoch } : null);
              setPreviewState(null);
              setCommitOutcome(null);
              setImportError(null);
              setCommitFailure(null);
            }}
          />
          <button
            type="button"
            className="action-button"
            disabled={!selectedFileState || isPreviewPending}
            onClick={handlePreviewClick}
          >
            {isPreviewPending ? "Проверка файла…" : "Проверить файл"}
          </button>
        </div>

        {importError ? (
          <div className="alert-box alert-danger" role="alert" style={{ marginTop: 12 }}>
            {importError}
          </div>
        ) : null}

        {commitFailure ? (
          <div className="alert-box alert-danger" role="alert" style={{ marginTop: 12 }}>
            <span>Файл: {commitFailure.fileName}</span> <span>{commitFailure.message}</span>
          </div>
        ) : null}

        {commitOutcome ? (
          <div style={{ marginTop: 12 }} role="status">
            <StatusBadge tone="success">
              Импорт завершён · загружено записей: {commitOutcome.result.created_count} · файл:{" "}
              {commitOutcome.fileName}
            </StatusBadge>
          </div>
        ) : null}
      </section>

      {currentPreview && activePreviewState ? (
        <section className="surface-card" aria-labelledby="import-preview-heading">
          <div className="feature-header">
            <div>
              <h2 id="import-preview-heading" className="card-title">
                Результат проверки файла: {activePreviewState.fileName}
              </h2>
              <p className="meta-note">
                Корректных строк: {currentPreview.valid_count} · Срок действия предпросмотра:{" "}
                {formatRuDateTime(currentPreview.expires_at)}
              </p>
            </div>
            <StatusBadge
              tone={
                currentPreview.state === "committed"
                  ? "success"
                  : hasValidationErrors
                    ? "danger"
                    : "info"
              }
            >
              {currentPreview.state === "committed"
                ? "Применён"
                : hasValidationErrors
                  ? `Ошибок: ${currentPreview.errors.length}`
                  : "Готов к применению"}
            </StatusBadge>
          </div>

          {hasValidationErrors ? (
            <div className="alert-box alert-warning" role="alert">
              Обнаружены ошибки в файле ({currentPreview.errors.length}). Подтверждение заблокировано во избежание неполного импорта — исправьте строки и проверьте файл снова.
            </div>
          ) : null}

          {currentPreview.errors.length > 0 ? (
            <div className="table-scroll" style={{ marginBottom: 16 }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Строка</th>
                    <th>Поле</th>
                    <th>Код</th>
                    <th>Причина</th>
                  </tr>
                </thead>
                <tbody>
                  {currentPreview.errors.map((err, index) => (
                    <tr key={`${err.row}-${err.field}-${index}`}>
                      <td>{err.row}</td>
                      <td>{err.field}</td>
                      <td>{err.code}</td>
                      <td className="wrap-text">{err.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {currentPreview.rows.length > 0 ? (
            <div className="table-scroll" style={{ marginBottom: 16 }}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Прибор</th>
                    <th>Дата снятия</th>
                    <th>Показание</th>
                    <th>Качество</th>
                  </tr>
                </thead>
                <tbody>
                  {currentPreview.rows.map((row, index) => {
                    const meter = metersById.get(row.meter_id);
                    const rt = meter ? resourceTypesById.get(meter.resource_type_id) : undefined;
                    return (
                      <tr key={`${row.meter_id}-${row.measured_at}-${index}`}>
                        <td>
                          {meter
                            ? `${meter.serial_number ?? "Б/Н"} · ${rt?.name ?? "Ресурс"}`
                            : "Прибор учёта"}
                        </td>
                        <td>{formatRuDateTime(row.measured_at)}</td>
                        <td>
                          {row.value} {rt?.unit_label ?? ""}
                        </td>
                        <td>{READING_QUALITY_LABELS[row.quality]}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : null}

          <button
            type="button"
            className="action-button"
            disabled={!canCommit}
            onClick={handleCommitClick}
          >
            {isCommitPendingForCurrent ? "Применение…" : "Подтвердить импорт"}
          </button>
        </section>
      ) : null}
    </div>
  );
}
