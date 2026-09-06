import { Navigate, createBrowserRouter } from "react-router-dom";

import { StudentAnalyticsPage, TeacherAnalyticsPage } from "../features/analytics/AnalyticsPages";
import { ApprovalsPage } from "../features/approvals/ApprovalPages";
import { LoginPage, RegisterPage } from "../features/auth/AuthPages";
import { CourseDetailPage, CourseListPage } from "../features/courses/CoursePages";
import { StudentHome, TeacherHome } from "../features/home/HomePages";
import { MemoryPage } from "../features/memory/MemoryPage";
import { ProfilePage } from "../features/profile/ProfilePage";
import { TaskConsolePage } from "../features/tasks/TaskPages";
import { DocumentsPage, HistoryPage, TasksPage } from "../features/workspaces/WorkspacePages";
import { ProtectedApp, RoleRedirect } from "./AppShell";

export const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  { path: "/register", element: <RegisterPage /> },
  {
    path: "/", element: <ProtectedApp />, children: [
      { index: true, element: <RoleRedirect /> },
      { path: "workspace", element: <TeacherHome /> },
      { path: "learn", element: <StudentHome /> },
      { path: "courses", element: <CourseListPage /> },
      { path: "courses/:courseId", element: <CourseDetailPage /> },
      { path: "tasks", element: <TasksPage /> },
      { path: "tasks/:taskId", element: <TaskConsolePage /> },
      { path: "approvals", element: <ApprovalsPage /> },
      { path: "analytics", element: <TeacherAnalyticsPage /> },
      { path: "me/analytics", element: <StudentAnalyticsPage /> },
      { path: "documents", element: <DocumentsPage /> },
      { path: "history", element: <HistoryPage /> },
      { path: "memory/profile", element: <MemoryPage /> },
      { path: "me", element: <ProfilePage /> },
    ],
  },
  { path: "*", element: <Navigate to="/" replace /> },
]);
