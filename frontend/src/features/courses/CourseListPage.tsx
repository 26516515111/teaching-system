import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LogIn, Plus } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";

import {
  createCourse,
  joinCourse,
  listCourses,
  type CourseCreateRequest,
} from "../../api/courses";
import type { AppOutletContext } from "../../app/AppShell";
import { Problem } from "../auth/LoginPage";

export function CourseListPage() {
  const { user } = useOutletContext<AppOutletContext>();
  const client = useQueryClient();
  const [dialog, setDialog] = useState<"create" | "join" | "invite" | null>(
    null,
  );
  const dialogRef = useRef<HTMLDialogElement>(null);
  const dialogTriggerRef = useRef<HTMLButtonElement>(null);
  const courses = useQuery({ queryKey: ["courses"], queryFn: listCourses });
  const createMutation = useMutation({
    mutationFn: createCourse,
    onSuccess: async () => {
      setDialog("invite");
      await client.invalidateQueries({ queryKey: ["courses"] });
    },
  });
  const joinMutation = useMutation({
    mutationFn: joinCourse,
    onSuccess: async () => {
      setDialog(null);
      await client.invalidateQueries({ queryKey: ["courses"] });
    },
  });

  useEffect(() => {
    if (!dialog) return;
    const element = dialogRef.current;
    if (!element) return;
    if (!element.open) element.showModal();
    element.querySelector<HTMLElement>("input, button")?.focus();
  }, [dialog]);

  function closeDialog() {
    if (dialogRef.current?.open) dialogRef.current.close();
    setDialog(null);
    dialogTriggerRef.current?.focus();
  }

  function cancelDialog(event: React.SyntheticEvent<HTMLDialogElement>) {
    event.preventDefault();
    closeDialog();
  }

  function submitCourse(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    createMutation.mutate({
      name: text(data, "name"),
      subject: text(data, "subject"),
      grade: text(data, "grade"),
    } satisfies CourseCreateRequest);
  }

  function submitInvite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    joinMutation.mutate(text(new FormData(event.currentTarget), "invite_code"));
  }

  return (
    <section>
      <div style={headingRow}>
        <div>
          <h1 style={{ marginBottom: "0.25rem" }}>课程</h1>
          <p style={{ marginTop: 0, color: "#5c667a" }}>管理课程与共享资料。</p>
        </div>
        {user.role === "teacher" ? (
          <button
            ref={dialogTriggerRef}
            className="icon-label"
            type="button"
            title="创建课程"
            onClick={() => {
              createMutation.reset();
              setDialog("create");
            }}
          >
            <Plus size={16} aria-hidden="true" />
            创建课程
          </button>
        ) : (
          <button
            ref={dialogTriggerRef}
            className="icon-label"
            type="button"
            title="加入课程"
            onClick={() => setDialog("join")}
          >
            <LogIn size={16} aria-hidden="true" />
            加入课程
          </button>
        )}
      </div>

      {courses.isPending && <p role="status">正在载入课程…</p>}
      <Problem error={courses.error} />
      {courses.data?.length === 0 && <p>暂无课程。</p>}
      <ul style={{ display: "grid", gap: "0.75rem", padding: 0 }}>
        {courses.data?.map((course) => (
          <li key={course.id} style={courseCard}>
            <Link to={`/courses/${course.id}`}>
              <strong>{course.name}</strong>
            </Link>
            <span>
              {course.subject} · {course.grade}
            </span>
          </li>
        ))}
      </ul>

      {dialog === "create" && (
        <dialog
          ref={dialogRef}
          aria-labelledby="create-course-title"
          onCancel={cancelDialog}
        >
          <h2 id="create-course-title">创建课程</h2>
          <form onSubmit={submitCourse}>
            <LabeledInput id="course-name" name="name" label="课程名称" />
            <LabeledInput id="course-subject" name="subject" label="学科" />
            <LabeledInput id="course-grade" name="grade" label="年级" />
            <Problem error={createMutation.error} />
            <button type="button" onClick={closeDialog}>
              取消
            </button>{" "}
            <button type="submit" disabled={createMutation.isPending}>
              确认创建
            </button>
          </form>
        </dialog>
      )}

      {dialog === "join" && (
        <dialog
          ref={dialogRef}
          aria-labelledby="join-course-title"
          onCancel={cancelDialog}
        >
          <h2 id="join-course-title">加入课程</h2>
          <form onSubmit={submitInvite}>
            <LabeledInput
              id="invite-code"
              name="invite_code"
              label="邀请码"
              minLength={16}
            />
            <Problem error={joinMutation.error} />
            <button type="button" onClick={closeDialog}>
              取消
            </button>{" "}
            <button type="submit" disabled={joinMutation.isPending}>
              确认加入
            </button>
          </form>
        </dialog>
      )}

      {dialog === "invite" && createMutation.data && (
        <dialog
          ref={dialogRef}
          aria-labelledby="course-invite-title"
          onCancel={cancelDialog}
        >
          <h2 id="course-invite-title">保存课程邀请码</h2>
          <p>邀请码只在创建成功后返回，请现在交给需要加入课程的学生。</p>
          <p>
            <strong>{createMutation.data.invite_code}</strong>
          </p>
          <button
            type="button"
            onClick={() => {
              createMutation.reset();
              closeDialog();
            }}
          >
            已保存
          </button>
        </dialog>
      )}
    </section>
  );
}

function LabeledInput({
  id,
  name,
  label,
  minLength,
}: {
  id: string;
  name: string;
  label: string;
  minLength?: number;
}) {
  return (
    <p style={{ display: "grid", gap: "0.25rem" }}>
      <label htmlFor={id}>{label}</label>
      <input id={id} name={name} minLength={minLength} required />
    </p>
  );
}

function text(data: FormData, name: string) {
  return String(data.get(name) ?? "").trim();
}

const headingRow = {
  display: "flex",
  alignItems: "start",
  justifyContent: "space-between",
};
const courseCard = {
  display: "flex",
  justifyContent: "space-between",
  padding: "1rem",
  border: "1px solid #dbe2ea",
  borderRadius: "0.5rem",
  background: "#fff",
};
