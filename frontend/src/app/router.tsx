import type { QueryClient } from "@tanstack/react-query";
import {
  Navigate,
  createBrowserRouter,
  createMemoryRouter,
  useOutletContext,
  type RouteObject,
} from "react-router-dom";

import { LoginPage } from "../features/auth/LoginPage";
import { RegisterPage } from "../features/auth/RegisterPage";
import { CourseListPage } from "../features/courses/CourseListPage";
import { CoursePage } from "../features/courses/CoursePage";
import { StudentHome } from "../features/home/StudentHome";
import { TeacherWorkspace } from "../features/home/TeacherWorkspace";
import { ApprovalsPage } from "../features/approval/ApprovalsPage";
import { StudentAnalytics } from "../features/analytics/StudentAnalytics";
import { TeacherAnalytics } from "../features/analytics/TeacherAnalytics";
import { TaskConsolePage } from "../features/tasks/TaskConsolePage";
import { ProfileMemoryPage } from "../features/memory/ProfileMemoryPage";
import {
  DocumentsPage,
  HistoryPage,
  TasksPage,
} from "../features/workspaces/WorkspacePages";
import { AuthenticatedApp, type AppOutletContext } from "./AppShell";

interface CreateAppRouterOptions {
  queryClient: QueryClient;
  initialEntries?: string[];
}

/** 角色化默认首页：教师 → 工作台，学生 → 学习 */
function RoleHomeRedirect() {
  const { user } = useOutletContext<AppOutletContext>();
  return (
    <Navigate to={user.role === "teacher" ? "/workspace" : "/learn"} replace />
  );
}

export function createAppRouter({
  queryClient,
  initialEntries,
}: CreateAppRouterOptions) {
  void queryClient;
  const routes: RouteObject[] = [
    { path: "/login", element: <LoginPage /> },
    { path: "/register", element: <RegisterPage /> },
    {
      path: "/",
      element: <AuthenticatedApp />,
      children: [
        { index: true, element: <RoleHomeRedirect /> },
        { path: "workspace", element: <TeacherWorkspace /> },
        { path: "approvals", element: <ApprovalsPage /> },
        { path: "analytics", element: <TeacherAnalytics /> },
        { path: "learn", element: <StudentHome /> },
        { path: "me/analytics", element: <StudentAnalytics /> },
        { path: "courses", element: <CourseListPage /> },
        { path: "courses/:courseId", element: <CoursePage /> },
        { path: "tasks", element: <TasksPage /> },
        { path: "tasks/:taskId", element: <TaskConsolePage /> },
        { path: "documents", element: <DocumentsPage /> },
        { path: "history", element: <HistoryPage /> },
        { path: "memory/profile", element: <ProfileMemoryPage /> },
      ],
    },
    { path: "*", element: <Navigate to="/" replace /> },
  ];

  return initialEntries
    ? createMemoryRouter(routes, { initialEntries })
    : createBrowserRouter(routes);
}
