import { Plus } from "lucide-react";
import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { createTask, type TaskType } from "../../api/tasks";
import type { UserRole } from "../../api/auth";
import { Problem } from "../auth/LoginPage";

export function TaskCreateDialog({
  courseId,
  role,
}: {
  courseId: string;
  role: UserRole;
}) {
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const navigate = useNavigate();
  const taskType: TaskType =
    role === "teacher" ? "teacher_prep" : "student_review";
  const label = role === "teacher" ? "创建备课任务" : "创建复习任务";
  const mutation = useMutation({
    mutationFn: ({ topic, source }: { topic: string; source: string }) =>
      createTask(courseId, taskType, {
        ...(role === "teacher" ? { topic } : { learning_goal: topic }),
        source_sections: [{ heading: topic, body: source }],
      }),
    onSuccess: (task) => void navigate(`/tasks/${task.id}`),
  });
  useEffect(() => {
    if (open && dialog.current && !dialog.current.open) {
      dialog.current.showModal();
      dialog.current.querySelector("input")?.focus();
    }
  }, [open]);
  function close() {
    dialog.current?.close();
    setOpen(false);
    trigger.current?.focus();
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    mutation.mutate({
      topic: String(data.get("topic") ?? "").trim(),
      source: String(data.get("source") ?? "").trim(),
    });
  }
  return (
    <>
      <button
        ref={trigger}
        className="icon-label"
        type="button"
        title={label}
        onClick={() => {
          mutation.reset();
          setOpen(true);
        }}
      >
        <Plus size={16} aria-hidden="true" />
        {label}
      </button>
      {open && (
        <dialog
          ref={dialog}
          aria-labelledby="create-task-title"
          onCancel={(event) => {
            event.preventDefault();
            close();
          }}
        >
          <h2 id="create-task-title">{label}</h2>
          <form onSubmit={submit}>
            <label className="field-label">
              任务主题
              <input
                name="topic"
                aria-label="任务主题"
                required
                maxLength={500}
              />
            </label>
            <label className="field-label">
              参考内容
              <textarea
                name="source"
                aria-label="参考内容"
                required
                maxLength={20000}
                rows={6}
              />
            </label>
            <Problem error={mutation.error} />
            <div className="action-row">
              <button type="button" onClick={close}>
                取消
              </button>
              <button type="submit" disabled={mutation.isPending}>
                {mutation.isPending ? "正在创建…" : "开始任务"}
              </button>
            </div>
          </form>
        </dialog>
      )}
    </>
  );
}
