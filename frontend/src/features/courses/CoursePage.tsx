import { useQuery } from "@tanstack/react-query";
import { Link, useOutletContext, useParams } from "react-router-dom";

import { getCourse } from "../../api/courses";
import { ApiProblem } from "../../api/client";
import type { AppOutletContext } from "../../app/AppShell";
import { Problem } from "../auth/LoginPage";
import { DocumentPanel } from "./DocumentPanel";
import { TaskCreateDialog } from "../tasks/TaskCreateDialog";

export function CoursePage() {
  const { courseId = "" } = useParams();
  const { user } = useOutletContext<AppOutletContext>();
  const course = useQuery({
    queryKey: ["courses", courseId],
    queryFn: () => getCourse(courseId),
    enabled: Boolean(courseId),
  });

  if (course.isPending) return <p role="status">正在载入课程…</p>;
  if (course.error instanceof ApiProblem && course.error.status === 404) {
    return (
      <section>
        <h1>课程不存在</h1>
        <p>该课程可能已被删除，或链接不正确。</p>
        <Link to="/courses">返回课程列表</Link>
      </section>
    );
  }
  if (course.error) return <Problem error={course.error} />;
  if (!course.data) return <p>课程不存在。</p>;

  return (
    <section>
      <Link to="/courses">返回课程</Link>
      <div className="course-heading">
        <div>
          <h1 style={{ marginBottom: "0.25rem" }}>{course.data.name}</h1>
          <p style={{ marginTop: 0, color: "#5c667a" }}>
            {course.data.subject} · {course.data.grade}
          </p>
        </div>
        <TaskCreateDialog courseId={courseId} role={user.role} />
      </div>
      <DocumentPanel courseId={courseId} canManage={user.role === "teacher"} />
    </section>
  );
}
