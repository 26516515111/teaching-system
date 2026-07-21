import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { getSession, login } from "../../api/auth";
import { ApiProblem } from "../../api/client";
import { clearUserScopedQueries } from "../../app/queryClient";

export function LoginPage() {
  const navigate = useNavigate();
  const client = useQueryClient();
  const [loginValue, setLoginValue] = useState("");
  const [password, setPassword] = useState("");
  const mutation = useMutation({
    mutationFn: login,
    onSuccess: async () => {
      clearUserScopedQueries(client);
      await client.fetchQuery({ queryKey: ["session"], queryFn: getSession });
      await navigate("/courses", { replace: true });
    },
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate({ login: loginValue, password });
  }

  return (
    <AuthFrame>
      <h1>登录</h1>
      <p>进入课程与学习工作区。</p>
      <form onSubmit={submit}>
        <Field label="用户名或邮箱">
          <input
            id="login"
            name="login"
            autoComplete="username"
            required
            value={loginValue}
            onChange={(event) => setLoginValue(event.target.value)}
          />
        </Field>
        <Field label="密码">
          <input
            id="password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </Field>
        <Problem error={mutation.error} />
        <button type="submit" disabled={mutation.isPending}>
          登录
        </button>
      </form>
      <p>
        还没有账号？ <Link to="/register">创建账号</Link>
      </p>
    </AuthFrame>
  );
}

export function AuthFrame({ children }: { children: React.ReactNode }) {
  return (
    <main
      style={{
        maxWidth: "28rem",
        margin: "8vh auto",
        padding: "2rem",
        fontFamily: "Inter, system-ui, sans-serif",
      }}
    >
      <strong>教学工作台</strong>
      {children}
    </main>
  );
}

export function Field({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div style={{ display: "grid", gap: "0.35rem", marginBottom: "1rem" }}>
      <label htmlFor={labelToId(label)}>{label}</label>
      {children}
    </div>
  );
}

function labelToId(label: string) {
  const ids: Record<string, string> = {
    用户名或邮箱: "login",
    密码: "password",
    邮箱: "email",
    用户名: "username",
    显示名: "display-name",
    角色: "role",
    年级: "grade",
    学习水平: "learning-level",
    学科: "subject",
    授课年级: "teaching-grade",
    教学风格: "teaching-style",
  };
  return ids[label] ?? label;
}

export function Problem({ error }: { error: Error | null }) {
  if (!error) return null;
  return (
    <p role="alert">
      {error instanceof ApiProblem
        ? (error.detail ?? error.title)
        : "请求失败，请重试"}
    </p>
  );
}
