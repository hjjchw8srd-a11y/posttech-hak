import { SelectField } from "../../shared/ui/SelectField";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiClientError, normalizeEtag } from "../../shared/api/client";
import type { components } from "../../shared/api/schema";
import { invalidateAnalyticsQueries, scopedQueryKey, type QueryScopeContext } from "../../shared/api/queries";
import { useApiClient } from "../../shared/lib/apiContext";
import { ErrorState, LoadingState } from "../../shared/ui/StateViews";
import { updateBranch } from "./branchesApi";

type Responsibility = components["schemas"]["BranchResponsibilityDTO"];

export function BranchResponsibilityPanel({ branchId, version, scope, canEdit }: {
  branchId: string; version: number; scope: QueryScopeContext; canEdit: boolean;
}) {
  const client = useApiClient();
  const cache = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const [saved, setSaved] = useState(false);
  const query = useQuery({
    queryKey: scopedQueryKey(scope, "branch-responsibility", { branchId }),
    queryFn: ({ signal }) => client.request<Responsibility>({
      method: "GET", path: `/branches/${branchId}/responsible-users`, signal,
    }),
  });
  const refresh = async () => {
    await Promise.all([
      cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "branch-detail", { branchId }) }),
      cache.invalidateQueries({ queryKey: scopedQueryKey(scope, "branch-responsibility", { branchId }) }),
    ]);
    setStale(false);
  };
  const mutation = useMutation({
    mutationFn: () => updateBranch(client, branchId, normalizeEtag(version), {
      responsible_user_ids: selected ? [selected] : [],
    }),
    onSuccess: async () => {
      setEditing(false); setError(null); setSaved(true);
      await Promise.all([
        refresh(), invalidateAnalyticsQueries(cache, scope),
        cache.invalidateQueries({ queryKey: [scope.userId, scope.scopeRevision, "branches"] }),
      ]);
    },
    onError: (failure) => {
      setSaved(false);
      setStale(failure instanceof ApiClientError && failure.kind === "precondition");
      setError(failure instanceof ApiClientError ? failure.message : "Не удалось изменить ответственного.");
    },
  });
  return <section className="surface-card" aria-labelledby="responsibility-heading">
    <h2 id="responsibility-heading" className="card-title">Ответственный за отделение</h2>
    {query.isPending ? <LoadingState /> : query.isError ? <ErrorState error={query.error} onRetry={() => void query.refetch()} /> : <>
      <p>{query.data.current.length ? query.data.current.map(user => `${user.display_name}${user.active ? "" : " (неактивен)"}`).join(", ") : "Не назначен"}</p>
      {canEdit && !editing ? <button type="button" className="secondary-button" onClick={() => {
        const current = query.data.current[0]?.id;
        setSelected(query.data.candidates.some(user => user.id === current) ? current! : "");
        setEditing(true); setError(null); setSaved(false); setStale(false);
      }}>Назначить / изменить ответственного</button> : null}
      {editing && canEdit ? <form onSubmit={event => { event.preventDefault(); mutation.mutate(); }}>
        <label className="field-label" htmlFor="branch-responsible">Ответственный</label>
        <SelectField id="branch-responsible" className="field-select" value={selected} disabled={mutation.isPending} onChange={event => setSelected(event.target.value)}>
          <option value="">Не назначен</option>
          {query.data.candidates.map(user => <option key={user.id} value={user.id}>{user.display_name}</option>)}
        </SelectField>
        <p className="meta-note">Доступны только пользователи, уже имеющие доступ к отделению. Назначение не меняет их права.</p>
        <div className="button-row">
          <button className="action-button" type="submit" disabled={mutation.isPending || stale}>Сохранить ответственного</button>
          <button className="secondary-button" type="button" disabled={mutation.isPending} onClick={() => setEditing(false)}>Отмена</button>
          {stale ? <button className="secondary-button" type="button" onClick={() => void refresh()}>Обновить версию карточки</button> : null}
        </div>
        {error ? <p role="alert">{error}</p> : null}
      </form> : null}
      {saved ? <p role="status">Ответственный сохранён. Права доступа не изменены.</p> : null}
    </>}
  </section>;
}
