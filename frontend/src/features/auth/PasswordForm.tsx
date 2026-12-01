import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router";

import { ApiClientError } from "../../shared/api/client";
import { useAuth } from "./authContext";

export function PasswordForm({ temporary = false }: { temporary?: boolean }) {
  const { changePassword, logout } = useAuth();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSaved(false);
    const form = event.currentTarget;
    const data = new FormData(form);
    const current = String(data.get("current_password"));
    const next = String(data.get("new_password"));
    if (next !== data.get("confirmation")) {
      setError("Новые пароли не совпадают.");
      return;
    }
    if (next === current || !next.trim()) {
      setError("Придумайте новый пароль длиной от 15 символов.");
      return;
    }
    setBusy(true);
    try {
      await changePassword(current, next);
      form.reset();
      setSaved(true);
    } catch (problem) {
      setError(problem instanceof ApiClientError ? problem.message : "Не удалось сменить пароль.");
    } finally {
      setBusy(false);
    }
  }

  async function exit() {
    try {
      await logout();
      navigate("/login", { replace: true });
    } catch {
      setError("Не удалось выйти из системы. Повторите попытку.");
    }
  }

  return (
    <form className="surface-card" onSubmit={(event) => void submit(event)}>
      <label className="field-group">
        {temporary ? "Временный пароль" : "Текущий пароль"}
        <input className="field-input" name="current_password" type="password"
          autoComplete="current-password" maxLength={128} required />
      </label>
      <label className="field-group">
        Новый пароль
        <input className="field-input" name="new_password" type="password"
          autoComplete="new-password" minLength={15} maxLength={128} required />
      </label>
      <label className="field-group">
        Повторите новый пароль
        <input className="field-input" name="confirmation" type="password"
          autoComplete="new-password" minLength={15} maxLength={128} required />
      </label>
      {error ? <p className="alert-box alert-danger" role="alert">{error}</p> : null}
      {saved ? <p role="status">Пароль изменён.</p> : null}
      <div className="button-row">
        <button type="submit" className="action-button" disabled={busy}>Сохранить пароль</button>
        {temporary ? (
          <button type="button" className="secondary-button" disabled={busy}
            onClick={() => void exit()}>Выйти</button>
        ) : null}
      </div>
    </form>
  );
}
