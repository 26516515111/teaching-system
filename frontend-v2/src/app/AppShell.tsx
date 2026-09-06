import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, BookOpen, Brain, CheckSquare, ClipboardList, FileText, History, Home, LogOut, Menu, Search, X } from "lucide-react";
import { useState } from "react";
import { Navigate, NavLink, Outlet, useNavigate, useOutletContext } from "react-router-dom";

import { ApiProblem, authApi, taskApi, type User } from "../api";
import { Loading, Problem } from "../components/AsyncState";
import { isActionable } from "../lib/taskMeta";
import { clearPrivateData } from "./query";

export interface AppContext { user: User }
export function useAppContext() { return useOutletContext<AppContext>(); }

export function ProtectedApp() {
  const session = useQuery({ queryKey: ["session"], queryFn: authApi.session, retry: false });
  if (session.isPending) return <main className="center-state"><Loading>正在打开你的学习空间…</Loading></main>;
  if (session.error instanceof ApiProblem && session.error.status === 401) return <Navigate to="/login" replace />;
  if (session.error || !session.data) return <main className="center-state"><Problem error={session.error} /></main>;
  return <AppShell user={session.data} />;
}

const teacherLinks = [
  ["/workspace", "工作台", Home], ["/approvals", "审批", CheckSquare], ["/analytics", "学情", BarChart3],
  ["/courses", "课程", BookOpen], ["/documents", "资料", FileText], ["/history", "历史", History], ["/memory/profile", "偏好", Brain],
] as const;
const studentLinks = [
  ["/learn", "学习", Home], ["/tasks", "任务", ClipboardList], ["/approvals", "审批", CheckSquare],
  ["/me/analytics", "分析", BarChart3], ["/courses", "课程", BookOpen], ["/documents", "资料", FileText], ["/history", "历史", History], ["/memory/profile", "偏好", Brain],
] as const;

function AppShell({ user }: { user: User }) {
  const navigate = useNavigate(); const client = useQueryClient(); const [menuOpen, setMenuOpen] = useState(false);
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: taskApi.list, refetchInterval: (query) => query.state.data?.some((task) => ["queued", "running"].includes(task.status)) ? 5000 : false });
  const logout = useMutation({ mutationFn: authApi.logout, onSuccess: () => { clearPrivateData(); void navigate("/login", { replace: true }); } });
  const links = user.role === "teacher" ? teacherLinks : studentLinks;
  const actionable = (tasks.data ?? []).filter((task) => isActionable(task, user.role)).length;
  return <div className="shell">
    <header className="topbar"><NavLink className="brand" to={user.role === "teacher" ? "/workspace" : "/learn"}><span className="brand-symbol" aria-hidden="true" /><span>知径</span><small>教学工作台</small></NavLink><nav className={menuOpen ? "nav open" : "nav"} aria-label="主导航">{links.map(([to, label, Icon]) => <NavLink key={to} to={to} onClick={() => setMenuOpen(false)}><Icon size={16} />{label}{((to === "/tasks" || to === "/approvals") && actionable > 0) ? <span className="badge">{actionable}</span> : null}</NavLink>)}</nav><div className="top-actions"><button className="search-button" type="button" onClick={() => void navigate("/courses")}><Search size={16} /><span>查找课程</span></button><button className="identity identity-button" type="button" onClick={() => void navigate("/me")} aria-label="打开用户中心"><span>{user.display_name.slice(0, 1)}</span><div><strong>{user.display_name}</strong><small>{user.role === "teacher" ? "教师空间" : "学生空间"}</small></div></button><button className="icon-button" type="button" title="退出登录" onClick={() => logout.mutate()} disabled={logout.isPending}><LogOut size={18} /></button><button className="menu-button icon-button" type="button" aria-label={menuOpen ? "关闭菜单" : "打开菜单"} onClick={() => setMenuOpen(!menuOpen)}>{menuOpen ? <X /> : <Menu />}</button></div></header>
    <main className="main"><Outlet context={{ user } satisfies AppContext} />{logout.error ? <Problem error={logout.error} /> : null}</main>
    <footer className="footer"><span>知径教学工作台 v2</span><span>课程 · 任务 · 反馈，保持在同一条学习路径上</span></footer>
  </div>;
}

export function RoleRedirect() { const { user } = useAppContext(); return <Navigate to={user.role === "teacher" ? "/workspace" : "/learn"} replace />; }
