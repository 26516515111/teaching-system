import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  ClipboardList,
  History,
  Library,
  LogOut,
} from "lucide-react";
import { type CSSProperties, useEffect } from "react";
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
    <div className="app-shell" style={styles.shell}>
      <SessionExpiryWatcher />
      <aside
        className="app-navigation"
        style={styles.navigation}
        aria-label="主导航"
      >
        <strong style={styles.brand}>教学工作台</strong>
        <nav style={styles.navLinks}>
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

      <main style={styles.main}>
        <header style={styles.header}>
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

      <aside
        className="app-context"
        style={styles.context}
        aria-label="上下文面板"
      >
        <h2 style={styles.compactHeading}>当前工作</h2>
        <p style={styles.muted}>选择课程以查看资料和后续任务。</p>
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

const border = "1px solid #dbe2ea";
const styles: Record<string, CSSProperties> = {
  shell: {
    minHeight: "100vh",
    color: "#172033",
    background: "#f5f7fa",
    fontFamily: "Inter, system-ui, sans-serif",
  },
  navigation: { padding: "1.25rem", borderRight: border, background: "#fff" },
  brand: { display: "block", marginBottom: "2rem" },
  navLinks: { display: "grid", gap: "0.9rem" },
  main: { padding: "0 1.5rem 2rem" },
  header: {
    minHeight: "4rem",
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    borderBottom: border,
    marginBottom: "1.5rem",
  },
  context: { padding: "1.25rem", borderLeft: border, background: "#fff" },
  compactHeading: { margin: "0 0 0.5rem", fontSize: "1rem" },
  muted: { color: "#5c667a", fontSize: "0.9rem" },
};
