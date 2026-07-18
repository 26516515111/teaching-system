import type { QueryClient } from "@tanstack/react-query";
import {
  Navigate,
  createBrowserRouter,
  createMemoryRouter,
  type RouteObject,
} from "react-router-dom";

import { LoginPage } from "../features/auth/LoginPage";
import { RegisterPage } from "../features/auth/RegisterPage";
import { CourseListPage } from "../features/courses/CourseListPage";
import { CoursePage } from "../features/courses/CoursePage";
import { TaskConsolePage } from "../features/tasks/TaskConsolePage";
import { AuthenticatedApp } from "./AppShell";

interface CreateAppRouterOptions {
  queryClient: QueryClient;
  initialEntries?: string[];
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
        { index: true, element: <Navigate to="/courses" replace /> },
        { path: "courses", element: <CourseListPage /> },
        { path: "courses/:courseId", element: <CoursePage /> },
        { path: "tasks/:taskId", element: <TaskConsolePage /> },
      ],
    },
    { path: "*", element: <Navigate to="/courses" replace /> },
  ];

  return initialEntries
    ? createMemoryRouter(routes, { initialEntries })
    : createBrowserRouter(routes);
}
