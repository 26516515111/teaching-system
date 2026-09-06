import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  ClipboardCheck,
  ClipboardList,
  GraduationCap,
  History,
  LayoutDashboard,
  Library,
  LineChart,
  LogOut,
  UserRound,
} from "lucide-react";
import { useEffect } from "react";
import { Navigate, NavLink, Outlet, useNavigate } from "react-router-dom";
import { App as CapacitorApp } from "@capacitor/app";

import { getSession, logout, type User } from "../api/auth";
import { ApiProblem } from "../api/client";
import { listTasks } from "../api/tasks";
import "./AppShell.css";
import { ContextPanel } from "./ContextPanel";
import { clearUserScopedQueries } from "./queryClient";
import { isAndroidApp } from "../platform/mobile";
import {
  isActionable,
  requiresContentApproval,
} from "../features/tasks/taskMeta";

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

  const tasks = useQuery({
    queryKey: ["tasks"],
    queryFn: listTasks,
    refetchInterval: (query) =>
      query.state.data?.some(
        (task) =>
          task.status === "queued" ||
          task.status === "running" ||
          task.status === "waiting_approval" ||
          task.status === "waiting_answer",
      )
        ? 5_000
        : false,
  });
  const actionable = (tasks.data ?? []).filter((task) =>
    isActionable(task, user.role),
  ).length;
  const approvals = (tasks.data ?? []).filter(
    (task) =>
      task.owner_id === user.id &&
      task.owner_role === user.role &&
      requiresContentApproval(task),
  ).length;

  const teacherLinks = [
    {
      to: "/workspace",
      title: "工作台",
      icon: <LayoutDashboard size={16} aria-hidden="true" />,
    },
    {
      to: "/approvals",
      title: "审批",
      icon: <ClipboardCheck size={16} aria-hidden="true" />,
      badge: approvals,
    },
    {
      to: "/analytics",
      title: "学情",
      icon: <LineChart size={16} aria-hidden="true" />,
    },
    {
      to: "/courses",
      title: "课程",
      icon: <BookOpen size={16} aria-hidden="true" />,
    },
    {
      to: "/documents",
      title: "资料",
      icon: <Library size={16} aria-hidden="true" />,
    },
    {
      to: "/history",
      title: "历史",
      icon: <History size={16} aria-hidden="true" />,
    },
    {
      to: "/memory/profile",
      title: "偏好记忆",
      icon: <UserRound size={16} aria-hidden="true" />,
    },
  ];
  const studentLinks = [
    {
      to: "/learn",
      title: "学习",
      icon: <GraduationCap size={16} aria-hidden="true" />,
    },
    {
      to: "/tasks",
      title: "任务",
      icon: <ClipboardList size={16} aria-hidden="true" />,
      badge: actionable,
    },
    {
      to: "/approvals",
      title: "审批",
      icon: <ClipboardCheck size={16} aria-hidden="true" />,
      badge: approvals,
    },
    {
      to: "/me/analytics",
      title: "分析",
      icon: <LineChart size={16} aria-hidden="true" />,
    },
    {
      to: "/documents",
      title: "资料",
      icon: <Library size={16} aria-hidden="true" />,
    },
    {
      to: "/history",
      title: "历史",
      icon: <History size={16} aria-hidden="true" />,
    },
    {
      to: "/memory/profile",
      title: "偏好记忆",
      icon: <UserRound size={16} aria-hidden="true" />,
    },
  ];
  const links = user.role === "teacher" ? teacherLinks : studentLinks;

  return (
    <div className="app-shell">
      <SessionExpiryWatcher />
      <AndroidLifecycle />
      <aside className="app-navigation" aria-label="主导航">
        <strong className="app-brand">教学工作台</strong>
        <nav className="app-nav-links">
          {links.map((link) => (
            <NavLink
              key={link.to}
              className="icon-label"
              to={link.to}
              title={link.title}
            >
              {link.icon}
              {link.title}
              {link.badge ? (
                <span className="nav-badge" aria-hidden="true">
                  {link.badge}
                </span>
              ) : null}
            </NavLink>
          ))}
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
        <ContextPanel />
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

function AndroidLifecycle() {
  const client = useQueryClient();
  const navigate = useNavigate();

  useEffect(() => {
    if (!isAndroidApp) return;
    let disposed = false;
    const handles: Array<{ remove: () => Promise<void> }> = [];

    void CapacitorApp.addListener("backButton", ({ canGoBack }) => {
      if (canGoBack) navigate(-1);
      else void CapacitorApp.exitApp();
    }).then((handle) => {
      if (disposed) void handle.remove();
      else handles.push(handle);
    });
    void CapacitorApp.addListener("appStateChange", ({ isActive }) => {
      if (isActive) void client.invalidateQueries();
    }).then((handle) => {
      if (disposed) void handle.remove();
      else handles.push(handle);
    });

    return () => {
      disposed = true;
      handles.forEach((handle) => void handle.remove());
    };
  }, [client, navigate]);

  return null;
}
