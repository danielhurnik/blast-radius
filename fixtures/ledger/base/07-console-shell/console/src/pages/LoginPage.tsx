import { useState } from "react";
import type { FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { ErrorNotice, Field } from "../components";
import { useAction } from "../hooks/useApi";
import { useSession } from "../hooks/useSession";
import { useI18n } from "../i18n";

export function LoginPage() {
  const { t } = useI18n();
  const { user, signIn } = useSession();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const attempt = useAction(signIn);

  if (user) return <Navigate to={location.state?.from ?? "/"} replace />;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!(await attempt.run(email.trim(), password))) setPassword("");
  };

  return (
    <main className="login">
      <h1>{t("login.title")}</h1>
      <form onSubmit={(event) => void submit(event)}>
        <ErrorNotice error={attempt.error} />
        <Field
          label={t("common.email")}
          name="email"
          type="email"
          value={email}
          onChange={setEmail}
        />
        <Field
          label={t("common.password")}
          name="password"
          type="password"
          value={password}
          onChange={setPassword}
        />
        <button className="btn btn-primary" disabled={attempt.busy || !email || !password}>
          {t("login.submit")}
        </button>
      </form>
    </main>
  );
}
