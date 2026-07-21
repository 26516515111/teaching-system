import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  ClipboardList,
  History,
  Library,
  LogOut,
} from "lucide-react";
import { useEffect } from "react";
import { Navigate, NavLink, Outlet, useNavigate } from "react-router-dom";

import { getSession, logout, type User } from "../api/auth";
import { ApiProblem } from "../api/client";
import "./AppShell.css";
import { clearUserScopedQueries } from "./queryClient";

export interface AppOutletContext {
  user: User;
}

export function AuthenticatedApp() {
  const session = useQuery({ queryKey: ["session"], queryFn: getSession });
  if (session.isPending) {
    return (
      <main>
        <strong>教学工作台</strong>
        <p role="status">正在载入工作区…</p>
      </main>
    );
  }
  if (session.error) {
    if (session.error instanceof ApiProblem && session.error.status === 401) {
      return <Navigate to="/login" replace />;
    }
    return <p role="alert">无法载入账号信息，请稍后重试。</p>;
  }
  return <AppShell user={session.data} />;
}

export function AppShell({ user }: { user: User }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const logoutMutation = useMutation({
    mutationFn: logout,
    onSuccess: () => {
      clearUserScopedQueries(client);
      void navigate("/login", { replace: true });
    },
  });

  return (
    <div className="app-shell">
      <SessionExpiryWatcher />
      <aside className="app-navigation" aria-label="主导航">
        <strong className="app-brand">教学工作台</strong>
        <nav className="app-nav-links">
          <NavLink className="icon-label" to="/courses" title="课程">
            <BookOpen size={16} aria-hidden="true" />
            课程
          </NavLink>
          <span className="icon-label" aria-disabled="true" title="任务">
            <ClipboardList size={16} aria-hidden="true" />
            任务
          </span>
          <span className="icon-label" aria-disabled="true" title="资料">
            <Library size={16} aria-hidden="true" />
            资料
          </span>
          <span className="icon-label" aria-disabled="true" title="历史">
            <History size={16} aria-hidden="true" />
            历史
          </span>
        </nav>
      </aside>

      <main className="app-main">
        <header className="app-header">
          <div>
            <small>{user.role === "teacher" ? "教师空间" : "学生空间"}</small>
            <div>{user.display_name}</div>
          </div>
          <button
            className="icon-label"
            type="button"
            title="退出登录"
            onClick={() => logoutMutation.mutate()}
            disabled={logoutMutation.isPending}
          >
            <LogOut size={16} aria-hidden="true" />
            退出登录
          </button>
        </header>
        {logoutMutation.isError && <p role="alert">退出失败，请稍后重试。</p>}
        <Outlet context={{ user } satisfies AppOutletContext} />
      </main>

      <aside className="app-context" aria-label="上下文面板">
        <p className="context-kicker">WORKSPACE</p>
        <h2>当前工作</h2>
        <p className="muted">选择课程以查看资料和后续任务。</p>
      </aside>
    </div>
  );
}

function SessionExpiryWatcher() {
  const client = useQueryClient();
  const navigate = useNavigate();

  useEffect(() => {
    let isRedirecting = false;
    const expireSession = (error: unknown) => {
      if (
        !isRedirecting &&
        error instanceof ApiProblem &&
        error.status === 401
      ) {
        isRedirecting = true;
        clearUserScopedQueries(client);
        void navigate("/login", { replace: true });
      }
    };
    const unsubscribeQueries = client.getQueryCache().subscribe((event) => {
      if (event.type === "updated" && event.query.queryKey[0] !== "session") {
        expireSession(event.query.state.error);
      }
    });
    const unsubscribeMutations = client
      .getMutationCache()
      .subscribe((event) => {
        if (event.type === "updated") {
          expireSession(event.mutation.state.error);
        }
      });

    return () => {
      unsubscribeQueries();
      unsubscribeMutations();
    };
  }, [client, navigate]);

  return null;
}
